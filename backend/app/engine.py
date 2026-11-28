"""Operational engine: delay propagation, crew duty, passenger evaluation, routing,
disruption effects and the state-mutating operations used by recovery plans.

All plan operations are pure state transformations so the very same operations are
used to (a) simulate a plan on a forked copy and (b) apply it to live state.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

from .data.seed import NODE_BY_ID, corridor_minutes, flight_minutes, haversine_km
from .models import (
    AffectedCrew, Booking, Disruption, PlanAction, PlanMetrics, Service,
)
from .state import OpsState

MCT = {"flight": 45, "train": 30, "coach": 30}
TURN = {"flight": 45, "train": 25, "coach": 20}
GROUND_TRANSFER = 60       # airport <-> station within a city
FINAL_TRANSFER = 50
REPORT_LEAD = 60
DUTY_TAIL = 30
STRANDED_PENALTY = 720
MISSED_PENALTY = 300
QUEUE_INTERVAL_RUNWAY = 45   # minutes between movements with one runway down
QUEUE_INTERVAL_SIGNAL = 5    # headway when a block is restored
WEATHER_BACKLOG_STEP = 6

COSTS = {
    "delay_per_min": {"flight": 65, "train": 45, "coach": 20},
    "cancel": {"flight": 9500, "train": 6000, "coach": 1500},
    "coach": 3200,
    "standby_crew": 1800,
    "spare_aircraft": 4200,
    "spare_trainset": 3600,
    "reroute_train": 1500,
    "reaccom_same": 45,
    "reaccom_interline": 110,
    "hotel": 95,
    "meal": 25,
}


def hhmm(m: int) -> str:
    d, mm = divmod(int(m), 1440)
    s = f"{mm // 60:02d}:{mm % 60:02d}"
    return s + (f" +{d}d" if d else "")


def city_of(state: OpsState, node_id: str) -> str:
    return state.nodes[node_id].city


def route_label(s: Service) -> str:
    return f"{s.origin}→{s.dest}"


# ------------------------------------------------------------ propagation
def propagate(state: OpsState) -> None:
    """Recompute estimated times, propagating delay along every vehicle rotation."""
    chains: dict[str, list[Service]] = {}
    for s in state.services.values():
        chains.setdefault(s.vehicle_id, []).append(s)
    for chain in chains.values():
        chain.sort(key=lambda s: s.sched_dep)
        last_arr: Optional[int] = None
        for s in chain:
            if s.cancelled:
                s.delay_min = 0
                s.est_dep, s.est_arr = s.sched_dep, s.sched_arr
                continue
            need = 0
            if last_arr is not None:
                need = max(0, last_arr + TURN[s.mode] - s.sched_dep)
            s.delay_min = max(s.direct_delay, need)
            s.est_dep = s.sched_dep + s.delay_min
            s.est_arr = s.sched_arr + s.delay_min + s.arr_extra
            last_arr = s.est_arr
    refresh_phase(state)


def refresh_phase(state: OpsState) -> None:
    for s in state.services.values():
        if s.cancelled:
            s.phase = "cancelled"
        elif s.est_dep > state.clock:
            s.phase = "scheduled"
        elif s.est_arr > state.clock:
            s.phase = "en_route"
        else:
            s.phase = "arrived"


def recount_seats(state: OpsState) -> None:
    load = {sid: 0 for sid in state.services}
    for b in state.bookings.values():
        for sid in b.legs:
            if sid in load:
                load[sid] += b.pax_count
    for sid, s in state.services.items():
        s.booked = load[sid]


# ------------------------------------------------------------------- crews
def crew_duties(state: OpsState) -> list[AffectedCrew]:
    by_crew: dict[str, list[Service]] = {}
    for s in state.services.values():
        if s.cancelled:
            continue
        for cid in s.crew_ids:
            by_crew.setdefault(cid, []).append(s)
    out: list[AffectedCrew] = []
    for cid, svcs in by_crew.items():
        crew = state.crews.get(cid)
        if not crew:
            continue
        svcs.sort(key=lambda s: s.est_dep)
        first, last = svcs[0], svcs[-1]
        start = crew.duty_start
        if state.clock <= crew.duty_start:
            start = max(crew.duty_start, first.est_dep - REPORT_LEAD)
        end = last.est_arr + DUTY_TAIL
        margin = crew.max_duty - (end - start)
        out.append(AffectedCrew(
            crew_id=cid, name=crew.name, kind=crew.kind, duty_start=start, projected_duty_end=end,
            max_duty=crew.max_duty, margin_min=margin, violation=margin < 0, services=[s.id for s in svcs],
        ))
    return out


def crew_violation_count(state: OpsState) -> int:
    return sum(1 for c in crew_duties(state) if c.violation)


# --------------------------------------------------------------- bookings
@dataclass
class Eval:
    outcome: str  # ok | delayed | missed_connection | stranded
    delay: int
    break_idx: Optional[int]


def eval_booking(state: OpsState, b: Booking) -> Eval:
    legs = [state.services[i] for i in b.legs]
    for k, leg in enumerate(legs):
        if leg.cancelled:
            return Eval("stranded", STRANDED_PENALTY, k)
    for k in range(1, len(legs)):
        a, c = legs[k - 1], legs[k]
        need = MCT[c.mode] + (GROUND_TRANSFER if a.dest != c.origin else 0)
        if a.est_arr + need > c.est_dep:
            return Eval("missed_connection", MISSED_PENALTY, k)
    delay = max(0, legs[-1].est_arr + b.extra_min - b.planned_arrival)
    return Eval("delayed" if delay >= 15 else "ok", delay, None)


TIER_W = {"platinum": 40, "gold": 28, "silver": 16, "standard": 0}
NEED_W = {"medical": 35, "unaccompanied_minor": 40, "wheelchair": 30, "infant": 12}


def priority(state: OpsState, b: Booking, ev: Eval) -> tuple[int, str, list[str]]:
    score, reasons = 0, []
    if TIER_W[b.tier]:
        score += TIER_W[b.tier]
        reasons.append(f"{b.tier.title()} loyalty tier")
    for n in b.needs:
        score += NEED_W.get(n, 0)
        reasons.append(n.replace("_", " ").title())
    if b.pax_count >= 3:
        score += 8
        reasons.append(f"Group of {b.pax_count}")
    if ev.outcome == "stranded":
        score += 25
        reasons.append("Service cancelled")
    elif ev.outcome == "missed_connection":
        score += 20
        reasons.append("Missed connection")
    score += min(30, ev.delay // 10)
    if ev.delay >= 120:
        reasons.append(f"Delay {ev.delay} min")
    label = "critical" if score >= 70 else "high" if score >= 45 else "medium" if score >= 25 else "low"
    return score, label, reasons


# ----------------------------------------------------------------- routing
@dataclass
class Itinerary:
    legs: list[str]
    first_origin: str
    arrive: int
    extra_min: int
    modes: list[str]
    seats: int


class RouteIndex:
    """Candidate itineraries between city pairs; cached for the life of one planning batch."""

    def __init__(self, state: OpsState, allowed_modes: Optional[set[str]] = None):
        self.state = state
        self.allowed = allowed_modes
        self.cache: dict[tuple[str, str], list[tuple[list[Service], str]]] = {}

    def _ok_service(self, s: Service) -> bool:
        return (not s.cancelled and s.phase == "scheduled" and (self.allowed is None or s.mode in self.allowed))

    def candidates(self, from_city: str, dest_city: str) -> list[tuple[list[Service], str]]:
        key = (from_city, dest_city)
        if key in self.cache:
            return self.cache[key]
        st = self.state
        svcs = [s for s in st.services.values() if self._ok_service(s)]
        out: list[tuple[list[Service], str]] = []
        first = [s for s in svcs if city_of(st, s.origin) == from_city]
        by_origin_city: dict[str, list[Service]] = {}
        for s in svcs:
            by_origin_city.setdefault(city_of(st, s.origin), []).append(s)
        for s1 in first:
            d_city = city_of(st, s1.dest)
            if d_city == dest_city:
                out.append(([s1], s1.origin))
                continue
            if d_city == from_city:
                continue
            for s2 in by_origin_city.get(d_city, []):
                if s2.id == s1.id or city_of(st, s2.dest) != dest_city:
                    continue
                need = MCT[s2.mode] + (GROUND_TRANSFER if s2.origin != s1.dest else 0)
                if s1.est_arr + need <= s2.est_dep <= s1.est_arr + 360:
                    out.append(([s1, s2], s1.origin))
        self.cache[key] = out
        return out

    def best(self, from_node: str, dest_node: str, ready: int, pax: int, first_leg: bool,
             exclude: Optional[set[str]] = None, limit: int = 1) -> list[Itinerary]:
        st = self.state
        from_city, dest_city = city_of(st, from_node), city_of(st, dest_node)
        res: list[Itinerary] = []
        for legs, _origin in self.candidates(from_city, dest_city):
            s1 = legs[0]
            if exclude and any(s.id in exclude for s in legs):
                continue
            lead = (45 if s1.mode == "flight" else 30) if first_leg else MCT[s1.mode]
            if s1.origin != from_node:
                lead += GROUND_TRANSFER
            if s1.est_dep < ready + lead:
                continue
            if any(s.capacity - s.booked < pax for s in legs):
                continue
            last = legs[-1]
            extra = FINAL_TRANSFER if last.dest != dest_node else 0
            res.append(Itinerary(
                legs=[s.id for s in legs], first_origin=s1.origin, arrive=last.est_arr + extra, extra_min=extra,
                modes=[s.mode for s in legs], seats=min(s.capacity - s.booked for s in legs),
            ))
        res.sort(key=lambda i: (i.arrive + 25 * (len(i.legs) - 1) + (20 if "coach" in i.modes else 0), len(i.legs)))
        return res[:limit]


def break_context(state: OpsState, b: Booking, ev: Eval) -> tuple[str, int, int]:
    """Where is the passenger when the itinerary breaks, and when are they ready?
    Returns (node, ready_time, keep_count_of_legs)."""
    k = ev.break_idx or 0
    if k == 0:
        first = state.services[b.legs[0]]
        return first.origin, state.clock, 0
    prev = state.services[b.legs[k - 1]]
    return prev.dest, max(state.clock, prev.est_arr), k


def reaccommodate(state: OpsState, bookings: list[Booking], allowed_modes_for: Any = None,
                  max_arrival_delay: Optional[int] = None, protect_delay: int = 0) -> list[dict[str, Any]]:
    """Plan new itineraries for broken bookings (priority order). Applies seat reservations
    to `state` as it goes and returns the assignment list (replayable)."""
    scored = []
    for b in bookings:
        ev = eval_booking(state, b)
        proactive = protect_delay > 0 and ev.outcome == "delayed" and ev.delay >= protect_delay and state.services[b.legs[0]].phase == "scheduled"
        if ev.outcome in ("stranded", "missed_connection") or proactive:
            sc, _lab, _r = priority(state, b, ev)
            scored.append((sc, b, ev))
    scored.sort(key=lambda t: (-t[0], t[1].id))
    idx_cache: dict[tuple, RouteIndex] = {}
    assignments: list[dict[str, Any]] = []
    for _sc, b, ev in scored:
        modes = allowed_modes_for(b) if allowed_modes_for else None
        key = tuple(sorted(modes)) if modes else ()
        if key not in idx_cache:
            idx_cache[key] = RouteIndex(state, set(modes) if modes else None)
        dest_node = state.services[b.original_legs[-1]].dest
        if ev.outcome == "delayed":
            first = state.services[b.legs[0]]
            found = idx_cache[key].best(first.origin, dest_node, state.clock, b.pax_count, True, exclude=set(b.legs))
            keep = 0
            if found and found[0].arrive > b.planned_arrival + ev.delay - 60:
                continue
        else:
            node, ready, keep = break_context(state, b, ev)
            found = idx_cache[key].best(node, dest_node, ready, b.pax_count, first_leg=(keep == 0))
        if not found:
            continue
        it = found[0]
        if max_arrival_delay is not None and it.arrive - b.planned_arrival > max_arrival_delay:
            continue
        a = {"booking_id": b.id, "keep": keep, "new_legs": it.legs, "extra_min": it.extra_min, "expected_legs": list(b.legs),
             "interline": bool(set(it.modes) - {state.services[l].mode for l in b.original_legs})}
        assignments.append(a)
        apply_one_reaccommodation(state, a)
    return assignments


def apply_one_reaccommodation(state: OpsState, a: dict[str, Any]) -> bool:
    b = state.bookings[a["booking_id"]]
    new = [state.services[i] for i in a["new_legs"]]
    if a.get("expected_legs") is not None and b.legs != a["expected_legs"]:
        return False
    if any(s.cancelled or s.capacity - s.booked < b.pax_count for s in new):
        return False
    old = b.legs[a["keep"]:]
    for sid in old:
        state.services[sid].booked = max(0, state.services[sid].booked - b.pax_count)
    for s in new:
        s.booked += b.pax_count
    b.legs = b.legs[:a["keep"]] + list(a["new_legs"])
    b.extra_min = a["extra_min"]
    b.status = "rebooked"
    per = COSTS["reaccom_interline"] if a.get("interline") else COSTS["reaccom_same"]
    state.ledger["Re-accommodation"] = state.ledger.get("Re-accommodation", 0) + per * b.pax_count
    return True


# ------------------------------------------------------- disruption effects
@dataclass
class Effect:
    delay: int = 0
    arr_extra: int = 0
    cancelled: bool = False
    reason: str = ""


def connect_weight(state: OpsState) -> dict[str, int]:
    w: dict[str, int] = {}
    for b in state.bookings.values():
        if len(b.legs) > 1:
            for sid in b.legs:
                w[sid] = w.get(sid, 0) + b.pax_count
    return w


def compute_effects(state: OpsState, d: Disruption, prioritise: bool = False) -> dict[str, Effect]:
    eff: dict[str, Effect] = {}
    clock = state.clock
    live = [s for s in state.services.values() if not s.cancelled and s.phase != "arrived"]
    weights = connect_weight(state) if prioritise else {}

    def order_key(s: Service, t: int):
        return (-(s.booked + weights.get(s.id, 0) * 2), t) if prioritise else (t, s.id)

    if d.kind == "severe_weather":
        node = d.node_ids[0]
        end = d.expected_end
        deps = [s for s in live if s.origin == node and s.est_dep > clock and d.start <= s.est_dep < end]
        deps += [s for s in live if s.dest == node and s.est_dep > clock and d.start <= s.est_arr < end and s not in deps]
        deps.sort(key=lambda s: s.est_dep)
        for rank, s in enumerate(deps):
            t = s.est_dep if s.origin == node else s.est_arr
            delay = (end - t) + 10 + WEATHER_BACKLOG_STEP * rank
            eff[s.id] = Effect(delay=delay, reason=f"Ground stop at {node} until {hhmm(end)}")
            if delay >= 270 and s.mode == "flight" and s.booked < 40:
                eff[s.id] = Effect(cancelled=True, reason=f"Weather cancellation at {node} (delay {delay} min)")
        for s in live:
            if s.dest == node and s.est_dep <= clock and d.start <= s.est_arr < end:
                eff[s.id] = Effect(arr_extra=(end - s.est_arr) + 10, reason=f"Holding/diversion for {node} weather")
    elif d.kind == "runway_closure":
        node = d.node_ids[0]
        end = d.expected_end
        moves = [(s, s.est_dep if s.origin == node else s.est_arr) for s in live
                 if (s.origin == node or s.dest == node) and s.est_dep > clock and d.start <= (s.est_dep if s.origin == node else s.est_arr) < end + 30]
        moves.sort(key=lambda p: order_key(p[0], p[1]))
        slot = d.start
        for s, t in moves:
            slot = max(slot + QUEUE_INTERVAL_RUNWAY, t + 30)
            delay = max(0, slot - t)
            if delay:
                eff[s.id] = Effect(delay=delay, reason=f"Single-runway queue at {node} ({d.asset_ids[0]} closed)")
    elif d.kind == "signaling_failure":
        block = d.asset_ids[0]
        end = d.expected_end
        trains = [s for s in live if block in s.asset_ids and s.est_dep > clock and d.start <= s.est_dep < end]
        trains.sort(key=lambda s: order_key(s, s.est_dep))
        for rank, s in enumerate(trains):
            delay = (end - s.est_dep) + 8 + QUEUE_INTERVAL_SIGNAL * rank
            eff[s.id] = Effect(delay=max(0, delay), reason=f"Held at signal block {block} until restoration")
        for s in live:
            if block in s.asset_ids and s.est_dep <= clock < s.est_arr:
                eff[s.id] = Effect(arr_extra=(end - clock) + 10, reason=f"Held in section {block}")
    elif d.kind == "equipment_breakdown":
        v = d.vehicle_id
        for s in live:
            if s.vehicle_id == v and s.est_dep > clock:
                eff[s.id] = Effect(cancelled=True, reason=f"{v} out of service ({d.title})")
    return eff


def apply_effects(state: OpsState, effects: dict[str, Effect], disruption_id: str) -> None:
    for sid, e in effects.items():
        s = state.services[sid]
        if e.cancelled:
            s.cancelled = True
            s.cancel_reason = e.reason
        s.direct_delay = max(s.direct_delay, e.delay)
        s.arr_extra = max(s.arr_extra, e.arr_extra)
        if disruption_id not in s.disruption_ids:
            s.disruption_ids.append(disruption_id)
        s.ops_note = e.reason or s.ops_note
    propagate(state)


# ------------------------------------------------------------- plan ops
def _ledger(state: OpsState, cat: str, usd: int) -> None:
    state.ledger[cat] = state.ledger.get(cat, 0) + usd


def op_set_delay(state: OpsState, sid: str, direct_delay: int, arr_extra: Optional[int] = None, note: str = "") -> PlanAction:
    s = state.services[sid]
    s.direct_delay = direct_delay
    if arr_extra is not None:
        s.arr_extra = arr_extra
    if note:
        s.ops_note = note
    return PlanAction(type="set_delay", params={"service_id": sid, "direct_delay": direct_delay, "arr_extra": arr_extra, "note": note},
                      description=f"{s.number} {route_label(s)}: retime departure delay to {direct_delay} min. {note}".strip())


def op_hold(state: OpsState, sid: str, new_direct: int, pax_saved: int) -> PlanAction:
    s = state.services[sid]
    s.direct_delay = new_direct
    s.ops_note = f"Held to protect {pax_saved} connecting passengers"
    return PlanAction(type="hold_departure", params={"service_id": sid, "direct_delay": new_direct},
                      description=f"Hold {s.number} {route_label(s)} to {hhmm(s.sched_dep + new_direct)} to protect {pax_saved} connecting passengers")


def op_cancel(state: OpsState, sid: str, reason: str) -> PlanAction:
    s = state.services[sid]
    if not s.cancelled:
        _ledger(state, "Cancellations", COSTS["cancel"][s.mode])
    s.cancelled = True
    s.cancel_reason = reason
    return PlanAction(type="cancel_service", params={"service_id": sid, "reason": reason},
                      description=f"Cancel {s.number} {route_label(s)} ({s.booked} pax to re-accommodate): {reason}")


def spare_vehicles(state: OpsState, kind: str) -> list[str]:
    used = {s.vehicle_id for s in state.services.values() if not s.cancelled}
    return [a.id for a in state.assets.values() if a.spare and a.kind == kind and a.status != "failed" and a.id not in used]


def op_swap_vehicle(state: OpsState, from_v: str, to_v: str, service_ids: list[str], first_delay: int) -> PlanAction:
    spare = state.assets.get(to_v)
    if not spare or not spare.spare or spare.status == "failed":
        raise ValueError(f"Spare vehicle {to_v} is no longer available")
    target = set(service_ids)
    if any(s.vehicle_id == to_v and not s.cancelled and s.id not in target for s in state.services.values()):
        raise ValueError(f"Spare vehicle {to_v} is already assigned")
    for i, sid in enumerate(service_ids):
        s = state.services[sid]
        s.vehicle_id = to_v
        s.cancelled = False
        s.cancel_reason = None
        s.asset_ids = [to_v if a == from_v else a for a in s.asset_ids]
        s.direct_delay = first_delay if i == 0 else 0
        s.arr_extra = 0
        s.ops_note = f"Operated by spare {to_v}"
    _ledger(state, "Resources", COSTS["spare_aircraft"] if spare.kind == "aircraft" else COSTS["spare_trainset"])
    return PlanAction(type="swap_vehicle", params={"from": from_v, "to": to_v, "service_ids": service_ids, "first_delay": first_delay},
                      description=f"Swap {from_v} for spare {to_v} on {len(service_ids)} service(s); first departure delayed {first_delay} min for positioning")


def coach_pair_ok(state: OpsState, o_city: str, d_city: str) -> Optional[tuple[str, str, int]]:
    def terminal(city: str) -> Optional[str]:
        stations = [n.id for n in state.nodes.values() if n.city == city and n.kind == "station"]
        return stations[0] if stations else None
    o, d = terminal(o_city), terminal(d_city)
    if not o or not d or o == d:
        return None
    km = haversine_km(NODE_BY_ID[o], NODE_BY_ID[d])
    if km > 520:
        return None
    return o, d, int(40 + km * 1.35 / 62 * 60)


def op_add_coach(state: OpsState, svc: dict[str, Any]) -> PlanAction:
    s = Service(**svc)
    if state.coaches_available <= 0:
        raise ValueError("No charter coaches remain available")
    if s.id in state.services:
        raise ValueError(f"Coach service {s.id} already exists")
    state.services[s.id] = s
    state.coaches_available -= 1
    n = int(s.id[1:]) if s.id[1:].isdigit() else 0
    state.counters["COACH"] = max(state.counters.get("COACH", 0), n)
    _ledger(state, "Resources", COSTS["coach"])
    propagate(state)
    return PlanAction(type="add_coach", params={"service": svc},
                      description=f"Charter coach {s.number} {s.origin}→{s.dest} departing {hhmm(s.sched_dep)} ({s.capacity} seats)")


def make_coach(state: OpsState, origin: str, dest: str, dep: int, minutes: int) -> dict[str, Any]:
    n = int(state.next_id("COACHSEQ").split("-")[1])  # allocated on live state: ids never collide across plans
    return Service(
        id=f"C{900 + n}", number=f"CX{900 + n}", mode="coach", origin=origin, dest=dest, sched_dep=dep, sched_arr=dep + minutes,
        vehicle_id=f"COACH-{n}", capacity=55, booked=0, asset_ids=[f"COACH-{n}"], est_dep=dep, est_arr=dep + minutes,
        ops_note="Charter coach bridge",
    ).model_dump()


def op_assign_standby(state: OpsState, crew_id: str, standby_id: str, service_ids: list[str]) -> PlanAction:
    sb = state.crews.get(standby_id)
    if not sb or not sb.standby:
        raise ValueError(f"Standby crew {standby_id} is no longer available")
    target = set(service_ids)
    if any(standby_id in s.crew_ids and not s.cancelled and s.id not in target for s in state.services.values()):
        raise ValueError(f"Standby crew {standby_id} is already assigned")
    svcs = sorted((state.services[i] for i in service_ids), key=lambda s: s.est_dep)
    for s in svcs:
        s.crew_ids = [standby_id if c == crew_id else c for c in s.crew_ids]
    sb.duty_start = max(state.clock + 45, svcs[0].est_dep - REPORT_LEAD)
    _ledger(state, "Resources", COSTS["standby_crew"])
    return PlanAction(type="assign_standby", params={"crew_id": crew_id, "standby_id": standby_id, "service_ids": service_ids},
                      description=f"Replace duty-expired crew {crew_id} with standby {standby_id} on {', '.join(s.number for s in svcs)}")


def op_reaccommodate_batch(state: OpsState, assignments: list[dict[str, Any]]) -> PlanAction:
    ok = 0
    pax = 0
    for a in assignments:
        if apply_one_reaccommodation(state, a):
            ok += 1
            pax += state.bookings[a["booking_id"]].pax_count
    return PlanAction(type="reaccommodate_batch", params={"assignments": assignments},
                      description=f"Re-accommodate {len(assignments)} bookings ({sum(state.bookings[a['booking_id']].pax_count for a in assignments)} passengers) onto alternative services")


def pick_standby(state: OpsState, kind: str, first_service: Service) -> Optional[str]:
    used = {c for s in state.services.values() if not s.cancelled for c in s.crew_ids}
    for c in state.crews.values():
        if not c.standby or c.kind != kind or c.id in used:
            continue
        ready = state.clock + 45 + (0 if city_of(state, c.base) == city_of(state, first_service.origin) else 90)
        if first_service.est_dep >= ready:
            return c.id
    return None


def replay(state: OpsState, actions: list[PlanAction]) -> None:
    """Apply stored plan actions to `state` (live or fork)."""
    for a in actions:
        p = a.params
        if a.type == "set_delay":
            op_set_delay(state, p["service_id"], p["direct_delay"], p.get("arr_extra"), p.get("note", ""))
        elif a.type == "hold_departure":
            s = state.services[p["service_id"]]
            s.direct_delay = p["direct_delay"]
            s.ops_note = "Held to protect connections"
        elif a.type == "cancel_service":
            op_cancel(state, p["service_id"], p["reason"])
        elif a.type == "swap_vehicle":
            op_swap_vehicle(state, p["from"], p["to"], p["service_ids"], p["first_delay"])
        elif a.type == "add_coach":
            op_add_coach(state, p["service"])
        elif a.type == "assign_standby":
            op_assign_standby(state, p["crew_id"], p["standby_id"], p["service_ids"])
        elif a.type == "reaccommodate_batch":
            for asg in p["assignments"]:
                if not apply_one_reaccommodation(state, asg):
                    raise ValueError(
                        f"Passenger assignment for {asg['booking_id']} is stale or no longer has enough seats"
                    )
        else:
            raise ValueError(f"Unknown plan action '{a.type}'")
        propagate(state)


# ------------------------------------------------------------------ metrics
def compensation(delay: int, pax: int) -> int:
    if delay >= 240:
        return 300 * pax
    if delay >= 180:
        return 220 * pax
    if delay >= 120:
        return 120 * pax
    if delay >= 60:
        return 25 * pax
    return 0


def evaluate_scope(state: OpsState, scope_services: set[str], scope_bookings: set[str], ledger: Optional[dict[str, int]] = None) -> PlanMetrics:
    clock = state.clock
    cost: dict[str, int] = {"Vehicle delay": 0, "Passenger compensation & care": 0, "Cancellations": 0, "Re-accommodation": 0, "Resources": 0}
    delayed = cancelled = 0
    svc_recovery = 0
    for sid in scope_services:
        s = state.services.get(sid)
        if not s:
            continue
        if s.cancelled:
            cancelled += 1
            cost["Cancellations"] += COSTS["cancel"][s.mode]
            continue
        if s.delay_min + s.arr_extra >= 15:
            delayed += 1
            svc_recovery = max(svc_recovery, s.est_arr - clock)
        cost["Vehicle delay"] += (s.delay_min + s.arr_extra) * COSTS["delay_per_min"][s.mode]
    pax_total = pax_delay = missed = stranded = 0
    pax_recovery = 0
    for bid in scope_bookings:
        b = state.bookings[bid]
        ev = eval_booking(state, b)
        if ev.outcome != "ok":
            pax_total += b.pax_count
        pax_delay += ev.delay * b.pax_count
        if ev.outcome == "stranded":
            stranded += b.pax_count
            cost["Passenger compensation & care"] += (COSTS["hotel"] + COSTS["meal"]) * b.pax_count + compensation(ev.delay, b.pax_count)
        elif ev.outcome == "missed_connection":
            missed += b.pax_count
            cost["Passenger compensation & care"] += (COSTS["meal"] * 2) * b.pax_count + compensation(ev.delay, b.pax_count)
        else:
            cost["Passenger compensation & care"] += compensation(ev.delay, b.pax_count)
        if ev.delay > 0:
            pax_recovery = max(pax_recovery, b.planned_arrival + ev.delay - clock)
    for k, v in (ledger or {}).items():
        # Cancellation cost is already derived from cancelled services above. The
        # ledger keeps the same amount for live spend accounting, not metrics.
        if k == "Cancellations":
            continue
        cost[k] = cost.get(k, 0) + v
    total = sum(cost.values())
    return PlanMetrics(
        recovery_minutes=max(0, svc_recovery, pax_recovery), cost_usd=total, cost_breakdown=cost,
        pax_affected=pax_total, pax_delay_minutes=pax_delay, avg_pax_delay=int(pax_delay / pax_total) if pax_total else 0,
        missed_connections=missed, stranded=stranded, cancelled_services=cancelled,
        crew_violations=crew_violation_count(state), services_delayed=delayed,
    )


def expand_scope(base: OpsState, plan_state: OpsState, svc_scope: set[str], bk_scope: set[str]) -> tuple[set[str], set[str]]:
    """Include any service whose outcome the plan changed (and its passengers) so that
    side effects on bystanders are counted against the plan."""
    svcs = set(svc_scope)
    for sid, s in plan_state.services.items():
        b = base.services.get(sid)
        if b is None or s.delay_min != b.delay_min or s.cancelled != b.cancelled or s.arr_extra != b.arr_extra:
            svcs.add(sid)
    bks = set(bk_scope)
    for bid, bk in plan_state.bookings.items():
        if bid in bks:
            continue
        if any(l in svcs for l in bk.legs) or any(l in svcs for l in base.bookings[bid].legs):
            bks.add(bid)
    return svcs, bks




