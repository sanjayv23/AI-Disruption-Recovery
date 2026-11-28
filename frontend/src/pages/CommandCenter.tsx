import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import NetworkMap from "../components/NetworkMap";
import { Badge, Card, Empty, ErrorBanner, Icon, Kpi, PageHead, SeverityBadge, SkeletonBlock, Skeleton, useToast } from "../components/ui";
import { KIND_LABEL, STATUS_LABEL, hhmm, num, usdK } from "../format";
import { useResource } from "../hooks/live";

export default function CommandCenter() {
  const nav = useNavigate();
  const toast = useToast();
  const ov = useResource(() => api.overview(), []);
  const dis = useResource(() => api.disruptions(), []);
  const net = useResource(() => api.network(), []);
  const crowd = useResource(() => api.crowd(), []);
  const wx = useResource(() => api.weather(), []);
  const feed = useResource(() => api.statusFeed(), []);
  const scn = useResource(() => api.scenarios(), []);
  const [view, setView] = useState<"national" | "corridor">("national");
  const [triggering, setTriggering] = useState<string | null>(null);
  const o = ov.data;

  const trigger = async (id: string) => {
    setTriggering(id);
    try {
      const r = await api.trigger(id);
      toast("info", r.message);
    } catch (e) { toast("error", (e as Error).message); } finally { setTriggering(null); }
  };

  const open = (dis.data ?? []).filter((d) => d.status !== "resolved");
  const topCrowd = [...(crowd.data ?? [])].sort((a, b) => b.density_pct - a.density_pct).slice(0, 7);

  return (
    <>
      <PageHead title="Command Center" sub="Live operational picture across the simulated multimodal network.">
        <Link className="btn primary" to="/simulator"><Icon name="lightning" size={15} /> Trigger a disruption</Link>
      </PageHead>

      {ov.error && <ErrorBanner message={ov.error} onRetry={ov.reload} />}
      {(wx.error || scn.error) && <ErrorBanner message={(wx.error || scn.error)!} onRetry={() => { wx.reload(); scn.reload(); }} />}

      <div className="kpis" aria-label="Key performance indicators">
        {!o ? Array.from({ length: 6 }).map((_, i) => <div className="kpi" key={i}><Skeleton h={12} w="60%" /><Skeleton h={28} w="40%" /></div>) : (
          <>
            <Kpi label="On-time performance" value={`${o.otp_pct}%`} tone={o.otp_pct >= 90 ? "ok" : o.otp_pct >= 75 ? "warn" : "danger"} foot={`${o.services_delayed} delayed · ${o.services_cancelled} cancelled of ${o.services_total}`} />
            <Kpi label="Active disruptions" value={o.active_disruptions} tone={o.active_disruptions ? "danger" : "ok"} foot={o.active_disruptions ? `${o.severity.critical} critical · ${o.severity.high} high · ${o.severity.moderate} moderate` : "Network operating normally"} />
            <Kpi label="Passengers affected" value={num(o.pax_affected_open)} tone={o.pax_affected_open ? "warn" : undefined} foot="Across open disruptions" />
            <Kpi label="Cost exposure" value={usdK(o.cost_exposure_open_usd)} tone={o.cost_exposure_open_usd ? "warn" : undefined} foot={`Committed spend ${usdK(o.spend_usd)}`} />
            <Kpi label="Without itinerary" value={num(o.pax_without_itinerary)} tone={o.pax_without_itinerary ? "danger" : "ok"} foot="Stranded or missed connection" />
            <Kpi label="Decisions pending" value={o.pending_plans} tone={o.pending_plans ? "accent" : undefined} foot={`${o.crew_violations} crew duty violations · ${o.decisions} decisions made`} />
          </>
        )}
      </div>

      <div className="grid main-side">
        <div className="col" style={{ gap: 16 }}>
          <Card title="Network map" sub="Affected routes and assets" actions={
            <div className="seg" role="group" aria-label="Map view">
              <button aria-pressed={view === "national"} onClick={() => setView("national")}>National</button>
              <button aria-pressed={view === "corridor"} onClick={() => setView("corridor")}>Northeast corridor</button>
            </div>}>
            {net.error ? <ErrorBanner message={net.error} onRetry={net.reload} /> : net.data ? <NetworkMap network={net.data} crowd={crowd.data} weather={wx.data} view={view} onSelect={(n) => nav(`/network?node=${n.id}`)} /> : <Skeleton h={320} />}
          </Card>

          <Card title="Active disruptions" sub="Highest severity first" actions={<Link to="/disruptions" className="btn sm">All disruptions</Link>}>
            {dis.error ? <ErrorBanner message={dis.error} onRetry={dis.reload} /> : dis.loading ? <SkeletonBlock /> : open.length === 0 ? (
              <Empty icon="shield" title="No active disruptions">
                Operations are normal. Use a scenario to demonstrate detection, impact analysis and recovery planning.
                <span className="row wrap" style={{ justifyContent: "center", marginTop: 10 }}>
                  {(scn.data ?? []).filter((s) => s.id !== "cascade_second").map((s) => (
                    <button key={s.id} className="btn sm" disabled={triggering !== null} onClick={() => trigger(s.id)}>{triggering === s.id ? "Starting..." : s.name}</button>
                  ))}
                </span>
              </Empty>
            ) : (
              <div className="col" style={{ gap: 10 }}>
                {[...open].sort((a, b) => b.severity_score - a.severity_score).map((d) => (
                  <Link key={d.id} to={`/disruptions/${d.id}`} className={`card dis-card sev-${d.severity}`}>
                    <div className="row wrap">
                      <SeverityBadge severity={d.severity} score={d.severity_score} />
                      <Badge tone={d.status === "awaiting_decision" ? "warn" : d.status === "mitigating" ? "info" : "neutral"} dot>{STATUS_LABEL[d.status]}</Badge>
                      <span className="muted mono">{d.id}</span>
                      {d.revision > 0 && <Badge tone="info">Replanned r{d.revision}</Badge>}
                      <span className="right muted">{KIND_LABEL[d.kind]}</span>
                    </div>
                    <div><b>{d.title}</b><div className="text-2">{d.summary}</div></div>
                    {d.kpis && (
                      <div className="dis-stats">
                        <div><b>{d.kpis.services_affected}</b><span>services</span></div>
                        <div><b>{num(d.kpis.pax_affected)}</b><span>passengers</span></div>
                        <div><b>{d.kpis.missed_connections}</b><span>missed conn.</span></div>
                        <div><b>{d.kpis.crew_violations}</b><span>crew breaches</span></div>
                        <div><b>{usdK(d.kpis.cost_exposure_usd)}</b><span>exposure</span></div>
                        {!!d.pending_plans && <div><b style={{ color: "var(--accent)" }}>{d.pending_plans}</b><span>plans to review</span></div>}
                      </div>
                    )}
                  </Link>
                ))}
              </div>
            )}
          </Card>
        </div>

        <div className="col" style={{ gap: 16 }}>
          <Card title="Live event timeline" sub="Status, detection and recovery events">
            {feed.error ? <ErrorBanner message={feed.error} onRetry={feed.reload} /> : feed.loading ? <SkeletonBlock rows={5} /> : (feed.data ?? []).length === 0 ? (
              <Empty icon="info" title="No events yet">Events appear as services depart, arrive or are disrupted. Advance the clock or trigger a scenario.</Empty>
            ) : (
              <ul className="timeline scroll-y" style={{ maxHeight: 360 }} aria-label="Event timeline">
                {feed.data!.map((e) => (
                  <li key={e.seq} className={`k-${e.kind}`}><time>{hhmm(e.time)}</time>{e.text}</li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="Crowd density" sub="Simulated terminal occupancy (bonus capability)">
            {crowd.error ? <ErrorBanner message={crowd.error} onRetry={crowd.reload} /> : crowd.loading ? <SkeletonBlock rows={4} /> : (
              <div role="list">
                {topCrowd.map((c) => (
                  <div className="crowd-bar" role="listitem" key={c.node_id} title={`${c.people} people, ${c.stranded_pax} waiting for rebooking`}>
                    <span>{net.data?.nodes.find((n) => n.id === c.node_id)?.name.split(" ").slice(0, 2).join(" ") ?? c.node_id}</span>
                    <div className="meter" style={{ height: 8 }} role="meter" aria-valuenow={c.density_pct} aria-valuemin={0} aria-valuemax={150} aria-label={`${c.node_id} crowd density`}>
                      <span style={{ width: `${Math.min(100, c.density_pct)}%`, background: c.level === "calm" ? "var(--ok)" : c.level === "busy" ? "var(--warn)" : "var(--danger)" }} />
                    </div>
                    <span className="row" style={{ justifyContent: "flex-end", gap: 4 }}>{c.density_pct}%</span>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title="Resources on hand">
            {o ? (
              <dl className="kv">
                <dt>Standby crews free</dt><dd>{o.standby_crews_free}</dd>
                <dt>Spare vehicles free</dt><dd>{o.spare_vehicles_free}</dd>
                <dt>Charter coaches</dt><dd>{o.coaches_available} of {o.coaches_total}</dd>
                <dt>Open work orders</dt><dd><Link to="/infrastructure">{o.work_orders_open}</Link></dd>
                <dt>Notifications sent</dt><dd><Link to="/communications">{num(o.notifications_sent)}</Link></dd>
              </dl>
            ) : <SkeletonBlock rows={4} />}
          </Card>
        </div>
      </div>
    </>
  );
}

