import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { AffectedBooking, AffectedCrew, AffectedService, Disruption } from "../api/types";
import {
  Badge, Card, DataTable, Empty, ErrorBanner, Gauge, Icon, Kpi, ModeIcon, PageHead, SeverityBadge, SkeletonBlock, Tabs, delayClass, type Column,
} from "../components/ui";
import { KIND_LABEL, OUTCOME_LABEL, STATUS_LABEL, dur, hhmm, num, usd, usdK } from "../format";
import { useResource } from "../hooks/live";

const statusTone = (s: string) => (s === "awaiting_decision" ? "warn" : s === "mitigating" ? "info" : s === "resolved" ? "ok" : "neutral");

export function DisruptionList() {
  const nav = useNavigate();
  const dis = useResource(() => api.disruptions(), []);
  const [status, setStatus] = useState("all");
  const [sev, setSev] = useState("all");
  const rows = (dis.data ?? []).filter((d) => (status === "all" || d.status === status) && (sev === "all" || d.severity === sev));

  const cols: Column<Disruption>[] = [
    { key: "id", header: "ID", sortValue: (d) => d.id, render: (d) => <span className="mono">{d.id}</span> },
    { key: "title", header: "Disruption", sortValue: (d) => d.title, render: (d) => <div><b>{d.title}</b><div className="muted">{KIND_LABEL[d.kind]}{d.revision ? ` · replanned r${d.revision}` : ""}</div></div> },
    { key: "sev", header: "Severity", sortValue: (d) => d.severity_score, render: (d) => <SeverityBadge severity={d.severity} score={d.severity_score} /> },
    { key: "status", header: "Status", sortValue: (d) => d.status, render: (d) => <Badge tone={statusTone(d.status)} dot>{STATUS_LABEL[d.status]}</Badge> },
    { key: "window", header: "Window", sortValue: (d) => d.start, render: (d) => <span className="mono">{hhmm(d.start)}–{hhmm(d.expected_end)}</span>, hideSm: true },
    { key: "pax", header: "Pax affected", align: "right", sortValue: (d) => d.kpis?.pax_affected ?? 0, render: (d) => num(d.kpis?.pax_affected ?? 0) },
    { key: "cost", header: "Exposure", align: "right", sortValue: (d) => d.kpis?.cost_exposure_usd ?? 0, render: (d) => usdK(d.kpis?.cost_exposure_usd ?? 0), hideSm: true },
    { key: "plans", header: "Plans", align: "right", sortValue: (d) => d.pending_plans ?? 0, render: (d) => (d.pending_plans ? <Badge tone="info">{d.pending_plans} to review</Badge> : <span className="muted">-</span>) },
  ];

  return (
    <>
      <PageHead title="Disruptions" sub="Detected events with classification, severity and confidence." />
      {dis.error && <ErrorBanner message={dis.error} onRetry={dis.reload} />}
      <Card flush>
        {dis.loading ? <div className="card-body"><SkeletonBlock /></div> : (
          <DataTable
            label="Disruptions" rows={rows} columns={cols} rowKey={(d) => d.id} onRowClick={(d) => nav(`/disruptions/${d.id}`)} initialSort={{ key: "sev", dir: "desc" }}
            searchPlaceholder="Search by title, ID or type"
            tools={
              <>
                <select className="select" style={{ width: 170 }} aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}>
                  <option value="all">All statuses</option>
                  {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
                <select className="select" style={{ width: 150 }} aria-label="Filter by severity" value={sev} onChange={(e) => setSev(e.target.value)}>
                  <option value="all">All severities</option>
                  {["critical", "high", "moderate", "low"].map((s) => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}
                </select>
              </>
            }
            empty={<Empty icon="shield" title={(dis.data ?? []).length ? "No disruptions match these filters" : "No disruptions detected"}>{(dis.data ?? []).length ? "Clear a filter to see all events." : "Trigger a scenario from the Simulator to generate a disruption."}<Link className="btn sm" to="/simulator">Open simulator</Link></Empty>}
          />
        )}
      </Card>
    </>
  );
}

type Tab = "overview" | "services" | "passengers" | "crews" | "constraints";

export function DisruptionDetail() {
  const { id = "" } = useParams();
  const d = useResource(() => api.disruption(id), [id]);
  const rep = useResource(() => api.impact(id), [id]);
  const plans = useResource(() => api.plans(id), [id]);
  const [tab, setTab] = useState<Tab>("overview");
  const nav = useNavigate();
  const dis = d.data;
  const r = rep.data;

  if (d.error) return <><PageHead title="Disruption" /><ErrorBanner message={d.error} onRetry={d.reload} /><Link to="/disruptions">Back to disruptions</Link></>;
  if (!dis) return <SkeletonBlock rows={6} />;
  const pending = (plans.data ?? []).filter((p) => p.status === "proposed").length;

  const svcCols: Column<AffectedService>[] = [
    { key: "num", header: "Service", sortValue: (s) => s.number, render: (s) => <span className="row"><ModeIcon mode={s.mode} /><b>{s.number}</b></span> },
    { key: "route", header: "Route", sortValue: (s) => s.route, render: (s) => s.route },
    { key: "dep", header: "Sched. dep", sortValue: (s) => s.sched_dep, render: (s) => <span className="mono">{hhmm(s.sched_dep)}</span> },
    { key: "delay", header: "Delay", align: "right", sortValue: (s) => (s.cancelled ? 9999 : s.delay_min), render: (s) => s.cancelled ? <Badge tone="danger">Cancelled</Badge> : <span className={`pill-delay ${delayClass(s.delay_min)}`}>+{s.delay_min} min</span> },
    { key: "cause", header: "Cause", sortValue: (s) => s.cause, render: (s) => <Badge tone={s.cause === "direct" ? "warn" : "neutral"}>{s.cause === "direct" ? "Direct" : "Cascade"}</Badge> },
    { key: "pax", header: "Pax", align: "right", sortValue: (s) => s.pax, render: (s) => s.pax },
    { key: "seats", header: "Seats free", align: "right", sortValue: (s) => s.seats_left, render: (s) => s.seats_left, hideSm: true },
    { key: "reason", header: "Reason", sortValue: (s) => s.reason, render: (s) => <span className="text-2">{s.reason}</span>, hideSm: true },
  ];
  const bkCols: Column<AffectedBooking>[] = [
    { key: "name", header: "Passenger", sortValue: (b) => b.name, searchText: (b) => `${b.name} ${b.pnr} ${b.tier}`, render: (b) => <div><b>{b.name}</b> <span className="muted mono">{b.pnr}</span></div> },
    { key: "tier", header: "Tier", sortValue: (b) => b.tier, render: (b) => <span style={{ textTransform: "capitalize" }}>{b.tier}</span> },
    { key: "route", header: "Route", sortValue: (b) => b.route, render: (b) => b.route },
    { key: "pax", header: "Pax", align: "right", sortValue: (b) => b.pax_count, render: (b) => b.pax_count },
    { key: "out", header: "Outcome", sortValue: (b) => b.outcome, render: (b) => <Badge tone={b.outcome === "stranded" ? "danger" : b.outcome === "missed_connection" ? "warn" : "neutral"}>{OUTCOME_LABEL[b.outcome]}</Badge> },
    { key: "delay", header: "Delay", align: "right", sortValue: (b) => b.delay_min, render: (b) => <span className={`pill-delay ${delayClass(b.delay_min)}`}>{b.outcome === "delayed" ? `+${b.delay_min} min` : "unresolved"}</span> },
    { key: "prio", header: "Priority", align: "right", sortValue: (b) => b.priority_score, render: (b) => <Badge tone={b.priority_label === "critical" ? "crit" : b.priority_label === "high" ? "danger" : b.priority_label === "medium" ? "warn" : "neutral"} title={b.priority_reasons.join(", ")}>{b.priority_label} · {b.priority_score}</Badge> },
    { key: "why", header: "Priority drivers", sortValue: (b) => b.priority_reasons.join(","), render: (b) => <span className="text-2">{b.priority_reasons.slice(0, 3).join(", ") || "-"}{b.already_rebooked ? " · already rebooked" : ""}</span>, hideSm: true },
  ];
  const crewCols: Column<AffectedCrew>[] = [
    { key: "id", header: "Crew", sortValue: (c) => c.crew_id, render: (c) => <div><b className="mono">{c.crew_id}</b><div className="muted">{c.name}</div></div>, searchText: (c) => `${c.crew_id} ${c.name}` },
    { key: "kind", header: "Type", sortValue: (c) => c.kind, render: (c) => (c.kind === "flight_deck" ? "Flight deck" : "Train crew") },
    { key: "start", header: "Duty start", sortValue: (c) => c.duty_start, render: (c) => <span className="mono">{hhmm(c.duty_start)}</span> },
    { key: "end", header: "Projected end", sortValue: (c) => c.projected_duty_end, render: (c) => <span className="mono">{hhmm(c.projected_duty_end)}</span> },
    { key: "limit", header: "Limit", align: "right", sortValue: (c) => c.max_duty, render: (c) => dur(c.max_duty) },
    { key: "margin", header: "Margin", align: "right", sortValue: (c) => c.margin_min, render: (c) => <span className={c.margin_min < 0 ? "worse" : c.margin_min < 60 ? "delay-1" : "better"}>{c.margin_min < 0 ? `-${dur(-c.margin_min)}` : dur(c.margin_min)}</span> },
    { key: "state", header: "Status", sortValue: (c) => (c.violation ? 0 : 1), render: (c) => (c.violation ? <Badge tone="crit">Duty-time violation</Badge> : <Badge tone="warn">At risk</Badge>) },
  ];

  return (
    <>
      <div className="row"><Link to="/disruptions" className="btn ghost sm"><Icon name="chevron" size={14} className="" /> Disruptions</Link></div>
      <PageHead title={dis.title} sub={dis.summary}>
        <SeverityBadge severity={dis.severity} score={dis.severity_score} />
        <Badge tone={statusTone(dis.status)} dot>{STATUS_LABEL[dis.status]}</Badge>
        {pending > 0 && <button className="btn primary" onClick={() => nav(`/recovery/${dis.id}`)}><Icon name="plan" size={15} /> Review {pending} recovery plans</button>}
      </PageHead>
      {plans.error && <ErrorBanner message={`Recovery plans could not be loaded: ${plans.error}`} onRetry={plans.reload} />}

      {dis.revision > 0 && <div className="banner info" role="status"><Icon name="cascade" size={16} /><div>This disruption has been replanned {dis.revision} time(s) because of a later event. See the audit log for the cause of each revision.</div></div>}

      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "overview", label: "Overview" },
        { id: "services", label: "Impacted services", count: r?.services.length },
        { id: "passengers", label: "Passengers", count: r?.bookings.length },
        { id: "crews", label: "Crews", count: r?.crews.length },
        { id: "constraints", label: "Dependencies & bottlenecks" },
      ]} />

      {rep.error && <ErrorBanner message={rep.error} onRetry={rep.reload} />}

      {tab === "overview" && (
        <>
          {r && (
            <div className="kpis">
              <Kpi label="Services affected" value={r.kpis.services_affected} foot={`${r.kpis.flights_affected} flights · ${r.kpis.trains_affected} trains · ${r.kpis.cancelled} cancelled`} tone="warn" />
              <Kpi label="Passengers affected" value={num(r.kpis.pax_affected)} foot={`${r.kpis.bookings_affected} bookings`} tone="warn" />
              <Kpi label="Missed connections" value={num(r.kpis.missed_connections)} foot={`${num(r.kpis.stranded)} stranded by cancellation`} tone={r.kpis.missed_connections + r.kpis.stranded ? "danger" : "ok"} />
              <Kpi label="Crew duty breaches" value={r.kpis.crew_violations} foot={`${r.kpis.crews_at_risk} crews at risk`} tone={r.kpis.crew_violations ? "danger" : "ok"} />
              <Kpi label="Total delay" value={dur(r.kpis.total_delay_minutes)} foot={`${num(r.kpis.pax_delay_minutes)} passenger-minutes`} />
              <Kpi label="Cost exposure" value={usdK(r.kpis.cost_exposure_usd)} foot="Before any recovery action" tone="warn" />
            </div>
          )}
          <div className="grid cols-2">
            <Card title="Detection and classification" sub={`Detected at ${hhmm(dis.created_at)} by the Disruption Detection Agent`}>
              <div className="row" style={{ gap: 16, marginBottom: 12 }}>
                <Gauge value={dis.confidence} label="Classification confidence" />
                <div>
                  <b>{KIND_LABEL[dis.kind]}</b>
                  <div className="text-2">Classification confidence {Math.round(dis.confidence * 100)}%</div>
                  <div className="muted">Window {hhmm(dis.start)} to {hhmm(dis.expected_end)} ({dur(dis.expected_end - dis.start)})</div>
                </div>
              </div>
              <h3 style={{ marginBottom: 6 }}>Evidence</h3>
              <ul className="list">
                {dis.evidence.map((e, i) => (
                  <li key={i}>
                    <Badge tone="info">{e.source.replace("_", " ")}</Badge>
                    <div><div>{e.detail}</div><div className="muted mono">{e.ref}{e.value !== null && e.threshold !== null ? ` · value ${e.value} vs threshold ${e.threshold}` : ""}</div></div>
                  </li>
                ))}
              </ul>
              <p className="help" style={{ marginTop: 8 }}>Feeds are simulated; evidence is generated by the simulation engine, not an external provider.</p>
            </Card>
            <Card title="Scope" sub="Where the disruption lands">
              <dl className="kv">
                <dt>Nodes</dt><dd>{dis.node_ids.join(", ") || "-"}</dd>
                <dt>Assets</dt><dd>{dis.asset_ids.join(", ") || "-"}</dd>
                <dt>Expected end</dt><dd>{hhmm(dis.expected_end)}</dd>
                <dt>Revision</dt><dd>{dis.revision}</dd>
                <dt>Source scenario</dt><dd>{dis.scenario ?? "feed anomaly"}</dd>
                <dt>Work orders</dt><dd>{(dis.work_orders ?? []).map((w) => w.id).join(", ") || "none"} {dis.work_orders?.length ? <Link to="/infrastructure">view</Link> : null}</dd>
              </dl>
              {r?.secondary_notes.map((n, i) => <div key={i} className="banner warn" style={{ marginTop: 10 }}><Icon name="alert" size={15} /><div>{n}</div></div>)}
            </Card>
          </div>
        </>
      )}

      {tab === "services" && (
        <Card flush>{!r ? <div className="card-body"><SkeletonBlock /></div> : <DataTable label="Impacted services" rows={r.services} columns={svcCols} rowKey={(s) => s.service_id} initialSort={{ key: "delay", dir: "desc" }} searchPlaceholder="Search service, route or reason" pageSize={12} />}</Card>
      )}
      {tab === "passengers" && (
        <Card flush>{!r ? <div className="card-body"><SkeletonBlock /></div> : (
          <DataTable label="Impacted passengers" rows={r.bookings} columns={bkCols} rowKey={(b) => b.booking_id} initialSort={{ key: "prio", dir: "desc" }} searchPlaceholder="Search name, PNR or tier" pageSize={12}
            tools={<span className="muted">Priority combines loyalty tier, special assistance, group size, delay and trip status.</span>}
            empty={<Empty icon="users" title="No affected passengers">Everyone in scope is currently on track.</Empty>} />
        )}</Card>
      )}
      {tab === "crews" && (
        <Card flush>{!r ? <div className="card-body"><SkeletonBlock /></div> : (
          <DataTable label="Crew duty status" rows={r.crews} columns={crewCols} rowKey={(c) => c.crew_id} initialSort={{ key: "margin", dir: "asc" }} searchPlaceholder="Search crew" empty={<Empty icon="shield" title="No crew at risk">No crew team is within two hours of its duty limit.</Empty>} />
        )}</Card>
      )}
      {tab === "constraints" && r && (
        <div className="grid cols-2">
          <Card title="Operational bottlenecks">
            {r.bottlenecks.length === 0 ? <Empty icon="shield" title="No bottlenecks identified" /> : (
              <ul className="list">{r.bottlenecks.map((b, i) => (
                <li key={i}><SeverityBadge severity={b.severity} /><div><b>{b.name}</b><div className="text-2">{b.description}</div></div></li>
              ))}</ul>
            )}
          </Card>
          <Card title="Infrastructure dependencies" sub="Assets the affected services rely on">
            {r.dependencies.length === 0 ? <Empty icon="info" title="No asset dependency" /> : (
              <ul className="list">{r.dependencies.map((e) => (
                <li key={e.asset_id}><Badge tone={e.status === "failed" ? "crit" : e.status === "degraded" ? "warn" : "ok"}>{e.status}</Badge>
                  <div><b>{e.asset_name}</b> <span className="muted mono">{e.asset_id}</span><div className="text-2">{e.service_ids.length} affected service(s): {e.service_ids.slice(0, 8).join(", ")}{e.service_ids.length > 8 ? "..." : ""}</div></div></li>
              ))}</ul>
            )}
          </Card>
          <Card title="Alternative capacity by corridor" sub="Passengers needing a seat versus direct seats still free" className="" >
            {r.corridors.length === 0 ? <Empty icon="check" title="No passengers need re-accommodation" /> : (
              <ul className="list">{r.corridors.map((c, i) => (
                <li key={i}><Badge tone={c.seats_available >= c.pax_needing ? "ok" : c.seats_available ? "warn" : "danger"}>{c.seats_available}/{c.pax_needing}</Badge>
                  <div><b>{c.origin_city} → {c.dest_city}</b> <span className="muted">{c.modes.join(", ") || "no direct service"}</span><div className="text-2">{c.note}</div></div></li>
              ))}</ul>
            )}
          </Card>
          <Card title="Cost exposure model">
            <p className="text-2">Exposure of {usd(r.kpis.cost_exposure_usd)} combines vehicle delay cost, passenger compensation and care, and cancellation cost, using fixed demo rates per minute, per passenger and per cancellation. It is a model, not a ledger.</p>
          </Card>
        </div>
      )}
    </>
  );
}
