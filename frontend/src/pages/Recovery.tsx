import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { DecisionRequest, Disruption, PlanMetrics, RecoveryPlan } from "../api/types";
import { Badge, Card, Empty, ErrorBanner, Gauge, Icon, Meter, Modal, PageHead, SeverityBadge, SkeletonBlock, Spinner, Switch, useToast } from "../components/ui";
import { FEAS_LABEL, PLAN_STATUS_LABEL, dur, num, usd, usdK } from "../format";
import { useResource } from "../hooks/live";

type Dialog = { kind: "approve" | "reject" | "override" | "modify"; plan: RecoveryPlan } | null;
const feasTone = (f: string) => (f === "feasible" ? "ok" : f === "feasible_with_risks" ? "warn" : "crit");
const COLORS = ["#6c9bf0", "#43b98e", "#e3a948", "#b58cf0", "#e5645a"];

function delta(now: number, base: number, fmt: (n: number) => string) {
  const d = now - base;
  if (d === 0) return <small className="muted">same as baseline</small>;
  return <small className={d < 0 ? "better" : "worse"}>{d < 0 ? "▼" : "▲"} {fmt(Math.abs(d))} vs do-nothing baseline</small>;
}

export default function Recovery() {
  const { did } = useParams();
  const nav = useNavigate();
  const dis = useResource(() => api.disruptions(), []);
  const list = (dis.data ?? []).filter((d) => d.plan_count);
  const selected = did ?? list.find((d) => d.pending_plans)?.id ?? list[0]?.id;
  const [view, setView] = useState<"cards" | "compare">("cards");
  const [dialog, setDialog] = useState<Dialog>(null);
  const plans = useResource(() => (selected ? api.plans(selected) : Promise.resolve([] as RecoveryPlan[])), [selected]);
  const d = list.find((x) => x.id === selected);
  const toast = useToast();
  const [regen, setRegen] = useState(false);

  const proposed = (plans.data ?? []).filter((p) => p.status === "proposed").sort((a, b) => a.rank - b.rank);
  const history = (plans.data ?? []).filter((p) => p.status !== "proposed");

  const regenerate = async () => {
    if (!selected) return;
    setRegen(true);
    try { const r = await api.replan(selected); toast("ok", r.message); } catch (e) { toast("error", (e as Error).message); } finally { setRegen(false); }
  };

  return (
    <>
      <PageHead title="Recovery Plans" sub="Compare simulated strategies, then approve, modify, reject or override as the accountable controller.">
        {list.length > 0 && (
          <select className="select" style={{ width: 300, maxWidth: "100%" }} aria-label="Select disruption" value={selected} onChange={(e) => nav(`/recovery/${e.target.value}`)}>
            {list.map((x) => <option key={x.id} value={x.id}>{x.id} · {x.title} {x.pending_plans ? `(${x.pending_plans} pending)` : ""}</option>)}
          </select>
        )}
      </PageHead>

      {dis.error && <ErrorBanner message={dis.error} onRetry={dis.reload} />}
      {plans.error && <ErrorBanner message={plans.error} onRetry={plans.reload} />}

      {dis.loading ? <SkeletonBlock rows={6} /> : !selected ? (
        <Card><Empty icon="plan" title="No recovery plans yet">Plans are generated automatically after a disruption is detected and analysed.<Link className="btn sm" to="/simulator">Trigger a scenario</Link></Empty></Card>
      ) : (
        <>
          {d && <DisruptionStrip d={d} />}
          {d?.status === "mitigating" && <div className="banner ok" role="status"><Icon name="check" size={16} /><div>A plan has been approved and applied for this disruption. Operational records and passenger notifications were updated; see the audit log and communications.</div></div>}
          {d?.status === "resolved" && <div className="banner ok" role="status"><Icon name="check" size={16} /><div>This disruption is resolved.</div></div>}
          {d?.revision ? <div className="banner info" role="status"><Icon name="cascade" size={16} /><div><b>Replanned (revision {d.revision}).</b> A later event changed shared services or resources, so earlier plans were superseded. Each plan below shows what changed.</div></div> : null}

          {plans.loading ? <SkeletonBlock rows={8} /> : proposed.length === 0 ? (
            <Card>
              <Empty icon="plan" title={d?.status === "mitigating" || d?.status === "resolved" ? "No open plans" : "No open strategies"}>
                {d?.status === "awaiting_decision" ? "All strategies were rejected or superseded. Regenerate to get fresh options based on the current state." : "The decision for this disruption has been recorded."}
                {d?.status === "awaiting_decision" && <button className="btn primary" onClick={regenerate} disabled={regen}>{regen ? <Spinner /> : null} Regenerate strategies</button>}
              </Empty>
            </Card>
          ) : (
            <>
              <div className="row wrap">
                <div className="seg" role="group" aria-label="Plan view">
                  <button aria-pressed={view === "cards"} onClick={() => setView("cards")}>Plan cards</button>
                  <button aria-pressed={view === "compare"} onClick={() => setView("compare")}>Side-by-side comparison</button>
                </div>
                <span className="muted">{proposed.length} strategies, simulated on a copy of the live state. Nothing changes until you decide.</span>
              </div>
              {view === "cards" ? (
                <div className="plan-grid">{proposed.map((p) => <PlanCard key={p.id} plan={p} onAction={(kind) => setDialog({ kind, plan: p })} />)}</div>
              ) : <Compare plans={proposed} onAction={(kind, p) => setDialog({ kind, plan: p })} />}
            </>
          )}

          {history.length > 0 && (
            <Card title="Decision history for this disruption" flush>
              <ul className="list" style={{ padding: "0 16px" }}>
                {history.map((p) => (
                  <li key={p.id}>
                    <Badge tone={p.status === "approved" ? "ok" : p.status === "overridden" ? "warn" : p.status === "rejected" ? "danger" : "neutral"}>{PLAN_STATUS_LABEL[p.status]}</Badge>
                    <div className="grow"><b>{p.name}</b> <span className="muted mono">{p.id} r{p.revision}</span>
                      <div className="text-2">{usdK(p.metrics.cost_usd)} · recovery {dur(p.metrics.recovery_minutes)} · {p.decided_by ? `by ${p.decided_by}` : "no decision recorded"}</div>
                      {p.diff.length > 0 && p.status === "stale" && <div className="muted">Superseded by replan</div>}
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}

      {dialog?.kind === "approve" && <ApproveDialog plan={dialog.plan} onClose={() => setDialog(null)} />}
      {dialog?.kind === "reject" && <RejectDialog plan={dialog.plan} onClose={() => setDialog(null)} />}
      {dialog?.kind === "override" && <OverrideDialog plan={dialog.plan} onClose={() => setDialog(null)} />}
      {dialog?.kind === "modify" && <ModifyDialog plan={dialog.plan} onClose={() => setDialog(null)} />}
    </>
  );
}

function DisruptionStrip({ d }: { d: Disruption }) {
  return (
    <Card>
      <div className="row wrap" style={{ gap: 14 }}>
        <SeverityBadge severity={d.severity} score={d.severity_score} />
        <div className="grow"><b>{d.title}</b><div className="text-2">{d.summary}</div></div>
        {d.kpis && <div className="dis-stats">
          <div><b>{num(d.kpis.pax_affected)}</b><span>passengers</span></div>
          <div><b>{d.kpis.services_affected}</b><span>services</span></div>
          <div><b>{d.kpis.crew_violations}</b><span>crew breaches</span></div>
          <div><b>{usdK(d.kpis.cost_exposure_usd)}</b><span>exposure</span></div>
        </div>}
        <Link className="btn sm" to={`/disruptions/${d.id}`}>Impact analysis</Link>
      </div>
    </Card>
  );
}

function PlanCard({ plan: p, onAction }: { plan: RecoveryPlan; onAction: (k: "approve" | "reject" | "override" | "modify") => void }) {
  const m = p.metrics, b = p.baseline;
  const cost = Object.entries(m.cost_breakdown).filter(([, v]) => v > 0);
  const totalCost = cost.reduce((s, [, v]) => s + v, 0) || 1;
  return (
    <article className={`plan-card${p.recommended ? " recommended" : ""}`} aria-label={p.name}>
      <header>
        <div className="row wrap">
          {p.recommended && <Badge tone="info" dot>Recommended</Badge>}
          <Badge tone={feasTone(p.feasibility)}>{FEAS_LABEL[p.feasibility]}</Badge>
          <span className="muted right mono">{p.id} · r{p.revision} · rank {p.rank}</span>
        </div>
        <div className="row" style={{ alignItems: "flex-start", gap: 14 }}>
          <div className="grow"><h2>{p.name}</h2><p className="text-2" style={{ marginTop: 4 }}>{p.summary}</p></div>
          <div style={{ textAlign: "center" }}><Gauge value={p.confidence} label="Plan confidence" /><div className="muted" style={{ fontSize: 11 }}>confidence</div></div>
        </div>
      </header>
      <div className="metrics">
        <div className="metric"><span>Recovery time</span><b>{dur(m.recovery_minutes)}</b>{delta(m.recovery_minutes, b.recovery_minutes, dur)}</div>
        <div className="metric"><span>Operational cost</span><b>{usd(m.cost_usd)}</b>{delta(m.cost_usd, b.cost_usd, usdK)}</div>
        <div className="metric"><span>Passenger impact</span><b>{dur(m.avg_pax_delay)} avg</b>{delta(m.pax_delay_minutes, b.pax_delay_minutes, (n) => `${num(n)} pax-min`)}</div>
        <div className="metric"><span>Pax without seat</span><b>{num(m.stranded + m.missed_connections)}</b>{delta(m.stranded + m.missed_connections, b.stranded + b.missed_connections, num)}</div>
        <div className="metric"><span>Cancellations</span><b>{m.cancelled_services}</b>{delta(m.cancelled_services, b.cancelled_services, String)}</div>
        <div className="metric"><span>Crew violations</span><b style={{ color: m.crew_violations ? "var(--danger)" : undefined }}>{m.crew_violations}</b>{delta(m.crew_violations, b.crew_violations, String)}</div>
      </div>
      <div className="body">
        {p.diff.length > 0 && p.supersedes && (
          <div className="banner info" style={{ fontSize: 12.5 }}><Icon name="cascade" size={15} /><div><b>What changed vs previous version</b><ul style={{ margin: "4px 0 0", paddingLeft: 16 }}>{p.diff.map((x, i) => <li key={i}>{x}</li>)}</ul></div></div>
        )}
        {p.feasibility_issues.length > 0 && (
          <div className={`banner ${p.feasibility === "infeasible" ? "danger" : "warn"}`} style={{ fontSize: 12.5 }}><Icon name="alert" size={15} />
            <ul style={{ margin: 0, paddingLeft: 16 }}>{p.feasibility_issues.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
        )}
        <div>
          <h3 style={{ marginBottom: 6 }}>Trade-offs</h3>
          <div className="col" style={{ gap: 6 }}>{p.tradeoffs.map((t, i) => (
            <div key={i} className={`trade ${t.direction}`}><span className="mark" aria-label={t.direction === "pro" ? "Advantage" : "Drawback"}>{t.direction === "pro" ? "+" : "−"}</span><span>{t.text}</span></div>
          ))}</div>
        </div>
        <details>
          <summary style={{ cursor: "pointer", fontWeight: 600 }}>Confidence breakdown ({Math.round(p.confidence * 100)}%)</summary>
          <div className="col" style={{ marginTop: 10, gap: 10 }}>
            {p.confidence_factors.map((f) => (
              <div className="factor" key={f.name}><span>{f.name}</span><Meter value={f.score * 100} label={f.name} /><b>{Math.round(f.score * 100)}</b><small>{f.note}</small></div>
            ))}
          </div>
        </details>
        <details>
          <summary style={{ cursor: "pointer", fontWeight: 600 }}>Resource requirements</summary>
          <ul className="list" style={{ marginTop: 6 }}>{p.resources.map((r) => (
            <li key={r.name}><span className="grow">{r.name}</span><span className={r.ok ? "" : "worse"}>{r.qty} {r.unit} <span className="muted">of {r.available} available</span></span></li>
          ))}</ul>
        </details>
        <details>
          <summary style={{ cursor: "pointer", fontWeight: 600 }}>Cost breakdown and actions ({p.actions.length})</summary>
          <div className="stack-bar" style={{ marginTop: 10 }} role="img" aria-label="Cost breakdown">{cost.map(([k, v], i) => <span key={k} style={{ width: `${(v / totalCost) * 100}%`, background: COLORS[i % COLORS.length] }} title={`${k}: ${usd(v)}`} />)}</div>
          <div className="legend" style={{ marginTop: 6 }}>{cost.map(([k, v], i) => <span key={k}><i style={{ background: COLORS[i % COLORS.length] }} />{k} {usdK(v)}</span>)}</div>
          <ol style={{ margin: "10px 0 0", paddingLeft: 18 }} className="text-2">{p.actions.length ? p.actions.map((a, i) => <li key={i}>{a.description}</li>) : <li>No operational changes; monitor only.</li>}</ol>
        </details>
      </div>
      <footer>
        {p.feasibility === "infeasible"
          ? <button className="btn warn" onClick={() => onAction("override")}><Icon name="shield" size={14} /> Override…</button>
          : <button className="btn primary" onClick={() => onAction("approve")}><Icon name="check" size={14} /> Approve</button>}
        <button className="btn" onClick={() => onAction("modify")}>Modify</button>
        <button className="btn danger" onClick={() => onAction("reject")}>Reject</button>
        {p.feasibility !== "infeasible" && <button className="btn ghost" onClick={() => onAction("override")} title="Approve while recording an explicit deviation rationale">Override</button>}
      </footer>
    </article>
  );
}

function Compare({ plans, onAction }: { plans: RecoveryPlan[]; onAction: (k: "approve" | "override" | "modify" | "reject", p: RecoveryPlan) => void }) {
  const rows: { label: string; get: (m: PlanMetrics, p: RecoveryPlan) => number; fmt: (n: number) => string; lowBest: boolean }[] = [
    { label: "Recovery time", get: (m) => m.recovery_minutes, fmt: dur, lowBest: true },
    { label: "Operational cost", get: (m) => m.cost_usd, fmt: usd, lowBest: true },
    { label: "Passenger delay (pax-min)", get: (m) => m.pax_delay_minutes, fmt: num, lowBest: true },
    { label: "Average delay per affected pax", get: (m) => m.avg_pax_delay, fmt: dur, lowBest: true },
    { label: "Pax without itinerary", get: (m) => m.stranded + m.missed_connections, fmt: num, lowBest: true },
    { label: "Cancelled services", get: (m) => m.cancelled_services, fmt: String, lowBest: true },
    { label: "Crew violations", get: (m) => m.crew_violations, fmt: String, lowBest: true },
    { label: "Delayed services", get: (m) => m.services_delayed, fmt: String, lowBest: true },
    { label: "Confidence", get: (_m, p) => p.confidence * 100, fmt: (n) => `${Math.round(n)}%`, lowBest: false },
    { label: "Feasibility score", get: (_m, p) => p.feasibility_score * 100, fmt: (n) => `${Math.round(n)}%`, lowBest: false },
  ];
  return (
    <Card flush>
      <div className="table-wrap">
        <table className="tbl compare" aria-label="Plan comparison">
          <thead><tr><th>Metric</th>{plans.map((p) => <th key={p.id}>{p.name}{p.recommended ? " ★" : ""}</th>)}<th>Do-nothing baseline</th></tr></thead>
          <tbody>
            {rows.map((r) => {
              const vals = plans.map((p) => r.get(p.metrics, p));
              const best = r.lowBest ? Math.min(...vals) : Math.max(...vals);
              const worst = r.lowBest ? Math.max(...vals) : Math.min(...vals);
              const base = plans[0] ? r.get(plans[0].baseline, plans[0]) : 0;
              return (
                <tr key={r.label}>
                  <td className="text-2">{r.label}</td>
                  {vals.map((v, i) => <td key={i} className={best !== worst && v === best ? "best" : best !== worst && v === worst ? "worst" : ""}>{r.fmt(v)}</td>)}
                  <td className="muted">{r.label === "Confidence" || r.label === "Feasibility score" ? "-" : r.fmt(base)}</td>
                </tr>
              );
            })}
            <tr><td className="text-2">Feasibility</td>{plans.map((p) => <td key={p.id}><Badge tone={feasTone(p.feasibility)}>{FEAS_LABEL[p.feasibility]}</Badge></td>)}<td /></tr>
            <tr><td className="text-2">Actions</td>{plans.map((p) => <td key={p.id}>{p.actions.length}</td>)}<td /></tr>
            <tr><td /> {plans.map((p) => (
              <td key={p.id}><div className="row">
                {p.feasibility === "infeasible" ? <button className="btn sm warn" onClick={() => onAction("override", p)}>Override</button> : <button className="btn sm primary" onClick={() => onAction("approve", p)}>Approve</button>}
                <button className="btn sm" onClick={() => onAction("modify", p)}>Modify</button>
                <button className="btn sm danger" onClick={() => onAction("reject", p)}>Reject</button>
              </div></td>))}<td /></tr>
          </tbody>
        </table>
      </div>
      <div style={{ padding: "10px 16px 14px" }} className="help">Green marks the best option on a row, red the worst. Cost and passenger delay are measured by simulating each plan on a copy of the live state.</div>
    </Card>
  );
}

/* ------------------------------------------------------------- dialogs */
function useActor() {
  const [actor, setActor] = useState(() => localStorage.getItem("operator") ?? "Duty Controller");
  useEffect(() => localStorage.setItem("operator", actor), [actor]);
  return [actor, setActor] as const;
}

function useDecide(onClose: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async (planId: string, body: DecisionRequest) => {
    setBusy(true); setErr(null);
    try {
      const r = await api.decide(planId, body);
      toast("ok", r.message);
      onClose();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return { busy, err, run };
}

function PlanSummary({ plan }: { plan: RecoveryPlan }) {
  const m = plan.metrics;
  return (
    <div className="banner" style={{ flexDirection: "column", gap: 4 }}>
      <div className="row wrap"><b>{plan.name}</b><Badge tone={feasTone(plan.feasibility)}>{FEAS_LABEL[plan.feasibility]}</Badge><span className="muted mono">{plan.id}</span></div>
      <div className="text-2">{plan.actions.length} actions · cost {usd(m.cost_usd)} · recovery {dur(m.recovery_minutes)} · confidence {Math.round(plan.confidence * 100)}%</div>
    </div>
  );
}

function ApproveDialog({ plan, onClose }: { plan: RecoveryPlan; onClose: () => void }) {
  const [actor, setActor] = useActor();
  const [note, setNote] = useState("");
  const { busy, err, run } = useDecide(onClose);
  return (
    <Modal title="Approve recovery plan" onClose={onClose} dismissible={!busy} footer={<>
      <button className="btn" disabled={busy} onClick={onClose}>Cancel</button>
      <button className="btn primary" data-autofocus disabled={busy} onClick={() => run(plan.id, { action: "approve", actor, rationale: note })}>{busy && <Spinner />} Approve and apply</button></>}>
      <PlanSummary plan={plan} />
      <div className="banner info"><Icon name="info" size={15} /><div>Approving will apply {plan.actions.length} operational actions to the live state, re-accommodate passengers, close the alternative strategies and send personalised notifications (simulated delivery).</div></div>
      {plan.feasibility_issues.length > 0 && <div className="banner warn"><Icon name="alert" size={15} /><ul style={{ margin: 0, paddingLeft: 16 }}>{plan.feasibility_issues.map((x, i) => <li key={i}>{x}</li>)}</ul></div>}
      <div className="field"><label htmlFor="actor">Controller name</label><input id="actor" className="input" value={actor} onChange={(e) => setActor(e.target.value)} /></div>
      <div className="field"><label htmlFor="note">Note (optional)</label><textarea id="note" className="textarea" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why this plan?" /></div>
      {err && <ErrorBanner message={err} />}
    </Modal>
  );
}

function RejectDialog({ plan, onClose }: { plan: RecoveryPlan; onClose: () => void }) {
  const [actor, setActor] = useActor();
  const [why, setWhy] = useState("");
  const { busy, err, run } = useDecide(onClose);
  const ok = why.trim().length >= 8;
  return (
    <Modal title="Reject recovery plan" onClose={onClose} dismissible={!busy} footer={<>
      <button className="btn" disabled={busy} onClick={onClose}>Cancel</button>
      <button className="btn danger" disabled={busy || !ok} onClick={() => run(plan.id, { action: "reject", actor, rationale: why })}>{busy && <Spinner />} Reject plan</button></>}>
      <PlanSummary plan={plan} />
      <div className="field"><label htmlFor="actor">Controller name</label><input id="actor" className="input" value={actor} onChange={(e) => setActor(e.target.value)} /></div>
      <div className="field"><label htmlFor="why">Rationale (required, at least 8 characters)</label><textarea id="why" data-autofocus className="textarea" value={why} onChange={(e) => setWhy(e.target.value)} aria-invalid={!ok && why.length > 0} /></div>
      {err && <ErrorBanner message={err} />}
    </Modal>
  );
}

function OverrideDialog({ plan, onClose }: { plan: RecoveryPlan; onClose: () => void }) {
  const [actor, setActor] = useActor();
  const [why, setWhy] = useState("");
  const [ack, setAck] = useState<Record<string, boolean>>({});
  const { busy, err, run } = useDecide(onClose);
  const risks = plan.feasibility_issues;
  const allAck = risks.every((r) => ack[r]);
  const ok = why.trim().length >= 8 && allAck;
  return (
    <Modal title="Override with accepted risks" onClose={onClose} dismissible={!busy} footer={<>
      <button className="btn" disabled={busy} onClick={onClose}>Cancel</button>
      <button className="btn warn" disabled={busy || !ok} onClick={() => run(plan.id, { action: "override", actor, rationale: why, acknowledged_risks: risks })}>{busy && <Spinner />} Override and apply</button></>}>
      <PlanSummary plan={plan} />
      <div className="banner warn"><Icon name="alert" size={15} /><div>{plan.feasibility === "infeasible" ? "This plan breaches hard operational constraints. Overriding is recorded in the audit log with your rationale and the risks you accept." : "You are approving with an explicit deviation record. The override is stored in the audit log."}</div></div>
      {risks.length > 0 ? (
        <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
          <legend className="label" style={{ marginBottom: 6 }}>Acknowledge each risk</legend>
          <div className="col">{risks.map((r) => (
            <label key={r} className="row" style={{ alignItems: "flex-start", gap: 10 }}>
              <input type="checkbox" checked={!!ack[r]} onChange={(e) => setAck({ ...ack, [r]: e.target.checked })} style={{ marginTop: 4 }} /><span>{r}</span>
            </label>))}</div>
        </fieldset>
      ) : <p className="text-2">No outstanding risks are flagged for this plan.</p>}
      <div className="field"><label htmlFor="actor">Controller name</label><input id="actor" className="input" value={actor} onChange={(e) => setActor(e.target.value)} /></div>
      <div className="field"><label htmlFor="why">Rationale (required)</label><textarea id="why" data-autofocus className="textarea" value={why} onChange={(e) => setWhy(e.target.value)} placeholder="e.g. Regulator exemption granted for duty extension of 45 minutes." /></div>
      {err && <ErrorBanner message={err} />}
    </Modal>
  );
}

function ModifyDialog({ plan, onClose }: { plan: RecoveryPlan; onClose: () => void }) {
  const [actor, setActor] = useActor();
  const [params, setParams] = useState<Record<string, number | boolean>>(() => ({ ...plan.params }));
  const [preview, setPreview] = useState<RecoveryPlan | null>(null);
  const [pErr, setPErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const previewSeq = useRef(0);
  const { busy, err, run } = useDecide(onClose);
  const changed = useMemo(() => Object.fromEntries(Object.entries(params).filter(([k, v]) => plan.params[k] !== v)), [params, plan.params]);
  const dirty = Object.keys(changed).length > 0;

  useEffect(() => {
    const mine = ++previewSeq.current;
    setPreview(null);
    setPErr(null);
    if (!dirty) { setLoading(false); return; }
    setLoading(true);
    const t = window.setTimeout(() => {
      api.preview(plan.id, changed)
        .then((p) => { if (mine === previewSeq.current) { setPreview(p); setPErr(null); } })
        .catch((e: Error) => { if (mine === previewSeq.current) { setPErr(e.message); setPreview(null); } })
        .finally(() => { if (mine === previewSeq.current) setLoading(false); });
    }, 350);
    return () => { window.clearTimeout(t); };
  }, [changed, dirty, plan.id]);

  const rows: [string, (m: PlanMetrics) => string][] = [
    ["Cost", (m) => usd(m.cost_usd)], ["Recovery time", (m) => dur(m.recovery_minutes)], ["Passenger delay", (m) => `${num(m.pax_delay_minutes)} pax-min`],
    ["Pax without itinerary", (m) => num(m.stranded + m.missed_connections)], ["Cancellations", (m) => String(m.cancelled_services)], ["Crew violations", (m) => String(m.crew_violations)],
  ];

  return (
    <Modal wide title={`Modify: ${plan.name}`} onClose={onClose} dismissible={!busy} footer={<>
      <button className="btn" disabled={busy} onClick={onClose}>Cancel</button>
      <button className="btn" disabled={busy || loading || !dirty || !!pErr || !preview} onClick={() => run(plan.id, { action: "modify", actor, rationale: "Parameters adjusted by controller", params: changed })}>{busy && <Spinner />} Save as new revision</button>
      <button className="btn primary" title={preview?.feasibility === "infeasible" ? "Save the revision, then explicitly acknowledge its risks with Override." : undefined}
        disabled={busy || loading || !dirty || !!pErr || !preview || preview.feasibility === "infeasible"}
        onClick={() => run(plan.id, { action: "modify", actor, rationale: "Modified and approved by controller", params: changed, then_approve: true })}>{busy && <Spinner />} Save and approve</button></>}>
      <p className="text-2">Adjust the levers below. The plan is re-simulated on the live state so you can see the effect before saving.</p>
      <div className="grid cols-2">
        <div className="col" style={{ gap: 14 }}>
          {plan.param_specs.map((s) => (
            <div className="field" key={s.key}>
              {s.type === "bool" ? <Switch label={s.label} checked={!!params[s.key]} onChange={(v) => setParams({ ...params, [s.key]: v })} /> : (
                <>
                  <label htmlFor={`p-${s.key}`}>{s.label}: <b>{String(params[s.key])}</b></label>
                  <input id={`p-${s.key}`} className="range" type="range" min={s.min ?? 0} max={s.max ?? 100} step={s.step ?? 1} value={Number(params[s.key])} onChange={(e) => setParams({ ...params, [s.key]: Number(e.target.value) })} />
                </>
              )}
              <span className="help">{s.help}</span>
            </div>
          ))}
        </div>
        <div>
          <h3 style={{ marginBottom: 8 }}>Projected outcome {loading && <Spinner />}</h3>
          {!dirty ? <p className="muted">Change a lever to see a re-scored preview.</p> : pErr ? <ErrorBanner message={pErr} /> : preview ? (
            <>
              <table className="tbl" aria-label="Preview comparison"><thead><tr><th>Metric</th><th>Current</th><th>Modified</th></tr></thead><tbody>
                {rows.map(([l, f]) => <tr key={l}><td className="text-2">{l}</td><td>{f(plan.metrics)}</td><td><b>{f(preview.metrics)}</b></td></tr>)}
                <tr><td className="text-2">Feasibility</td><td>{FEAS_LABEL[plan.feasibility]}</td><td><Badge tone={feasTone(preview.feasibility)}>{FEAS_LABEL[preview.feasibility]}</Badge></td></tr>
                <tr><td className="text-2">Confidence</td><td>{Math.round(plan.confidence * 100)}%</td><td><b>{Math.round(preview.confidence * 100)}%</b></td></tr>
              </tbody></table>
              {preview.feasibility === "infeasible" && <div className="banner danger" style={{ marginTop: 8 }}>The modified plan is infeasible. Saving and approving will require acknowledging risks; it will be recorded as an override.</div>}
            </>
          ) : <p className="muted">Calculating...</p>}
        </div>
      </div>
      <div className="field"><label htmlFor="actor">Controller name</label><input id="actor" className="input" value={actor} onChange={(e) => setActor(e.target.value)} /></div>
      {err && <ErrorBanner message={err} />}
      <p className="help">Revisions supersede this plan; prior versions stay in the decision history.</p>
    </Modal>
  );
}


