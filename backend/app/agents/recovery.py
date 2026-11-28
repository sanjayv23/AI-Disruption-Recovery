"""Recovery Optimization Agent.

Responsibility: generate, simulate and rank recovery strategies. Every strategy is
simulated on a forked copy of the operational state using the same operations that
are replayed if a controller approves it, so metrics are measured, not estimated.
Decision boundary: proposes only. It never mutates live state.
"""
from __future__ import annotations

from typing import Any, Optional

from ..engine import (
    COSTS, MISSED_PENALTY, MCT, GROUND_TRANSFER, apply_effects, city_of, compute_effects, coach_pair_ok,
    crew_duties, eval_booking, evaluate_scope, expand_scope, hhmm, make_coach, op_add_coach, op_assign_standby,
    op_cancel, op_hold, op_set_delay, op_swap_vehicle, pick_standby, propagate, reaccommodate, route_label,
    spare_vehicles, break_context, flight_minutes, corridor_minutes, _ledger, connect_weight,
)
from ..models import (
    ConfidenceFactor, Disruption, ImpactReport, ParamSpec, PlanAction, PlanKind, RecoveryPlan, ResourceNeed, Tradeoff,
)
from ..state import OpsState

AGENT = "Recovery Optimization Agent"

KIND_ORDER: list[PlanKind] = ["hold_resequence", "cancel_consolidate", "multimodal_bridge"]

DEFAULTS: dict[str, dict[str, Any]] = {
    "hold_resequence": {"hold_max": 45, "protect_delay": 0, "cancel_threshold": 480, "use_standby": False, "use_spare": True, "coach_count": 0, "reroute_max": 0, "resequence": True, "allow_multimodal": False},
    "cancel_consolidate": {"hold_max": 20, "protect_delay": 0, "cancel_threshold": 120, "use_standby": True, "use_spare": False, "coach_count": 0, "reroute_max": 4, "resequence": False, "allow_multimodal": True},
    "multimodal_bridge": {"hold_max": 20, "protect_delay": 120, "cancel_threshold": 180, "use_standby": True, "use_spare": True, "coach_count": 3, "reroute_max": 3, "resequence": True, "allow_multimodal": True},
}

DURATION_CERTAINTY = {"severe_weather": 0.62, "runway_closure": 0.78, "signaling_failure": 0.72, "equipment_breakdown": 0.9}


def names(d: Disruption, kind: str) -> tuple[str, str]:
    aog = d.kind == "equipment_breakdown"
    if kind == "hold_resequence":
        if aog:
            return "Spare Swap & Hold", "Put the spare vehicle on the stranded rotation, absorb the positioning delay, hold key connections and re-accommodate only broken itineraries within the same mode."
        return "Hold & Resequence", "Keep the schedule intact: absorb the delay, resequence the queue by passenger priority, hold high-value connections and re-accommodate only broken itineraries within the same mode."
    if kind == "cancel_consolidate":
        return "Cancel & Consolidate", "Cancel the worst-hit services, consolidate passengers onto the next available flights, trains or coaches (any mode), reroute trains where possible and call out standby crews."
    return "Multimodal Recovery Bridge", "Combine targeted cancellations with charter coach bridges, spare vehicles and standby crews to restore passenger journeys as fast as possible, at higher cost."


def param_specs(d: Disruption) -> list[ParamSpec]:
    specs = [
        ParamSpec(key="hold_max", label="Max connection hold (min)", type="int", min=0, max=90, step=5, help="Longest a departure may be held to protect connecting passengers."),
        ParamSpec(key="cancel_threshold", label="Cancel services delayed by (min)", type="int", min=60, max=480, step=15, help="Services delayed at least this long are cancelled. 480 effectively disables cancellations."),
        ParamSpec(key="use_standby", label="Use standby crews", type="bool", help="Replace duty-expired crews from the standby pool."),
        ParamSpec(key="allow_multimodal", label="Allow cross-mode re-accommodation", type="bool", help="Permit moving passengers between flights, trains and coaches."),
        ParamSpec(key="protect_delay", label="Proactively move passengers delayed over (min, 0=off)", type="int", min=0, max=300, step=15, help="Move passengers with long delays onto alternatives that arrive at least an hour earlier."),
        ParamSpec(key="coach_count", label="Charter coaches", type="int", min=0, max=6, step=1, help="Coach bridges for corridors under 520 km."),
    ]
    if d.kind in ("runway_closure", "signaling_failure"):
        specs.append(ParamSpec(key="resequence", label="Resequence queue by passenger priority", type="bool", help="Sequence movements by passengers carried and connections protected."))
    if d.kind == "signaling_failure":
        specs.append(ParamSpec(key="reroute_max", label="Trains rerouted via alternate line", type="int", min=0, max=8, step=1, help="Alternate line slots are limited."))
    if d.kind == "equipment_breakdown":
        specs.append(ParamSpec(key="use_spare", label="Use spare vehicle", type="bool", help="Swap the failed vehicle for a spare."))
    return specs


def _recompute_queue(st: OpsState, d: Disruption) -> list[PlanAction]:
    """Resequence runway/signal queues by passenger priority (recomputes effects on a pristine copy)."""
    actions: list[PlanAction] = []
    pristine = st.fork()
    for s in pristine.services.values():
        if d.id in s.disruption_ids:
            s.direct_delay, s.arr_extra = 0, 0
    propagate(pristine)
    eff = compute_effects(pristine, d, prioritise=True)
    base_eff = compute_effects(pristine, d, prioritise=False)
    w = connect_weight(pristine)

    def weighted(m: dict) -> int:
        return sum((pristine.services[sid].booked + 2 * w.get(sid, 0)) * (e.delay + e.arr_extra) for sid, e in m.items())

    if weighted(eff) >= weighted(base_eff):
        return []  # resequencing would not reduce passenger-weighted delay
    for sid, s in st.services.items():
        if d.id not in s.disruption_ids or s.cancelled:
            continue
        new = eff.get(sid)
        nd, na = (new.delay, new.arr_extra) if new else (0, 0)
        if nd != s.direct_delay or na != s.arr_extra:
            actions.append(op_set_delay(st, sid, nd, na, "Resequenced by passenger priority"))
    propagate(st)
    return actions


def build_plan(state: OpsState, d: Disruption, report: ImpactReport, kind: PlanKind, params: dict[str, Any],
               revision: int = 0, supersedes: Optional[str] = None) -> RecoveryPlan:
    st = state.fork()
    st.clock = state.clock
    actions: list[PlanAction] = []
    issues_soft: list[str] = []
    issues_hard: list[str] = []
    p = dict(DEFAULTS[kind])
    p.update(params)
    scope_s, scope_b = set(report.scope_services), set(report.scope_bookings)
    live_standby_free = sum(1 for c in state.crews.values() if c.standby and not any(c.id in s.crew_ids and not s.cancelled for s in state.services.values()))
    used = {"standby": 0, "spare": 0, "coach": 0, "reroute": 0}

    # 1. vehicle swap for breakdowns
    if d.kind == "equipment_breakdown" and p["use_spare"] and d.vehicle_id:
        failed = [s for s in st.services.values() if s.vehicle_id == d.vehicle_id and s.cancelled and d.id in s.disruption_ids]
        failed.sort(key=lambda s: s.sched_dep)
        va = st.assets[d.vehicle_id]
        spares = spare_vehicles(st, va.kind)
        if failed and spares:
            sp = st.assets[spares[0]]
            first = failed[0]
            if va.kind == "aircraft":
                ferry = 0 if sp.node_id == first.origin else flight_minutes(sp.node_id, first.origin) + 15
            else:
                ferry = 0 if sp.node_id == first.origin else corridor_minutes(sp.node_id, first.origin) + 10
            first_delay = max(0, st.clock + ferry + 40 - first.sched_dep)
            actions.append(op_swap_vehicle(st, d.vehicle_id, sp.id, [s.id for s in failed], first_delay))
            used["spare"] = 1
            propagate(st)
        elif failed:
            issues_soft.append("No spare vehicle is available; swap not possible and services stay cancelled.")

    # 2. resequence queue
    if d.kind in ("runway_closure", "signaling_failure") and p["resequence"]:
        actions += _recompute_queue(st, d)

    # 3. signal reroutes
    if d.kind == "signaling_failure" and p["reroute_max"] > 0:
        cands = sorted([s for s in st.services.values() if d.id in s.disruption_ids and not s.cancelled and s.phase == "scheduled" and s.delay_min > 60],
                       key=lambda s: -(s.booked * s.delay_min))
        for k, s in enumerate(cands[: p["reroute_max"]]):
            new_delay = 35 + 8 * k
            if new_delay < s.direct_delay:
                actions.append(op_set_delay(st, s.id, new_delay, 0, "Rerouted via alternate line (slower, limited slots)"))
                _ledger(st, "Resources", COSTS["reroute_train"])
                used["reroute"] += 1
        propagate(st)

    # 4. proactive cancellations
    if p["cancel_threshold"] < 480:
        for sid in sorted(scope_s):
            s = st.services[sid]
            if s.cancelled or s.mode == "coach" or s.phase != "scheduled":
                continue
            total = s.delay_min + s.arr_extra
            if total >= p["cancel_threshold"]:
                actions.append(op_cancel(st, sid, f"Proactive cancellation: projected delay {total} min"))
        propagate(st)

    # 5. coach bridges
    coach_budget = min(p["coach_count"], st.coaches_available)
    if p["coach_count"] > st.coaches_available:
        issues_soft.append(f"Requested {p['coach_count']} coaches but only {st.coaches_available} are available.")
    if coach_budget > 0:
        demand: dict[tuple[str, str], int] = {}
        for bid in scope_b:
            b = st.bookings[bid]
            ev = eval_booking(st, b)
            if ev.outcome in ("stranded", "missed_connection"):
                node, _r, _k = break_context(st, b, ev)
                pair = (city_of(st, node), city_of(st, st.services[b.original_legs[-1]].dest))
                if coach_pair_ok(st, *pair):
                    demand[pair] = demand.get(pair, 0) + b.pax_count
        i = 0
        for pair, pax in sorted(demand.items(), key=lambda kv: -kv[1]):
            n = min(coach_budget - i, max(1, round(pax / 55)))
            if pax < 12:
                continue
            o, dn, mins = coach_pair_ok(st, *pair)  # type: ignore[misc]
            for _ in range(n):
                if i >= coach_budget:
                    break
                actions.append(op_add_coach(st, make_coach(state, o, dn, st.clock + 75 + 12 * i, mins)))
                used["coach"] += 1
                i += 1

    # 6. hold connections (twice, to catch second-order effects)
    for _pass in range(2):
        missed: dict[str, list[tuple[int, int]]] = {}
        for bid in scope_b:
            b = st.bookings[bid]
            ev = eval_booking(st, b)
            if ev.outcome == "missed_connection" and ev.break_idx:
                a, c = st.services[b.legs[ev.break_idx - 1]], st.services[b.legs[ev.break_idx]]
                need = MCT[c.mode] + (GROUND_TRANSFER if a.dest != c.origin else 0)
                missed.setdefault(c.id, []).append((b.pax_count, a.est_arr + need - c.est_dep))
        changed = False
        for sid, rows in missed.items():
            s = st.services[sid]
            if s.cancelled or s.phase != "scheduled":
                continue
            pax = sum(r[0] for r in rows)
            req = max(r[1] for r in rows)
            others = max(0, s.booked - pax)
            if pax >= 4 and 0 < req <= p["hold_max"] and pax * MISSED_PENALTY > 1.5 * others * req:
                actions.append(op_hold(st, sid, s.delay_min + req, pax))
                changed = True
        if changed:
            propagate(st)
        else:
            break

    # 7. crew legality
    if p["use_standby"]:
        for duty in sorted(crew_duties(st), key=lambda c: c.margin_min):
            if not duty.violation:
                continue
            crew = st.crews[duty.crew_id]
            if crew.standby:
                continue
            svcs = [st.services[i] for i in duty.services]
            illegal_from = None
            for idx, s in enumerate(svcs):
                if s.est_arr + 30 - duty.duty_start > crew.max_duty:
                    illegal_from = idx
                    break
            if illegal_from is None:
                continue
            tail = svcs[illegal_from:]
            sb = pick_standby(st, crew.kind, tail[0])
            if sb:
                actions.append(op_assign_standby(st, crew.id, sb, [s.id for s in tail]))
                used["standby"] += 1
        propagate(st)
    if p["use_standby"] or p["cancel_threshold"] < 480:
        # any duty breach standby cannot cover is resolved by cancelling the legs the crew cannot legally operate
        if p["cancel_threshold"] < 480:
            for duty in crew_duties(st):
                if not duty.violation or st.crews[duty.crew_id].standby:
                    continue
                crew = st.crews[duty.crew_id]
                svcs = [st.services[i] for i in duty.services]
                for idx, s in enumerate(svcs):
                    if s.est_arr + 30 - duty.duty_start > crew.max_duty:
                        for t in svcs[idx:]:
                            if t.phase == "scheduled" and not t.cancelled:
                                actions.append(op_cancel(st, t.id, f"Crew duty-time expiry ({crew.id})"))
                        break
            propagate(st)
    if not p["use_standby"]:
        n = sum(1 for c in crew_duties(st) if c.violation)
        if n:
            issues_soft.append(f"{n} crew team(s) are projected to exceed duty limits; standby crews are not used in this plan.")

    # 8. re-accommodation
    s2, b2 = expand_scope(state, st, scope_s, scope_b)
    cand = [st.bookings[b] for b in b2]
    allowed = None if p["allow_multimodal"] else (lambda b: {state.services[l].mode for l in b.original_legs})
    assignments = reaccommodate(st, cand, allowed, protect_delay=p["protect_delay"])
    if assignments:
        pax = sum(st.bookings[a["booking_id"]].pax_count for a in assignments)
        actions.append(PlanAction(type="reaccommodate_batch", params={"assignments": assignments},
                                  description=f"Re-accommodate {len(assignments)} bookings ({pax} passengers) onto alternative services in priority order"))
    propagate(st)

    # 9. evaluate
    s2, b2 = expand_scope(state, st, scope_s, scope_b)
    baseline = evaluate_scope(state, s2, b2)
    metrics = evaluate_scope(st, s2, b2, ledger=st.ledger)
    remaining = [b for b in b2 if eval_booking(st, st.bookings[b]).outcome in ("stranded", "missed_connection")]
    rem_pax = sum(st.bookings[b].pax_count for b in remaining)
    base_broken = max(1, baseline.stranded + baseline.missed_connections)
    if metrics.crew_violations:
        bad = [c for c in crew_duties(st) if c.violation]
        issues_hard.append(f"{len(bad)} crew team(s) would exceed duty-time limits ({', '.join(c.crew_id for c in bad[:4])}). Operating would be non-compliant.")
    if rem_pax:
        sev_needs = sum(1 for b in remaining if st.bookings[b].needs)
        issues_soft.append(f"{rem_pax} passengers cannot be re-accommodated on today's network and need overnight care." + (f" {sev_needs} bookings have special assistance needs." if sev_needs else ""))
    thin = [c for c in crew_duties(st) if 0 <= c.margin_min < 30]
    if thin:
        issues_soft.append(f"{len(thin)} crew team(s) retain under 30 minutes of duty margin.")
    feas = "infeasible" if issues_hard else "feasible_with_risks" if issues_soft else "feasible"
    feas_score = max(0.0, round(1.0 - 0.45 * len(issues_hard) - 0.08 * len(issues_soft), 2))

    resources = [
        ResourceNeed(name="Standby crews", qty=used["standby"], unit="teams", available=live_standby_free, ok=used["standby"] <= live_standby_free),
        ResourceNeed(name="Spare vehicle", qty=used["spare"], unit="vehicles", available=len(spare_vehicles(state, state.assets[d.vehicle_id].kind)) if d.vehicle_id else sum(1 for a in state.assets.values() if a.spare and a.kind == "aircraft"), ok=True),
        ResourceNeed(name="Charter coaches", qty=used["coach"], unit="coaches", available=state.coaches_available, ok=used["coach"] <= state.coaches_available),
        ResourceNeed(name="Alternate-line slots", qty=used["reroute"], unit="trains", available=8, ok=used["reroute"] <= 8),
        ResourceNeed(name="Passenger seats used", qty=sum(st.bookings[a["booking_id"]].pax_count for a in assignments), unit="seats", available=sum(s.seats_left for s in state.services.values() if not s.cancelled and s.phase == "scheduled"), ok=True),
    ]

    n_ops = sum(1 for a in actions if a.type != "reaccommodate_batch")
    base_broken_pax = baseline.stranded + baseline.missed_connections
    cov = 1 - rem_pax / base_broken_pax if base_broken_pax > 0 else 1.0
    factors = [
        ConfidenceFactor(name="Feed data quality", score=0.92, note="Simulated feeds are internally consistent; real feeds would be weighted by latency."),
        ConfidenceFactor(name="Disruption duration certainty", score=DURATION_CERTAINTY[d.kind], note={"severe_weather": "Convective forecasts typically vary by about 40 minutes.", "runway_closure": "Sweep and inspection times are well characterised.", "signaling_failure": "Repair time depends on fault isolation.", "equipment_breakdown": "Repair window set by maintenance control."}[d.kind]),
        ConfidenceFactor(name="Passenger seat coverage", score=round(max(0.0, min(1.0, cov)), 2), note=f"{rem_pax} passengers left without a seat." if rem_pax else "All broken itineraries have a seat."),
        ConfidenceFactor(name="Crew legality", score=round(max(0.0, 1 - 0.35 * metrics.crew_violations - (0.1 if thin else 0)), 2), note=f"{metrics.crew_violations} duty-time violations after plan."),
        ConfidenceFactor(name="Execution complexity", score=round(max(0.4, 1 - 0.025 * n_ops), 2), note=f"{n_ops} coordinated operational actions."),
    ]
    weights = [0.15, 0.25, 0.25, 0.20, 0.15]
    confidence = round(sum(f.score * w for f, w in zip(factors, weights)), 2)

    name, summary = names(d, kind)
    return RecoveryPlan(
        id=state.next_id("PLN"), disruption_id=d.id, kind=kind, name=name, summary=summary, revision=revision, params=p,
        param_specs=param_specs(d), actions=actions, metrics=metrics, baseline=baseline, resources=resources,
        feasibility=feas, feasibility_score=feas_score, feasibility_issues=issues_hard + issues_soft, confidence=confidence,
        confidence_factors=factors, tradeoffs=[], created_at=state.clock, supersedes=supersedes,
    )


def _rank(plans: list[RecoveryPlan]) -> None:
    mc = max(p.metrics.cost_usd for p in plans) or 1
    mp = max(p.metrics.pax_delay_minutes for p in plans) or 1
    mr = max(p.metrics.recovery_minutes for p in plans) or 1
    for p in plans:
        hard = 1.0 if p.feasibility == "infeasible" else 0.0
        soft = min(0.3, 0.1 * sum(1 for i in p.feasibility_issues))
        p.objective = round(0.35 * p.metrics.cost_usd / mc + 0.40 * p.metrics.pax_delay_minutes / mp + 0.25 * p.metrics.recovery_minutes / mr + hard + (0 if hard else soft), 3)
    order = sorted(plans, key=lambda p: p.objective)
    for i, p in enumerate(order):
        p.rank = i + 1
        p.recommended = i == 0 and p.feasibility != "infeasible"
    if not any(p.recommended for p in plans):
        for p in order:
            if p.feasibility != "infeasible":
                p.recommended = True
                break


def _tradeoffs(plans: list[RecoveryPlan]) -> None:
    def best_worst(attr: str):
        vals = [(getattr(p.metrics, attr), p.id) for p in plans]
        return min(vals), max(vals)
    for p in plans:
        t: list[Tradeoff] = []
        for attr, label, fmt in (("cost_usd", "Cost", lambda v: f"${v:,}"), ("pax_delay_minutes", "Passenger delay", lambda v: f"{v:,} pax-min"), ("recovery_minutes", "Recovery time", lambda v: f"{v} min")):
            (lo, lo_id), (hi, hi_id) = best_worst(attr)
            v = getattr(p.metrics, attr)
            if lo == hi:
                continue
            if lo_id == p.id:
                t.append(Tradeoff(aspect=label, direction="pro", text=f"Best of the options on {label.lower()}: {fmt(v)} versus up to {fmt(hi)}."))
            elif hi_id == p.id:
                t.append(Tradeoff(aspect=label, direction="con", text=f"Worst of the options on {label.lower()}: {fmt(v)} versus {fmt(lo)} for the best."))
        m, b = p.metrics, p.baseline
        if m.cancelled_services > b.cancelled_services:
            t.append(Tradeoff(aspect="Cancellations", direction="con", text=f"Cancels {m.cancelled_services - b.cancelled_services} additional service(s), losing their revenue and requiring reaccommodation."))
        if m.cancelled_services < b.cancelled_services:
            t.append(Tradeoff(aspect="Cancellations", direction="pro", text=f"Restores {b.cancelled_services - m.cancelled_services} cancelled service(s)."))
        if m.crew_violations < b.crew_violations:
            t.append(Tradeoff(aspect="Crew", direction="pro", text=f"Resolves {b.crew_violations - m.crew_violations} crew duty-time violation(s)."))
        if m.crew_violations:
            t.append(Tradeoff(aspect="Crew", direction="con", text=f"{m.crew_violations} crew duty-time violation(s) remain, so the plan needs a controller override."))
        if m.stranded + m.missed_connections:
            t.append(Tradeoff(aspect="Passengers", direction="con", text=f"{m.stranded + m.missed_connections} passengers still without a confirmed itinerary."))
        else:
            t.append(Tradeoff(aspect="Passengers", direction="pro", text="Every broken itinerary receives a confirmed alternative."))
        holds = [a for a in p.actions if a.type == "hold_departure"]
        if holds:
            t.append(Tradeoff(aspect="Connections", direction="pro", text=f"Holds {len(holds)} departure(s) to protect connecting passengers, at the cost of delaying onboard travelers."))
        coaches = [a for a in p.actions if a.type == "add_coach"]
        if coaches:
            t.append(Tradeoff(aspect="Capacity", direction="pro", text=f"Adds {len(coaches) * 55} coach seats on corridors with no spare capacity."))
            t.append(Tradeoff(aspect="Journey time", direction="con", text="Coach legs are slower than air or rail and depend on road conditions."))
        if any(a.type == "swap_vehicle" for a in p.actions):
            t.append(Tradeoff(aspect="Fleet", direction="pro", text="Uses the hot spare to protect the remaining rotation; spare is unavailable for later events."))
        if any(a.type == "assign_standby" for a in p.actions):
            t.append(Tradeoff(aspect="Resources", direction="con", text=f"Consumes {sum(1 for a in p.actions if a.type == 'assign_standby')} standby crew(s), leaving less resilience for further events."))
        if p.params.get("reroute_max") and any("Rerouted" in a.description for a in p.actions):
            t.append(Tradeoff(aspect="Network", direction="con", text="Rerouted trains use slower alternate track and compete for limited slots."))
        p.tradeoffs = t


def propose(state: OpsState, d: Disruption, report: ImpactReport, supersedes: Optional[dict[str, RecoveryPlan]] = None, revision: int = 0) -> list[RecoveryPlan]:
    plans = [build_plan(state, d, report, k, {}, revision=revision, supersedes=(supersedes or {}).get(k).id if supersedes and k in supersedes else None) for k in KIND_ORDER]
    _rank(plans)
    _tradeoffs(plans)
    if supersedes:
        for p in plans:
            old = supersedes.get(p.kind)
            if old:
                p.diff = diff_plans(old, p)
    return plans


def revise(state: OpsState, plan: RecoveryPlan, d: Disruption, report: ImpactReport, new_params: dict[str, Any], siblings: list[RecoveryPlan]) -> RecoveryPlan:
    merged = dict(plan.params)
    specs = {s.key: s for s in plan.param_specs}
    for k, v in new_params.items():
        if k not in specs:
            if k in merged and merged[k] == v:
                continue  # echoing an unchanged, non-adjustable parameter is harmless
            raise ValueError(f"Unknown parameter '{k}'")
        sp = specs[k]
        if sp.type == "bool":
            if type(v) is not bool:
                raise ValueError(f"Parameter '{k}' must be a boolean")
            merged[k] = v
        else:
            if type(v) is not int:
                raise ValueError(f"Parameter '{k}' must be an integer")
            iv = v
            if sp.min is not None and iv < sp.min or sp.max is not None and iv > sp.max:
                raise ValueError(f"Parameter '{k}' must be between {sp.min} and {sp.max}")
            merged[k] = iv
    new = build_plan(state, d, report, plan.kind, merged, revision=plan.revision + 1, supersedes=plan.id)
    # Ranking is part of the preview result. Never mutate stored sibling plans
    # while calculating a read-only preview.
    others = [s.model_copy(deep=True) for s in siblings if s.id != plan.id and s.status == "proposed"] + [new]
    _rank(others)
    _tradeoffs(others)
    new.diff = diff_plans(plan, new)
    return new


def diff_plans(old: RecoveryPlan, new: RecoveryPlan) -> list[str]:
    out = []
    pairs = [("cost_usd", "Cost", lambda v: f"${v:,}"), ("pax_delay_minutes", "Passenger delay", lambda v: f"{v:,} pax-min"),
             ("recovery_minutes", "Recovery time", lambda v: f"{v} min"), ("cancelled_services", "Cancellations", str),
             ("stranded", "Stranded pax", str), ("missed_connections", "Missed-connection pax", str), ("crew_violations", "Crew violations", str)]
    for attr, label, fmt in pairs:
        a, b = getattr(old.metrics, attr), getattr(new.metrics, attr)
        if a != b:
            out.append(f"{label}: {fmt(a)} -> {fmt(b)}")
    if old.feasibility != new.feasibility:
        out.append(f"Feasibility: {old.feasibility.replace('_', ' ')} -> {new.feasibility.replace('_', ' ')}")
    if old.params != new.params:
        ch = [f"{k} {old.params.get(k)} -> {v}" for k, v in new.params.items() if old.params.get(k) != v]
        out.append("Parameters: " + ", ".join(ch))
    return out or ["No material change in outcome"]



