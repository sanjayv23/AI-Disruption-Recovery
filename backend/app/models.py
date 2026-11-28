"""Domain models and API contracts (Pydantic v2).

Time convention: all simulation times are integer minutes since 00:00 of the
simulated operating day.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Mode = Literal["flight", "train", "coach"]
Phase = Literal["scheduled", "en_route", "arrived", "cancelled"]
Tier = Literal["platinum", "gold", "silver", "standard"]
Severity = Literal["low", "moderate", "high", "critical"]
DisruptionKind = Literal["severe_weather", "runway_closure", "signaling_failure", "equipment_breakdown"]
DisruptionStatus = Literal["detected", "analysed", "awaiting_decision", "mitigating", "resolved"]
PlanKind = Literal["hold_resequence", "cancel_consolidate", "multimodal_bridge"]
PlanStatus = Literal["proposed", "approved", "rejected", "modified", "overridden", "stale"]
Feasibility = Literal["feasible", "feasible_with_risks", "infeasible"]


class Node(BaseModel):
    id: str
    name: str
    kind: Literal["airport", "station"]
    city: str
    lat: float
    lon: float
    hub: bool = False
    terminal_capacity: int = 1200  # people the terminal comfortably holds


class Asset(BaseModel):
    id: str
    name: str
    kind: Literal[
        "runway", "gate_area", "baggage_system", "signal_block", "track_switch",
        "escalator", "platform", "aircraft", "trainset",
    ]
    node_id: Optional[str] = None
    span_to: Optional[str] = None  # signal blocks span two stations
    health: int = 100
    status: Literal["operational", "degraded", "failed", "maintenance"] = "operational"
    notes: str = ""
    spare: bool = False


class Service(BaseModel):
    id: str
    number: str
    mode: Mode
    origin: str
    dest: str
    sched_dep: int
    sched_arr: int
    vehicle_id: str
    crew_ids: list[str] = Field(default_factory=list)
    capacity: int
    booked: int = 0
    asset_ids: list[str] = Field(default_factory=list)
    direct_delay: int = 0
    arr_extra: int = 0
    delay_min: int = 0
    est_dep: int = 0
    est_arr: int = 0
    cancelled: bool = False
    cancel_reason: Optional[str] = None
    phase: Phase = "scheduled"
    disruption_ids: list[str] = Field(default_factory=list)
    ops_note: str = ""

    @property
    def seats_left(self) -> int:
        return max(0, self.capacity - self.booked)


class Booking(BaseModel):
    id: str
    pnr: str
    name: str
    tier: Tier
    language: Literal["en", "es", "fr", "de", "hi"] = "en"
    needs: list[str] = Field(default_factory=list)
    email: str
    phone: str
    pax_count: int = 1
    fare: Literal["flex", "standard", "basic"] = "standard"
    legs: list[str]
    original_legs: list[str]
    planned_arrival: int
    extra_min: int = 0  # ground-transfer minutes added by re-accommodation
    status: Literal["confirmed", "disrupted", "rebooked", "stranded"] = "confirmed"
    notification_ids: list[str] = Field(default_factory=list)
    change_history: list[str] = Field(default_factory=list)


class Crew(BaseModel):
    id: str
    name: str
    kind: Literal["flight_deck", "train_crew"]
    base: str
    duty_start: int
    max_duty: int
    standby: bool = False


class WeatherCell(BaseModel):
    node_id: str
    wind_kts: int
    gust_kts: int
    visibility_km: float
    precip: Literal["none", "rain", "snow", "thunderstorm"]
    ceiling_ft: int
    lightning: bool
    updated_at: int
    source: str = "simulated-weather-feed"


class StatusEvent(BaseModel):
    seq: int
    time: int
    service_id: Optional[str] = None
    kind: Literal["departed", "arrived", "delayed", "cancelled", "restored", "info"]
    text: str


class CrowdReading(BaseModel):
    node_id: str
    people: int
    density_pct: int
    level: Literal["calm", "busy", "crowded", "critical"]
    trend: Literal["rising", "steady", "falling"]
    history: list[int]
    stranded_pax: int = 0


class Evidence(BaseModel):
    source: Literal["weather", "asset_health", "status"]
    ref: str
    detail: str
    value: Optional[float] = None
    threshold: Optional[float] = None


class Disruption(BaseModel):
    id: str
    kind: DisruptionKind
    severity: Severity
    severity_score: int
    title: str
    summary: str
    node_ids: list[str]
    asset_ids: list[str]
    start: int
    expected_end: int
    status: DisruptionStatus = "detected"
    confidence: float
    evidence: list[Evidence]
    created_at: int
    scenario: Optional[str] = None
    revision: int = 0
    related_ids: list[str] = Field(default_factory=list)
    vehicle_id: Optional[str] = None


# ---------------------------------------------------------------- impact
class AffectedService(BaseModel):
    service_id: str
    number: str
    mode: Mode
    route: str
    sched_dep: int
    est_dep: int
    delay_min: int
    cancelled: bool
    cause: Literal["direct", "propagated"]
    pax: int
    seats_left: int
    reason: str


class AffectedBooking(BaseModel):
    booking_id: str
    pnr: str
    name: str
    tier: Tier
    pax_count: int
    route: str
    outcome: Literal["delayed", "missed_connection", "stranded"]
    delay_min: int
    priority_score: int
    priority_label: Literal["critical", "high", "medium", "low"]
    priority_reasons: list[str]
    already_rebooked: bool = False
    legs: list[str]


class AffectedCrew(BaseModel):
    crew_id: str
    name: str
    kind: str
    duty_start: int
    projected_duty_end: int
    max_duty: int
    margin_min: int
    violation: bool
    services: list[str]


class Bottleneck(BaseModel):
    ref: str
    name: str
    severity: Severity
    description: str
    dependents: int


class AltCorridor(BaseModel):
    origin_city: str
    dest_city: str
    pax_needing: int
    seats_available: int
    modes: list[str]
    note: str


class DependencyEdge(BaseModel):
    asset_id: str
    asset_name: str
    status: str
    service_ids: list[str]


class ImpactKPIs(BaseModel):
    services_affected: int
    flights_affected: int
    trains_affected: int
    cancelled: int
    pax_affected: int
    bookings_affected: int
    missed_connections: int
    stranded: int
    crews_at_risk: int
    crew_violations: int
    total_delay_minutes: int
    pax_delay_minutes: int
    cost_exposure_usd: int


class ImpactReport(BaseModel):
    disruption_id: str
    computed_at: int
    revision: int
    kpis: ImpactKPIs
    services: list[AffectedService]
    bookings: list[AffectedBooking]
    crews: list[AffectedCrew]
    bottlenecks: list[Bottleneck]
    corridors: list[AltCorridor]
    dependencies: list[DependencyEdge]
    secondary_notes: list[str] = Field(default_factory=list)
    scope_services: list[str] = Field(default_factory=list)
    scope_bookings: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------ plans
class PlanAction(BaseModel):
    type: Literal[
        "set_delay", "cancel_service", "swap_vehicle", "add_coach",
        "assign_standby", "reaccommodate_batch", "hold_departure",
    ]
    params: dict[str, Any] = Field(default_factory=dict)
    description: str


class PlanMetrics(BaseModel):
    recovery_minutes: int
    cost_usd: int
    cost_breakdown: dict[str, int]
    pax_affected: int
    pax_delay_minutes: int
    avg_pax_delay: int
    missed_connections: int
    stranded: int
    cancelled_services: int
    crew_violations: int
    services_delayed: int


class ResourceNeed(BaseModel):
    name: str
    qty: int
    unit: str
    available: int
    ok: bool


class ConfidenceFactor(BaseModel):
    name: str
    score: float
    note: str


class Tradeoff(BaseModel):
    aspect: str
    direction: Literal["pro", "con"]
    text: str


class ParamSpec(BaseModel):
    key: str
    label: str
    type: Literal["int", "bool"]
    min: Optional[int] = None
    max: Optional[int] = None
    step: Optional[int] = None
    help: str = ""


class RecoveryPlan(BaseModel):
    id: str
    disruption_id: str
    kind: PlanKind
    name: str
    summary: str
    revision: int = 0
    status: PlanStatus = "proposed"
    params: dict[str, Any]
    param_specs: list[ParamSpec]
    actions: list[PlanAction]
    metrics: PlanMetrics
    baseline: PlanMetrics
    resources: list[ResourceNeed]
    feasibility: Feasibility
    feasibility_score: float
    feasibility_issues: list[str]
    confidence: float
    confidence_factors: list[ConfidenceFactor]
    tradeoffs: list[Tradeoff]
    recommended: bool = False
    rank: int = 0
    objective: float = 0.0
    supersedes: Optional[str] = None
    diff: list[str] = Field(default_factory=list)
    created_at: int
    decided_by: Optional[str] = None


class Decision(BaseModel):
    id: str
    plan_id: str
    disruption_id: str
    action: Literal["approve", "reject", "modify", "override"]
    actor: str
    rationale: str
    sim_time: int
    wall_time: str
    resulting_plan_id: Optional[str] = None
    summary: str
    accepted_risks: list[str] = Field(default_factory=list)
    notifications_sent: int = 0


class Notification(BaseModel):
    id: str
    booking_id: str
    passenger_name: str
    pnr: str
    language: str
    channel: Literal["email", "sms", "app"]
    kind: Literal["rebooked", "delay", "action_required", "update", "self_service"]
    subject: str
    body: str
    itinerary_before: list[str]
    itinerary_after: list[str]
    delay_min: int
    sim_time: int
    wall_time: str
    disruption_id: Optional[str] = None
    decision_id: Optional[str] = None
    delivery: str = "simulated-delivered"
    read: bool = False


class WorkOrder(BaseModel):
    id: str
    asset_id: str
    asset_name: str
    node_id: Optional[str] = None
    disruption_id: Optional[str] = None
    title: str
    priority: Literal["P1", "P2", "P3", "P4"]
    category: Literal["corrective", "preventive"]
    window_start: int
    window_end: int
    est_hours: float
    skill: str
    parts: list[str]
    steps: list[str]
    dependent_services: int
    status: Literal["open", "in_progress", "completed"] = "open"
    created_at: int


class AgentRun(BaseModel):
    id: str
    agent: str
    status: Literal["running", "succeeded", "failed", "waiting"]
    sim_time: int
    wall_time: str
    duration_ms: int = 0
    trigger: str
    summary: str
    disruption_id: Optional[str] = None
    detail: dict[str, Any] = Field(default_factory=dict)


class AuditEntry(BaseModel):
    seq: int
    wall_time: str
    sim_time: int
    actor: str
    action: str
    subject: str
    summary: str
    rationale: str = ""
    before: str = ""
    after: str = ""
    disruption_id: Optional[str] = None


# ------------------------------------------------------------- API payloads
class DecisionRequest(BaseModel):
    action: Literal["approve", "reject", "modify", "override"]
    actor: str = "controller"
    rationale: str = ""
    params: Optional[dict[str, Any]] = None
    then_approve: bool = False
    acknowledged_risks: list[str] = Field(default_factory=list)


class PreviewRequest(BaseModel):
    params: dict[str, Any]


class RebookRequest(BaseModel):
    option_id: str


class SimControl(BaseModel):
    action: Literal["pause", "resume", "speed", "advance", "reset"]
    value: Optional[int] = None


class WorkOrderUpdate(BaseModel):
    status: Literal["open", "in_progress", "completed"]


class RebookOption(BaseModel):
    option_id: str
    legs: list[str]
    legs_detail: list[dict[str, Any]]
    depart: int
    arrive: int
    duration_min: int
    transfers: int
    modes: list[str]
    seats_left: int
    delay_vs_plan: int
    extra_min: int
    fee_usd: int
    eligibility: Literal["free_change", "fee_applies", "ineligible"]
    eligibility_note: str
    recommended: bool = False
