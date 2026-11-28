import type {
  AgentsData, Asset, AssetRow, AuditEntry, BookingDetail, BookingRow, CrewRow, CrowdReading, Decision, DecisionRequest, DecisionResult,
  Disruption, ImpactReport, NetworkData, Notification, Overview, Paged, RebookOption, RecoveryPlan, Scenario, ServiceRow, StatusEvent,
  WeatherCell, WorkOrder, Lang,
} from "./types";

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...init });
  } catch {
    throw new ApiError("Cannot reach the backend. Is the API server running on port 8000?", 0);
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail)) msg = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch { /* keep default */ }
    throw new ApiError(msg, res.status);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) => req<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
const qs = (o: Record<string, string | number | undefined>) => {
  const p = new URLSearchParams();
  Object.entries(o).forEach(([k, v]) => v !== undefined && v !== "" && p.set(k, String(v)));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const api = {
  overview: () => req<Overview>("/api/overview"),
  network: () => req<NetworkData>("/api/network"),
  services: () => req<ServiceRow[]>("/api/services"),
  crews: () => req<CrewRow[]>("/api/crews"),
  assets: () => req<AssetRow[]>("/api/assets"),
  weather: () => req<WeatherCell[]>("/api/weather"),
  crowd: () => req<CrowdReading[]>("/api/crowd"),
  statusFeed: () => req<StatusEvent[]>("/api/status-feed?limit=40"),
  disruptions: () => req<Disruption[]>("/api/disruptions"),
  disruption: (id: string) => req<Disruption>(`/api/disruptions/${id}`),
  impact: (id: string) => req<ImpactReport>(`/api/disruptions/${id}/impact`),
  plans: (id: string) => req<RecoveryPlan[]>(`/api/disruptions/${id}/plans`),
  replan: (id: string) => post<{ plans: RecoveryPlan[]; message: string }>(`/api/disruptions/${id}/replan`),
  preview: (planId: string, params: Record<string, number | boolean>) => post<RecoveryPlan>(`/api/plans/${planId}/preview`, { params }),
  decide: (planId: string, body: DecisionRequest) => post<DecisionResult>(`/api/plans/${planId}/decision`, body),
  decisions: () => req<Decision[]>("/api/decisions"),
  audit: (o: { q?: string; actor?: string; action?: string }) => req<AuditEntry[]>(`/api/audit${qs(o)}`),
  bookings: (o: { q?: string; outcome?: string; limit?: number; offset?: number }) => req<Paged<BookingRow>>(`/api/bookings${qs(o)}`),
  booking: (id: string) => req<BookingDetail>(`/api/bookings/${id}`),
  options: (id: string) => req<{ booking_state: string; options: RebookOption[] }>(`/api/bookings/${id}/options`),
  rebook: (id: string, optionId: string) => post<{ booking_id: string; legs: string[]; fee_usd: number; notification: Notification }>(`/api/bookings/${id}/rebook`, { option_id: optionId }),
  notifications: (o: { q?: string; kind?: string; disruption_id?: string; limit?: number; offset?: number }) => req<Paged<Notification>>(`/api/notifications${qs(o)}`),
  notification: (id: string, lang?: Lang) => req<Notification>(`/api/notifications/${id}${qs({ lang })}`),
  workOrders: () => req<WorkOrder[]>("/api/work-orders"),
  setWorkOrder: (id: string, status: WorkOrder["status"]) => post<WorkOrder>(`/api/work-orders/${id}/status`, { status }),
  agents: () => req<AgentsData>("/api/agents"),
  scenarios: () => req<Scenario[]>("/api/scenarios"),
  trigger: (id: string) => post<{ message: string; disruptions: string[] }>(`/api/scenarios/${id}/trigger`),
  sim: (action: "pause" | "resume" | "speed" | "advance" | "reset", value?: number) => post<{ clock: number; clock_label: string; paused: boolean; speed: number }>("/api/sim/control", { action, value }),
};

export type { Asset };
