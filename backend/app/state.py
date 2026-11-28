"""Shared operational state: the single source of truth every agent reads and writes."""
from __future__ import annotations

import copy
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from .data.seed import START_CLOCK, build_seed
from .models import (
    AgentRun, Asset, AuditEntry, Booking, Crew, Decision, Disruption, ImpactReport, Node,
    Notification, RecoveryPlan, Service, StatusEvent, WeatherCell, WorkOrder,
)


def wall_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class OpsState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.reset()

    # ------------------------------------------------------------------ init
    def reset(self) -> None:
        # Keep stream cursors monotonic across a demo reset so connected SSE
        # clients cannot mistake new events for old ones.
        prior_version = getattr(self, "version", 0)
        prior_event_seq = getattr(self, "event_seq", 0)
        seed = build_seed()
        self.nodes: dict[str, Node] = {n.id: n for n in seed.nodes}
        self.assets: dict[str, Asset] = seed.assets
        self.services: dict[str, Service] = seed.services
        self.crews: dict[str, Crew] = seed.crews
        self.bookings: dict[str, Booking] = seed.bookings
        self.coaches_available: int = seed.coaches_available
        self.coaches_total: int = seed.coaches_available
        self.clock: int = START_CLOCK
        self.speed: int = 1  # simulated minutes per real second
        self.paused: bool = False
        self.weather_overrides: dict[str, tuple[WeatherCell, int]] = {}
        self.disruptions: dict[str, Disruption] = {}
        self.impacts: dict[str, ImpactReport] = {}
        self.plans: dict[str, RecoveryPlan] = {}
        self.decisions: list[Decision] = []
        self.notifications: dict[str, Notification] = {}
        self.work_orders: dict[str, WorkOrder] = {}
        self.agent_runs: list[AgentRun] = []
        self.audit: list[AuditEntry] = []
        self.status_events: list[StatusEvent] = []
        self.ledger: dict[str, int] = {}
        self.total_spend: dict[str, int] = {}
        self.crowd_history: dict[str, list[int]] = {}
        self.events: list[dict[str, Any]] = []  # SSE ring buffer
        self.event_seq = prior_event_seq
        self.version = prior_version
        self.counters: dict[str, int] = {}
        self.pipeline_busy = False
        self.scenarios_triggered: list[str] = []
        self.restore_at: dict[str, int] = {}
        self.pending_scenario: Optional[str] = None

    # --------------------------------------------------------------- helpers
    def next_id(self, prefix: str) -> str:
        self.counters[prefix] = self.counters.get(prefix, 0) + 1
        return f"{prefix}-{self.counters[prefix]:04d}"

    def bump(self, kind: str, **data: Any) -> None:
        self.version += 1
        self.event_seq += 1
        self.events.append({"seq": self.event_seq, "kind": kind, "version": self.version, "data": data})
        if len(self.events) > 300:
            del self.events[:100]

    def add_audit(self, actor: str, action: str, subject: str, summary: str, rationale: str = "",
                  before: str = "", after: str = "", disruption_id: Optional[str] = None) -> AuditEntry:
        entry = AuditEntry(
            seq=len(self.audit) + 1, wall_time=wall_now(), sim_time=self.clock, actor=actor, action=action,
            subject=subject, summary=summary, rationale=rationale, before=before, after=after, disruption_id=disruption_id,
        )
        self.audit.append(entry)
        self.bump("audit", action=action)
        return entry

    def log_status(self, kind: str, text: str, service_id: Optional[str] = None) -> None:
        self.status_events.append(StatusEvent(seq=len(self.status_events) + 1, time=self.clock, service_id=service_id, kind=kind, text=text))
        if len(self.status_events) > 600:
            del self.status_events[:200]

    def fork(self) -> "OpsState":
        """Cheap copy used by planners: mutable operational entities are deep-copied,
        reference data (nodes, assets) are shared read-only."""
        f = OpsState.__new__(OpsState)
        f.lock = threading.RLock()
        f.nodes = self.nodes
        f.assets = self.assets
        f.services = {k: v.model_copy(deep=True) for k, v in self.services.items()}
        f.crews = {k: v.model_copy(deep=True) for k, v in self.crews.items()}
        f.bookings = {k: v.model_copy(deep=True) for k, v in self.bookings.items()}
        f.coaches_available = self.coaches_available
        f.coaches_total = self.coaches_total
        f.clock = self.clock
        f.counters = copy.copy(self.counters)
        f.ledger = {}
        f.total_spend = {}
        return f

    def snapshot(self) -> dict[str, Any]:
        """Deep snapshot used to roll back an all-or-nothing pipeline run."""
        return {k: copy.deepcopy(v) for k, v in self.__dict__.items() if k != "lock"}

    def restore(self, snapshot: dict[str, Any]) -> None:
        """Restore a snapshot while preserving the lock object."""
        for key in [k for k in self.__dict__ if k != "lock"]:
            delattr(self, key)
        for key, value in snapshot.items():
            setattr(self, key, value)


