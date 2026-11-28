"""Disruption Detection Agent.

Responsibility: watch weather, asset-health and status feeds, classify anomalies and
raise Disruption records with evidence, severity and confidence.
Decision boundary: detection only. It never proposes or applies operational actions.
"""
from __future__ import annotations

from ..engine import hhmm
from ..models import Disruption, Evidence
from ..simulation.feeds import weather_feed
from ..state import OpsState

AGENT = "Disruption Detection Agent"


def _key(d: Disruption) -> str:
    return f"wx:{d.node_ids[0]}" if d.kind == "severe_weather" else f"asset:{d.asset_ids[0]}"


def _severity(score: int) -> str:
    return "critical" if score >= 75 else "high" if score >= 55 else "moderate" if score >= 35 else "low"


def _scope_count(state: OpsState, node: str | None, asset: str | None, vehicle: str | None, end: int) -> int:
    n = 0
    for s in state.services.values():
        if s.cancelled or s.phase == "arrived" or s.est_dep > end:
            continue
        if (node and node in (s.origin, s.dest)) or (asset and asset in s.asset_ids) or (vehicle and s.vehicle_id == vehicle):
            n += 1
    return n


def scan(state: OpsState) -> list[Disruption]:
    open_keys = {_key(d) for d in state.disruptions.values() if d.status != "resolved"}
    found: list[Disruption] = []

    def register(d: Disruption) -> None:
        if _key(d) in open_keys:
            return
        d.scenario = state.pending_scenario
        state.disruptions[d.id] = d
        open_keys.add(_key(d))
        found.append(d)

    # ---- weather feed
    for cell in weather_feed(state):
        ev: list[Evidence] = []
        if cell.lightning and cell.gust_kts >= 45:
            ev.append(Evidence(source="weather", ref=cell.node_id, detail=f"Lightning with gusts {cell.gust_kts} kt", value=cell.gust_kts, threshold=45))
        elif cell.gust_kts >= 50:
            ev.append(Evidence(source="weather", ref=cell.node_id, detail=f"Gusts {cell.gust_kts} kt", value=cell.gust_kts, threshold=50))
        if cell.visibility_km < 1.6:
            ev.append(Evidence(source="weather", ref=cell.node_id, detail=f"Visibility {cell.visibility_km} km below minima", value=cell.visibility_km, threshold=1.6))
        if cell.precip == "thunderstorm":
            ev.append(Evidence(source="weather", ref=cell.node_id, detail="Thunderstorm cell overhead", value=None, threshold=None))
        if not ev:
            continue
        override = state.weather_overrides.get(cell.node_id)
        end = override[1] if override else state.clock + 120
        node = state.nodes[cell.node_id]
        scope = _scope_count(state, cell.node_id, None, None, end)
        score = min(100, 15 + 3 * scope + (end - state.clock) // 5 + (10 if node.hub else 0))
        register(Disruption(
            id=state.next_id("DIS"), kind="severe_weather", severity=_severity(score), severity_score=score,
            title=f"Severe weather at {node.name}", summary=f"Ground stop expected at {cell.node_id} until about {hhmm(end)}; {scope} services in the affected window.",
            node_ids=[cell.node_id], asset_ids=[], start=state.clock, expected_end=end,
            confidence=round(min(0.99, 0.78 + 0.06 * len(ev)), 2), evidence=ev, created_at=state.clock,
        ))

    # ---- asset-health feed
    for a in state.assets.values():
        if a.status != "failed" and not (a.kind == "signal_block" and a.health < 35):
            continue
        end = state.restore_at.get(a.id, state.clock + 240)
        ev = [Evidence(source="asset_health", ref=a.id, detail=f"{a.name}: status {a.status}, health {a.health}%. {a.notes}", value=a.health, threshold=35)]
        if a.kind == "runway":
            node = state.nodes[a.node_id]
            scope = _scope_count(state, a.node_id, None, None, end)
            score = min(100, 20 + 2 * scope + (end - state.clock) // 5 + (10 if node.hub else 0))
            register(Disruption(
                id=state.next_id("DIS"), kind="runway_closure", severity=_severity(score), severity_score=score,
                title=f"Runway closed: {a.name}", summary=f"Capacity at {a.node_id} reduced to one runway until about {hhmm(end)}; {scope} movements exposed.",
                node_ids=[a.node_id], asset_ids=[a.id], start=state.clock, expected_end=end, confidence=0.96, evidence=ev, created_at=state.clock,
            ))
        elif a.kind == "signal_block":
            scope = _scope_count(state, None, a.id, None, end)
            score = min(100, 25 + 4 * scope + (end - state.clock) // 5)
            register(Disruption(
                id=state.next_id("DIS"), kind="signaling_failure", severity=_severity(score), severity_score=score,
                title=f"Signaling failure: {a.id}", summary=f"No train movements through {a.id} until about {hhmm(end)}; {scope} trains depend on this block.",
                node_ids=[x for x in (a.node_id, a.span_to) if x], asset_ids=[a.id], start=state.clock, expected_end=end,
                confidence=0.95, evidence=ev, created_at=state.clock,
            ))
        elif a.kind in ("aircraft", "trainset") and not a.spare:
            scope = _scope_count(state, None, None, a.id, 1440)
            score = min(100, 20 + 6 * scope + (end - state.clock) // 12)
            register(Disruption(
                id=state.next_id("DIS"), kind="equipment_breakdown", severity=_severity(score), severity_score=score,
                title=f"Equipment breakdown: {a.id}", summary=f"{a.id} is out of service until about {hhmm(end)}; {scope} remaining legs have no vehicle.",
                node_ids=[], asset_ids=[a.id], start=state.clock, expected_end=end, confidence=0.97, evidence=ev, created_at=state.clock,
                vehicle_id=a.id,
            ))
    return found
