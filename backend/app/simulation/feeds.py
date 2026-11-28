"""Simulated real-time feeds: weather, asset health, service status and crowd density.

These are deterministic simulations. They are NOT connected to any external provider.
"""
from __future__ import annotations

import math
from typing import Any

from ..engine import eval_booking, break_context, hhmm, propagate
from ..models import CrowdReading, WeatherCell
from ..state import OpsState


def _wobble(node_id: str, clock: int, scale: float) -> float:
    seed = sum(ord(c) for c in node_id)
    return math.sin(clock / 47.0 + seed) * scale


def weather_feed(state: OpsState) -> list[WeatherCell]:
    cells: list[WeatherCell] = []
    for n in state.nodes.values():
        ov = state.weather_overrides.get(n.id)
        if ov and state.clock < ov[1]:
            cell = ov[0].model_copy(update={"updated_at": state.clock})
            cells.append(cell)
            continue
        wind = int(9 + _wobble(n.id, state.clock, 4))
        cells.append(WeatherCell(
            node_id=n.id, wind_kts=wind, gust_kts=wind + 6, visibility_km=round(9.5 + _wobble(n.id, state.clock + 90, 0.5), 1),
            precip="none", ceiling_ft=int(5200 + _wobble(n.id, state.clock, 600)), lightning=False, updated_at=state.clock,
        ))
    return cells


def asset_health_feed(state: OpsState) -> list[dict[str, Any]]:
    return [{"asset_id": a.id, "name": a.name, "kind": a.kind, "node_id": a.node_id, "health": a.health, "status": a.status, "notes": a.notes, "spare": a.spare}
            for a in state.assets.values()]


def crowd_feed(state: OpsState, record: bool = False) -> list[CrowdReading]:
    people = {nid: 0.0 for nid in state.nodes}
    stranded = {nid: 0 for nid in state.nodes}
    clock = state.clock
    for s in state.services.values():
        if s.cancelled:
            continue
        if clock <= s.est_dep <= clock + 75:
            people[s.origin] += s.booked * 0.55
        if clock - 20 <= s.est_arr <= clock + 10:
            people[s.dest] += s.booked * 0.30
        if s.delay_min >= 30 and clock <= s.est_dep <= clock + 240:
            people[s.origin] += s.booked * 0.45
    for b in state.bookings.values():
        ev = eval_booking(state, b)
        if ev.outcome in ("stranded", "missed_connection"):
            node, ready, _keep = break_context(state, b, ev)
            people[node] += b.pax_count
            stranded[node] += b.pax_count
    out: list[CrowdReading] = []
    for nid, n in state.nodes.items():
        total = int(people[nid] + 60 + 40 * (1 + math.sin((clock - 360) / 180.0)) * (1.5 if n.hub else 1))
        pct = int(100 * total / n.terminal_capacity)
        hist = state.crowd_history.setdefault(nid, [])
        if record or not hist:
            hist.append(pct)
            del hist[:-24]
        prev = hist[-2] if len(hist) > 1 else pct
        trend = "rising" if pct > prev + 2 else "falling" if pct < prev - 2 else "steady"
        level = "critical" if pct >= 100 else "crowded" if pct >= 75 else "busy" if pct >= 45 else "calm"
        out.append(CrowdReading(node_id=nid, people=total, density_pct=pct, level=level, trend=trend,
                                history=list(hist[-12:]) + ([pct] if not record else []), stranded_pax=stranded[nid]))
    return out


def advance_clock(state: OpsState, minutes: int) -> list[str]:
    """Advance simulated time. Returns human-readable notes of what changed."""
    notes: list[str] = []
    old = state.clock
    state.clock += minutes
    propagate(state)
    for s in sorted(state.services.values(), key=lambda s: s.est_dep):
        if s.cancelled:
            continue
        if old < s.est_dep <= state.clock:
            state.log_status("departed", f"{s.number} {s.origin}→{s.dest} departed {hhmm(s.est_dep)}" + (f" (+{s.delay_min} min)" if s.delay_min >= 15 else ""), s.id)
        if old < s.est_arr <= state.clock:
            state.log_status("arrived", f"{s.number} arrived {s.dest} {hhmm(s.est_arr)}", s.id)
    for nid, (_cell, expiry) in list(state.weather_overrides.items()):
        if state.clock >= expiry:
            del state.weather_overrides[nid]
            state.log_status("restored", f"Weather at {nid} has cleared; operations resuming")
            notes.append(f"Weather cleared at {nid}")
    for aid, t in list(state.restore_at.items()):
        if state.clock >= t:
            a = state.assets[aid]
            a.status, a.health, a.notes = "operational", 96, "Restored to service"
            del state.restore_at[aid]
            state.log_status("restored", f"{a.name} restored to service")
            notes.append(f"{a.name} restored")
    crowd_feed(state, record=True)
    return notes
