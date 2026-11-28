"""Impact Analysis Agent.

Responsibility: compute the cascading consequences of a disruption (delay propagation
along vehicle rotations, missed connections, crew duty-time, passenger priority,
alternative capacity, dependencies and bottlenecks).
Decision boundary: read-only. It simulates on a forked copy of the state and returns
effects; the Operations Controller decides whether to commit them.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from ..engine import (
    Effect, RouteIndex, apply_effects, break_context, compute_effects, crew_duties, eval_booking,
    evaluate_scope, priority, propagate, route_label,
)
from ..models import (
    AffectedBooking, AffectedCrew, AffectedService, AltCorridor, Bottleneck, DependencyEdge,
    Disruption, ImpactKPIs, ImpactReport,
)
from ..state import OpsState

AGENT = "Impact Analysis Agent"


def analyze(state: OpsState, d: Disruption) -> tuple[ImpactReport, dict[str, Effect]]:
    """First-time analysis of a newly detected disruption."""
    effects = compute_effects(state, d)
    fork = state.fork()
    apply_effects(fork, effects, d.id)
    scope: set[str] = set()
    for sid, s in fork.services.items():
        live = state.services[sid]
        if (s.cancelled and not live.cancelled) or s.delay_min > live.delay_min or s.arr_extra > live.arr_extra:
            scope.add(sid)
    report = build_report(fork, d, scope, set(), state)
    return report, effects


def reanalyze(state: OpsState, d: Disruption, prior: Optional[ImpactReport], extra_services: set[str]) -> ImpactReport:
    """Re-analysis against current live state (used when new events force a replan)."""
    scope = set(prior.scope_services) if prior else set()
    scope |= extra_services
    prior_bk = set(prior.scope_bookings) if prior else set()
    return build_report(state, d, scope, prior_bk, state)


def build_report(st: OpsState, d: Disruption, scope: set[str], prior_bookings: set[str], live: OpsState) -> ImpactReport:
    # bookings touching scope services (plus previously affected bookings)
    bk_rows: list[AffectedBooking] = []
    bk_scope: set[str] = set()
    for b in st.bookings.values():
        if b.id not in prior_bookings and not any(l in scope for l in b.legs):
            continue
        ev = eval_booking(st, b)
        bk_scope.add(b.id)
        if ev.outcome == "ok":
            continue
        score, label, reasons = priority(st, b, ev)
        first, last = st.services[b.original_legs[0]], st.services[b.original_legs[-1]]
        bk_rows.append(AffectedBooking(
            booking_id=b.id, pnr=b.pnr, name=b.name, tier=b.tier, pax_count=b.pax_count, route=f"{first.origin}→{last.dest}",
            outcome=ev.outcome if ev.outcome != "ok" else "delayed", delay_min=ev.delay, priority_score=score, priority_label=label,
            priority_reasons=reasons, already_rebooked=b.status == "rebooked", legs=list(b.legs),
        ))
    bk_rows.sort(key=lambda r: -r.priority_score)

    svc_rows: list[AffectedService] = []
    for sid in scope:
        s = st.services[sid]
        direct = d.id in s.disruption_ids
        if s.cancelled:
            reason = s.cancel_reason or "Cancelled"
        elif d.id in s.disruption_ids and s.ops_note:
            reason = s.ops_note
        else:
            reason = "Knock-on delay along the vehicle rotation" if s.delay_min else s.ops_note or "Affected"
        svc_rows.append(AffectedService(
            service_id=s.id, number=s.number, mode=s.mode, route=route_label(s), sched_dep=s.sched_dep, est_dep=s.est_dep,
            delay_min=s.delay_min + s.arr_extra, cancelled=s.cancelled, cause="direct" if direct else "propagated",
            pax=s.booked, seats_left=s.seats_left, reason=reason,
        ))
    svc_rows.sort(key=lambda r: (not r.cancelled, -r.delay_min))

    crews: list[AffectedCrew] = []
    for c in crew_duties(st):
        if any(sid in scope for sid in c.services) and (c.margin_min < 120 or c.violation):
            crews.append(c)
    crews.sort(key=lambda c: c.margin_min)

    metrics = evaluate_scope(st, scope, bk_scope)
    pax_total = sum(r.pax_count for r in bk_rows)
    missed = sum(r.pax_count for r in bk_rows if r.outcome == "missed_connection")
    stranded = sum(r.pax_count for r in bk_rows if r.outcome == "stranded")
    kpis = ImpactKPIs(
        services_affected=len(svc_rows), flights_affected=sum(1 for r in svc_rows if r.mode == "flight"),
        trains_affected=sum(1 for r in svc_rows if r.mode == "train"), cancelled=sum(1 for r in svc_rows if r.cancelled),
        pax_affected=pax_total, bookings_affected=len(bk_rows), missed_connections=missed, stranded=stranded,
        crews_at_risk=len(crews), crew_violations=sum(1 for c in crews if c.violation),
        total_delay_minutes=sum(r.delay_min for r in svc_rows if not r.cancelled),
        pax_delay_minutes=metrics.pax_delay_minutes, cost_exposure_usd=metrics.cost_usd,
    )

    # corridors needing capacity
    need: dict[tuple[str, str], int] = defaultdict(int)
    for b in st.bookings.values():
        if b.id not in bk_scope:
            continue
        ev = eval_booking(st, b)
        if ev.outcome in ("stranded", "missed_connection"):
            node, _ready, _k = break_context(st, b, ev)
            need[(st.nodes[node].city, st.nodes[st.services[b.original_legs[-1]].dest].city)] += b.pax_count
    idx = RouteIndex(st)
    corridors: list[AltCorridor] = []
    for (oc, dc), pax in sorted(need.items(), key=lambda kv: -kv[1])[:8]:
        direct = [legs[0] for legs, _ in idx.candidates(oc, dc) if len(legs) == 1]
        seats = sum(s.seats_left for s in direct)
        modes = sorted({s.mode for s in direct}) or []
        note = "Direct capacity covers demand" if seats >= pax else ("Direct capacity short - connections or charter required" if direct else "No direct alternative today")
        corridors.append(AltCorridor(origin_city=oc, dest_city=dc, pax_needing=pax, seats_available=seats, modes=modes, note=note))

    # dependencies and bottlenecks
    deps: list[DependencyEdge] = []
    for aid in d.asset_ids:
        a = st.assets[aid]
        sids = [s.id for s in st.services.values() if aid in s.asset_ids and s.id in scope]
        deps.append(DependencyEdge(asset_id=aid, asset_name=a.name, status=a.status, service_ids=sids))
    if d.kind in ("severe_weather", "runway_closure"):
        for a in st.assets.values():
            if a.kind == "runway" and a.node_id in d.node_ids and a.id not in d.asset_ids:
                sids = [s.id for s in st.services.values() if a.id in s.asset_ids and s.id in scope]
                deps.append(DependencyEdge(asset_id=a.id, asset_name=a.name, status=a.status, service_ids=sids))

    bottlenecks: list[Bottleneck] = []
    per_node: dict[str, list[AffectedService]] = defaultdict(list)
    for r in svc_rows:
        s = st.services[r.service_id]
        per_node[s.origin].append(r)
    for nid, rows in sorted(per_node.items(), key=lambda kv: -len(kv[1]))[:3]:
        pax = sum(r.pax for r in rows)
        bottlenecks.append(Bottleneck(ref=nid, name=st.nodes[nid].name, severity="high" if len(rows) >= 4 else "moderate",
                                      description=f"{len(rows)} affected departures carrying {pax} passengers", dependents=len(rows)))
    for c in corridors:
        if c.seats_available < c.pax_needing:
            bottlenecks.append(Bottleneck(ref=f"{c.origin_city}-{c.dest_city}", name=f"{c.origin_city} to {c.dest_city} capacity", severity="high" if c.seats_available == 0 else "moderate",
                                          description=f"{c.pax_needing} passengers need seats, {c.seats_available} direct seats free", dependents=c.pax_needing))
    viol = [c for c in crews if c.violation]
    if viol:
        bottlenecks.append(Bottleneck(ref="crew", name="Crew duty limits", severity="critical" if len(viol) > 1 else "high",
                                      description=f"{len(viol)} crew team(s) projected to exceed duty limits", dependents=len(viol)))
    hub_conn = defaultdict(int)
    for r in bk_rows:
        if r.outcome == "missed_connection":
            b = st.bookings[r.booking_id]
            hub_conn[break_context(st, b, eval_booking(st, b))[0]] += r.pax_count
    for nid, pax in sorted(hub_conn.items(), key=lambda kv: -kv[1])[:2]:
        bottlenecks.append(Bottleneck(ref=nid, name=f"{nid} connection bank", severity="high" if pax >= 25 else "moderate",
                                      description=f"{pax} passengers miss connections at {nid}", dependents=pax))

    notes: list[str] = []
    rebooked_hit = [r for r in bk_rows if r.already_rebooked]
    if rebooked_hit:
        notes.append(f"{sum(r.pax_count for r in rebooked_hit)} passengers who were already re-accommodated by an earlier decision are affected again.")
    other = [x for x in live.disruptions.values() if x.id != d.id and x.status != "resolved"]
    if other:
        notes.append("Overlaps with open disruptions: " + ", ".join(x.id for x in other) + ". Capacity assumptions were computed against current operational state.")

    return ImpactReport(
        disruption_id=d.id, computed_at=st.clock, revision=d.revision, kpis=kpis, services=svc_rows, bookings=bk_rows, crews=crews,
        bottlenecks=bottlenecks, corridors=corridors, dependencies=deps, secondary_notes=notes,
        scope_services=sorted(scope), scope_bookings=sorted(bk_scope),
    )

