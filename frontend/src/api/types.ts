export type Mode = "flight" | "train" | "coach";
export type Severity = "low" | "moderate" | "high" | "critical";
export type DisruptionKind = "severe_weather" | "runway_closure" | "signaling_failure" | "equipment_breakdown";
export type DisruptionStatus = "detected" | "analysed" | "awaiting_decision" | "mitigating" | "resolved";
export type PlanKind = "hold_resequence" | "cancel_consolidate" | "multimodal_bridge";
export type PlanStatus = "proposed" | "approved" | "rejected" | "modified" | "overridden" | "stale";
export type Feasibility = "feasible" | "feasible_with_risks" | "infeasible";
export type Lang = "en" | "es" | "fr" | "de" | "hi";

export interface Node { id: string; name: string; kind: "airport" | "station"; city: string; lat: number; lon: number; hub: boolean; terminal_capacity: number }
export interface RouteSummary { origin: string; dest: string; mode: Mode; services: number; delayed: number; cancelled: number; max_delay: number }
export interface Asset { id: string; name: string; kind: string; node_id: string | null; span_to: string | null; health: number; status: "operational" | "degraded" | "failed" | "maintenance"; notes: string; spare: boolean }
export interface NetworkData { nodes: Node[]; routes: RouteSummary[]; affected_nodes: string[]; failed_assets: Asset[] }

export interface Overview {
  clock: number; clock_label: string; speed: number; paused: boolean; version: number; pipeline_busy: boolean;
  otp_pct: number; services_total: number; services_delayed: number; services_cancelled: number;
  active_disruptions: number; severity: Record<Severity, number>; pax_affected_open: number; cost_exposure_open_usd: number;
  pax_without_itinerary: number; crew_violations: number; work_orders_open: number; notifications_sent: number; decisions: number;
  pending_plans: number; spend_usd: number; spend_breakdown: Record<string, number>; coaches_available: number; coaches_total: number;
  standby_crews_free: number; spare_vehicles_free: number;
}

export interface ServiceRow {
  id: string; number: string; mode: Mode; origin: string; dest: string; origin_name: string; dest_name: string;
  sched_dep: number; sched_arr: number; est_dep: number; est_arr: number; delay_min: number; arr_extra: number;
  vehicle_id: string; crew_ids: string[]; capacity: number; booked: number; load_pct: number; cancelled: boolean;
  cancel_reason: string | null; phase: "scheduled" | "en_route" | "arrived" | "cancelled"; disruption_ids: string[]; ops_note: string;
  asset_ids: string[];
}

export interface CrewRow { id: string; name: string; kind: string; base: string; duty_start: number; max_duty: number; standby: boolean; services: string[]; projected_duty_end: number | null; margin_min: number | null; violation: boolean }
export interface AssetRow { asset_id: string; name: string; kind: string; node_id: string | null; health: number; status: Asset["status"]; notes: string; spare: boolean }
export interface WeatherCell { node_id: string; wind_kts: number; gust_kts: number; visibility_km: number; precip: string; ceiling_ft: number; lightning: boolean; updated_at: number; source: string }
export interface CrowdReading { node_id: string; people: number; density_pct: number; level: "calm" | "busy" | "crowded" | "critical"; trend: "rising" | "steady" | "falling"; history: number[]; stranded_pax: number }
export interface StatusEvent { seq: number; time: number; service_id: string | null; kind: string; text: string }

export interface Evidence { source: string; ref: string; detail: string; value: number | null; threshold: number | null }
export interface ImpactKPIs {
  services_affected: number; flights_affected: number; trains_affected: number; cancelled: number; pax_affected: number; bookings_affected: number;
  missed_connections: number; stranded: number; crews_at_risk: number; crew_violations: number; total_delay_minutes: number; pax_delay_minutes: number; cost_exposure_usd: number;
}
export interface Disruption {
  id: string; kind: DisruptionKind; severity: Severity; severity_score: number; title: string; summary: string; node_ids: string[]; asset_ids: string[];
  start: number; expected_end: number; status: DisruptionStatus; confidence: number; evidence: Evidence[]; created_at: number; scenario: string | null;
  revision: number; related_ids: string[]; vehicle_id: string | null;
  kpis?: ImpactKPIs | null; pending_plans?: number; plan_count?: number; work_orders?: WorkOrder[];
}
export interface AffectedService { service_id: string; number: string; mode: Mode; route: string; sched_dep: number; est_dep: number; delay_min: number; cancelled: boolean; cause: "direct" | "propagated"; pax: number; seats_left: number; reason: string }
export interface AffectedBooking { booking_id: string; pnr: string; name: string; tier: string; pax_count: number; route: string; outcome: "delayed" | "missed_connection" | "stranded"; delay_min: number; priority_score: number; priority_label: "critical" | "high" | "medium" | "low"; priority_reasons: string[]; already_rebooked: boolean; legs: string[] }
export interface AffectedCrew { crew_id: string; name: string; kind: string; duty_start: number; projected_duty_end: number; max_duty: number; margin_min: number; violation: boolean; services: string[] }
export interface Bottleneck { ref: string; name: string; severity: Severity; description: string; dependents: number }
export interface AltCorridor { origin_city: string; dest_city: string; pax_needing: number; seats_available: number; modes: string[]; note: string }
export interface DependencyEdge { asset_id: string; asset_name: string; status: string; service_ids: string[] }
export interface ImpactReport {
  disruption_id: string; computed_at: number; revision: number; kpis: ImpactKPIs; services: AffectedService[]; bookings: AffectedBooking[]; crews: AffectedCrew[];
  bottlenecks: Bottleneck[]; corridors: AltCorridor[]; dependencies: DependencyEdge[]; secondary_notes: string[]; scope_services: string[]; scope_bookings: string[];
}

export interface PlanAction { type: string; params: Record<string, unknown>; description: string }
export interface PlanMetrics {
  recovery_minutes: number; cost_usd: number; cost_breakdown: Record<string, number>; pax_affected: number; pax_delay_minutes: number; avg_pax_delay: number;
  missed_connections: number; stranded: number; cancelled_services: number; crew_violations: number; services_delayed: number;
}
export interface ResourceNeed { name: string; qty: number; unit: string; available: number; ok: boolean }
export interface ConfidenceFactor { name: string; score: number; note: string }
export interface Tradeoff { aspect: string; direction: "pro" | "con"; text: string }
export interface ParamSpec { key: string; label: string; type: "int" | "bool"; min: number | null; max: number | null; step: number | null; help: string }
export interface RecoveryPlan {
  id: string; disruption_id: string; kind: PlanKind; name: string; summary: string; revision: number; status: PlanStatus; params: Record<string, number | boolean>;
  param_specs: ParamSpec[]; actions: PlanAction[]; metrics: PlanMetrics; baseline: PlanMetrics; resources: ResourceNeed[]; feasibility: Feasibility; feasibility_score: number;
  feasibility_issues: string[]; confidence: number; confidence_factors: ConfidenceFactor[]; tradeoffs: Tradeoff[]; recommended: boolean; rank: number; objective: number;
  supersedes: string | null; diff: string[]; created_at: number; decided_by: string | null;
}
export interface Decision { id: string; plan_id: string; disruption_id: string; action: "approve" | "reject" | "modify" | "override"; actor: string; rationale: string; sim_time: number; wall_time: string; resulting_plan_id: string | null; summary: string; accepted_risks: string[]; notifications_sent: number }
export interface DecisionRequest { action: Decision["action"]; actor?: string; rationale?: string; params?: Record<string, number | boolean>; then_approve?: boolean; acknowledged_risks?: string[] }
export interface DecisionResult { decision: Decision; plan: RecoveryPlan; notifications_sent: number; message: string }

export interface Notification {
  id: string; booking_id: string; passenger_name: string; pnr: string; language: Lang; channel: "email" | "sms" | "app"; kind: "rebooked" | "delay" | "action_required" | "update" | "self_service";
  subject: string; body: string; itinerary_before: string[]; itinerary_after: string[]; delay_min: number; sim_time: number; wall_time: string; disruption_id: string | null; decision_id: string | null; delivery: string; read: boolean; translated?: boolean;
}
export interface Paged<T> { total: number; items: T[] }
export interface BookingRow { id: string; pnr: string; name: string; tier: string; language: Lang; pax_count: number; fare: string; needs: string[]; route: string; legs: string[]; status: string; outcome: "ok" | "delayed" | "missed_connection" | "stranded"; delay_min: number; planned_arrival: number; notifications: number }
export interface BookingDetail extends Omit<BookingRow, "notifications"> {
  email: string; phone: string; legs_detail: ServiceRow[]; original_legs: string[]; priority_score: number; priority_label: string; priority_reasons: string[]; history: string[]; notifications: Notification[];
}
export interface RebookOption {
  option_id: string; legs: string[]; legs_detail: { id: string; number: string; mode: Mode; origin: string; dest: string; dep: number; arr: number; delay: number; seats_left: number }[];
  depart: number; arrive: number; duration_min: number; transfers: number; modes: Mode[]; seats_left: number; delay_vs_plan: number; extra_min: number; fee_usd: number;
  eligibility: "free_change" | "fee_applies" | "ineligible"; eligibility_note: string; recommended: boolean;
}
export interface WorkOrder {
  id: string; asset_id: string; asset_name: string; node_id: string | null; disruption_id: string | null; title: string; priority: "P1" | "P2" | "P3" | "P4"; category: "corrective" | "preventive";
  window_start: number; window_end: number; est_hours: number; skill: string; parts: string[]; steps: string[]; dependent_services: number; status: "open" | "in_progress" | "completed"; created_at: number;
}
export interface AgentInfo { name: string; role: string; inputs: string[]; outputs: string[]; boundary: string; protocol: string; status: string; runs: number; failed: number; avg_ms: number; last_summary: string; last_run_at: string | null }
export interface AgentRun { id: string; agent: string; status: "running" | "succeeded" | "failed" | "waiting"; sim_time: number; wall_time: string; duration_ms: number; trigger: string; summary: string; disruption_id: string | null }
export interface AgentsData { agents: AgentInfo[]; runs: AgentRun[]; pipeline_busy: boolean }
export interface AuditEntry { seq: number; wall_time: string; sim_time: number; actor: string; action: string; subject: string; summary: string; rationale: string; before: string; after: string; disruption_id: string | null }
export interface Scenario { id: string; name: string; kind: DisruptionKind; description: string; icon: string; active: boolean; triggered_count: number }

