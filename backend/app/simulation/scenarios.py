"""Scripted disruption scenarios. A scenario only perturbs the simulated feeds
(weather cells, asset health); the Detection Agent must then notice the anomaly."""
from __future__ import annotations

from collections import Counter
from typing import Any

from ..engine import hhmm
from ..models import WeatherCell
from ..state import OpsState

SCENARIOS: list[dict[str, Any]] = [
    {"id": "storm_jfk", "name": "Severe thunderstorm over JFK", "kind": "severe_weather",
     "description": "A fast-moving squall line produces lightning, 54-knot gusts and sub-2 km visibility. A ground stop is expected for about three hours at the New York hub.",
     "icon": "storm"},
    {"id": "runway_ord", "name": "Runway closure at O'Hare", "kind": "runway_closure",
     "description": "Debris is reported on Runway 10L/28R. The runway is closed for inspection and sweeping; all movements share the remaining runway.",
     "icon": "runway"},
    {"id": "signal_nec", "name": "Signaling failure, New York - Philadelphia", "kind": "signaling_failure",
     "description": "A relay failure blanks signal block NYP-PHL30 on the Northeast corridor. Trains are held until the block is restored.",
     "icon": "signal"},
    {"id": "aog_aircraft", "name": "Aircraft AOG (hydraulic fault)", "kind": "equipment_breakdown",
     "description": "The busiest remaining aircraft rotation is grounded with a hydraulic system fault. Its remaining legs have no aircraft.",
     "icon": "aircraft"},
    {"id": "cascade_second", "name": "Cascading event: second storm cell", "kind": "severe_weather",
     "description": "A second weather cell hits the airport carrying the most recovery capacity from the open plans, invalidating assumptions made by the first recovery plan. Use it to demonstrate dynamic replanning.",
     "icon": "cascade"},
]


def scenario_list(state: OpsState) -> list[dict[str, Any]]:
    out = []
    active = {d.scenario for d in state.disruptions.values() if d.status != "resolved"}
    for s in SCENARIOS:
        out.append({**s, "active": s["id"] in active, "triggered_count": state.scenarios_triggered.count(s["id"])})
    return out


def _storm(state: OpsState, node: str, duration: int, wind: int = 38, gust: int = 54) -> str:
    cell = WeatherCell(node_id=node, wind_kts=wind, gust_kts=gust, visibility_km=1.1, precip="thunderstorm", ceiling_ft=400, lightning=True, updated_at=state.clock)
    state.weather_overrides[node] = (cell, state.clock + duration)
    return f"Thunderstorm cell over {node}: gusts {gust} kt, visibility 1.1 km, expected clear {hhmm(state.clock + duration)}"


def _pick_cascade_node(state: OpsState) -> str:
    tally: Counter[str] = Counter()
    for p in state.plans.values():
        if p.status != "proposed":
            continue
        for a in p.actions:
            if a.type != "reaccommodate_batch":
                continue
            for asg in a.params["assignments"]:
                for sid in asg["new_legs"]:
                    s = state.services[sid]
                    for nid in (s.origin, s.dest):
                        n = state.nodes[nid]
                        if n.kind == "airport":
                            tally[nid] += state.bookings[asg["booking_id"]].pax_count
    for node, _ in tally.most_common():
        if node not in state.weather_overrides:
            return node
    for fallback in ("PHL", "BOS", "CLT"):
        if fallback not in state.weather_overrides:
            return fallback
    return "ATL"


def trigger(state: OpsState, scenario_id: str) -> str:
    ids = {s["id"] for s in SCENARIOS}
    if scenario_id not in ids:
        raise KeyError(scenario_id)
    active = [d for d in state.disruptions.values() if d.scenario == scenario_id and d.status != "resolved"]
    if active:
        raise ValueError(f"Scenario '{scenario_id}' is already active ({active[0].id}). Resolve or reset before triggering again.")
    state.scenarios_triggered.append(scenario_id)
    if scenario_id == "storm_jfk":
        if "JFK" in state.weather_overrides:
            raise ValueError("A weather event is already active at JFK.")
        return _storm(state, "JFK", 180)
    if scenario_id == "runway_ord":
        a = state.assets["RWY-ORD-A"]
        if a.status == "failed":
            raise ValueError("RWY-ORD-A is already closed.")
        a.status, a.health, a.notes = "failed", 0, "FOD/debris reported on runway; closed for inspection and sweep"
        state.restore_at["RWY-ORD-A"] = state.clock + 180
        return "RWY-ORD-A reports FAILED (debris). Estimated reopening " + hhmm(state.clock + 180)
    if scenario_id == "signal_nec":
        a = state.assets["SIG-NYP-PHL30"]
        if a.status == "failed":
            raise ValueError("SIG-NYP-PHL30 is already failed.")
        a.status, a.health, a.notes = "failed", 0, "Relay failure - block shows occupied; no train movements permitted"
        state.restore_at["SIG-NYP-PHL30"] = state.clock + 150
        return "SIG-NYP-PHL30 reports FAILED (relay). Estimated restoration " + hhmm(state.clock + 150)
    if scenario_id == "aog_aircraft":
        best, best_pax = None, -1
        for a in state.assets.values():
            if a.kind != "aircraft" or a.spare or a.status == "failed":
                continue
            legs = [s for s in state.services.values() if s.vehicle_id == a.id and s.est_dep > state.clock and not s.cancelled]
            if len(legs) >= 2:
                pax = sum(s.booked for s in legs)
                if pax > best_pax:
                    best, best_pax = a, pax
        if best is None:
            raise ValueError("No eligible aircraft rotation remains today.")
        best.status, best.health, best.notes = "failed", 5, "Hydraulic system B pressure loss; grounded (AOG)"
        state.restore_at[best.id] = state.clock + 480
        return f"{best.id} reports FAILED (hydraulic fault). Estimated repair {hhmm(state.clock + 480)}"
    if scenario_id == "cascade_second":
        node = _pick_cascade_node(state)
        return _storm(state, node, 150, wind=34, gust=49)
    raise KeyError(scenario_id)

