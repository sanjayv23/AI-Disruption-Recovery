"""Initialise (or re-initialise) the operational state with the demo day."""
from __future__ import annotations

from .agents import triage
from .engine import propagate
from .simulation import feeds
from .state import OpsState


def bootstrap(state: OpsState, reset: bool = True) -> None:
    with state.lock:
        if reset:
            state.reset()
        propagate(state)
        triage.seed_preventive(state)
        for _ in range(8):  # warm-up of the crowd history so charts are not empty
            state.clock += 1
            feeds.crowd_feed(state, record=True)
        state.clock -= 8
        propagate(state)
        state.add_audit("system", "initialised", "ops-state", f"Demo day initialised: {len(state.services)} services, {len(state.bookings)} bookings, {len(state.crews)} crew teams, {len(state.assets)} assets (synthetic seeded data)")
        state.bump("reset")

