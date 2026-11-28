"""Infrastructure Fault Triage Agent.

Responsibility: turn asset faults into prioritised maintenance work orders with repair
windows and the services that depend on the asset. Also raises preventive work orders
for degraded assets.
Decision boundary: never changes operational plans or service state.
"""
from __future__ import annotations

from ..engine import hhmm
from ..models import Disruption, WorkOrder
from ..state import OpsState

AGENT = "Infrastructure Fault Triage Agent"

SPECS = {
    "runway": ("Debris sweep, surface inspection and friction test", "Airfield maintenance", ["Sweeper truck", "FOD inspection kit", "Friction tester"],
               ["Close runway and confirm NOTAM", "Sweep and recover debris", "Inspect surface and lighting", "Friction test and sign-off", "Reopen to ATC"]),
    "signal_block": ("Replace failed track relay and re-prove block", "Signal & telecoms engineer", ["Track relay unit TR-4", "Axle-counter evaluator board", "Test set"],
                     ["Isolate block and apply protection", "Locate fault on relay rack", "Replace relay unit", "Functional test and train-detection proving", "Hand back to signaller"]),
    "aircraft": ("Hydraulic system B pump replacement and leak check", "Line maintenance (B1/B2)", ["Engine-driven hydraulic pump", "Seal kit", "Hydraulic fluid"],
                 ["Depressurise system and tag out", "Replace engine-driven pump", "Replace seals and service fluid", "Pressure and leak test", "Release to service (CRS)"]),
    "trainset": ("Traction/brake fault rectification", "Depot fitter", ["Brake control module", "Traction contactor"],
                 ["Isolate trainset", "Diagnose fault code", "Replace module", "Static and dynamic test", "Release to service"]),
}
PREVENTIVE = {
    "escalator": ("Drive-chain replacement", "Mechanical technician", ["Drive chain set", "Lubricant"], ["Isolate unit", "Replace chain", "Load test"]),
    "track_switch": ("Point-machine overhaul", "Signal & telecoms engineer", ["Point machine motor", "Detection rods"], ["Isolate switch", "Overhaul machine", "Test locking and detection"]),
    "baggage_system": ("Sorter belt motor replacement", "Electro-mechanical technician", ["Belt drive motor", "Thermal sensor"], ["Lock out", "Replace motor", "Run-in test"]),
    "gate_area": ("Boarding-bridge hydraulic seal replacement", "Hydraulic technician", ["Seal kit", "Hydraulic oil"], ["Isolate bridge", "Replace seals", "Pressure test"]),
}


def triage(state: OpsState, d: Disruption) -> list[WorkOrder]:
    out: list[WorkOrder] = []
    for aid in d.asset_ids:
        a = state.assets[aid]
        if a.kind not in SPECS:
            continue
        title, skill, parts, steps = SPECS[a.kind]
        deps = len([s for s in state.services.values() if aid in s.asset_ids and not s.cancelled or (s.vehicle_id == aid)])
        wo = WorkOrder(
            id=state.next_id("WO"), asset_id=aid, asset_name=a.name, node_id=a.node_id, disruption_id=d.id, title=title,
            priority="P1" if deps >= 4 else "P2", category="corrective", window_start=state.clock, window_end=d.expected_end,
            est_hours=round((d.expected_end - state.clock) / 60, 1), skill=skill, parts=parts, steps=steps,
            dependent_services=deps, created_at=state.clock,
        )
        state.work_orders[wo.id] = wo
        out.append(wo)
    if d.kind == "severe_weather":
        for a in state.assets.values():
            if a.kind == "runway" and a.node_id in d.node_ids:
                n = len([s for s in state.services.values() if a.id in s.asset_ids])
                wo = WorkOrder(
                    id=state.next_id("WO"), asset_id=a.id, asset_name=a.name, node_id=a.node_id, disruption_id=d.id,
                    title="Post-storm surface, lighting and FOD inspection", priority="P2", category="corrective",
                    window_start=d.expected_end, window_end=d.expected_end + 45, est_hours=0.75, skill="Airfield maintenance",
                    parts=["Inspection vehicle", "Lighting test kit"], steps=["Drive runway inspection", "Check approach and edge lighting", "Remove debris", "Report to ATC"],
                    dependent_services=n, created_at=state.clock,
                )
                state.work_orders[wo.id] = wo
                out.append(wo)
    return out


def seed_preventive(state: OpsState) -> None:
    for a in state.assets.values():
        if a.status == "degraded" and a.kind in PREVENTIVE:
            title, skill, parts, steps = PREVENTIVE[a.kind]
            deps = len([s for s in state.services.values() if a.node_id in (s.origin, s.dest)]) if a.node_id else 0
            wo = WorkOrder(
                id=state.next_id("WO"), asset_id=a.id, asset_name=a.name, node_id=a.node_id, title=title,
                priority="P3" if a.health < 65 else "P4", category="preventive", window_start=23 * 60 + 30, window_end=29 * 60,
                est_hours=5.5, skill=skill, parts=parts, steps=steps, dependent_services=deps, created_at=state.clock,
            )
            state.work_orders[wo.id] = wo
