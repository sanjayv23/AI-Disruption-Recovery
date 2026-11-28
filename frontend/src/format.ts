export function hhmm(m: number): string {
  const day = Math.floor(m / 1440);
  const mm = ((m % 1440) + 1440) % 1440;
  const s = `${String(Math.floor(mm / 60)).padStart(2, "0")}:${String(mm % 60).padStart(2, "0")}`;
  return day > 0 ? `${s} +${day}d` : s;
}

export function dur(min: number): string {
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  const m = min % 60;
  return m ? `${h} h ${m} m` : `${h} h`;
}

export const usd = (n: number) => `$${Math.round(n).toLocaleString("en-US")}`;
export const usdK = (n: number) => (Math.abs(n) >= 1_000_000 ? `$${(n / 1_000_000).toFixed(2)}M` : Math.abs(n) >= 1000 ? `$${Math.round(n / 1000)}K` : `$${n}`);
export const num = (n: number) => Math.round(n).toLocaleString("en-US");

export const KIND_LABEL: Record<string, string> = {
  severe_weather: "Severe weather", runway_closure: "Runway closure", signaling_failure: "Signaling failure", equipment_breakdown: "Equipment breakdown",
};
export const STATUS_LABEL: Record<string, string> = {
  detected: "Detected", analysed: "Analysed", awaiting_decision: "Awaiting decision", mitigating: "Mitigating", resolved: "Resolved",
};
export const PLAN_STATUS_LABEL: Record<string, string> = {
  proposed: "Proposed", approved: "Approved", rejected: "Rejected", modified: "Modified", overridden: "Overridden", stale: "Superseded",
};
export const FEAS_LABEL: Record<string, string> = { feasible: "Feasible", feasible_with_risks: "Feasible with risks", infeasible: "Infeasible" };
export const LANG_LABEL: Record<string, string> = { en: "English", es: "Español", fr: "Français", de: "Deutsch", hi: "हिन्दी" };
export const OUTCOME_LABEL: Record<string, string> = { ok: "On track", delayed: "Delayed", missed_connection: "Missed connection", stranded: "Stranded" };
export const MODE_LABEL: Record<string, string> = { flight: "Flight", train: "Train", coach: "Coach" };

export function wallTime(iso: string): string {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
