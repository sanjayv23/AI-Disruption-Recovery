import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { ServiceRow } from "../api/types";
import NetworkMap from "../components/NetworkMap";
import { Badge, Card, DataTable, Empty, ErrorBanner, Meter, ModeIcon, PageHead, Skeleton, SkeletonBlock, Sparkline, delayClass, type Column } from "../components/ui";
import { MODE_LABEL, hhmm } from "../format";
import { useResource } from "../hooks/live";

export default function NetworkPage() {
  const [params, setParams] = useSearchParams();
  const net = useResource(() => api.network(), []);
  const crowd = useResource(() => api.crowd(), []);
  const wx = useResource(() => api.weather(), []);
  const svc = useResource(() => api.services(), []);
  const [view, setView] = useState<"national" | "corridor">("national");
  const [mode, setMode] = useState("all");
  const [state, setState] = useState("all");
  const sel = params.get("node");
  const node = net.data?.nodes.find((n) => n.id === sel);
  const validSel = node?.id ?? null;
  const c = crowd.data?.find((x) => x.node_id === sel);
  const w = wx.data?.find((x) => x.node_id === sel);

  const rows = (svc.data ?? []).filter((s) => (mode === "all" || s.mode === mode)
    && (state === "all" || (state === "delayed" && !s.cancelled && s.delay_min + s.arr_extra >= 15) || (state === "cancelled" && s.cancelled) || (state === "ontime" && !s.cancelled && s.delay_min + s.arr_extra < 15))
    && (!validSel || s.origin === validSel || s.dest === validSel));

  const cols: Column<ServiceRow>[] = [
    { key: "num", header: "Service", sortValue: (s) => s.number, searchText: (s) => `${s.number} ${s.origin_name} ${s.dest_name} ${s.vehicle_id}`, render: (s) => <span className="row"><ModeIcon mode={s.mode} /><b>{s.number}</b></span> },
    { key: "route", header: "Route", sortValue: (s) => `${s.origin}${s.dest}`, render: (s) => <span>{s.origin} → {s.dest}</span> },
    { key: "veh", header: "Vehicle", sortValue: (s) => s.vehicle_id, render: (s) => <span className="mono">{s.vehicle_id}</span>, hideSm: true },
    { key: "dep", header: "Sched.", sortValue: (s) => s.sched_dep, render: (s) => <span className="mono">{hhmm(s.sched_dep)}</span> },
    { key: "est", header: "Estimated", sortValue: (s) => s.est_dep, render: (s) => <span className="mono">{hhmm(s.est_dep)}</span> },
    { key: "delay", header: "Delay", align: "right", sortValue: (s) => (s.cancelled ? 9999 : s.delay_min + s.arr_extra), render: (s) => s.cancelled ? <Badge tone="danger">Cancelled</Badge> : <span className={`pill-delay ${delayClass(s.delay_min + s.arr_extra)}`}>{s.delay_min + s.arr_extra ? `+${s.delay_min + s.arr_extra} min` : "on time"}</span> },
    { key: "phase", header: "Phase", sortValue: (s) => s.phase, render: (s) => <Badge tone={s.phase === "en_route" ? "info" : s.phase === "arrived" ? "ok" : "neutral"}>{s.phase.replace("_", " ")}</Badge>, hideSm: true },
    { key: "load", header: "Load", align: "right", sortValue: (s) => s.load_pct, render: (s) => <span title={`${s.booked}/${s.capacity}`}>{s.load_pct}%</span>, hideSm: true },
  ];

  return (
    <>
      <PageHead title="Network Map" sub="Routes, terminals and infrastructure assets. Select a terminal for weather, crowd and departures." />
      {(net.error || svc.error || crowd.error || wx.error) && <ErrorBanner message={(net.error || svc.error || crowd.error || wx.error)!} onRetry={() => { net.reload(); svc.reload(); crowd.reload(); wx.reload(); }} />}
      <div className="grid main-side">
        <Card title="Interactive map" actions={
          <div className="seg" role="group" aria-label="Map view">
            <button aria-pressed={view === "national"} onClick={() => setView("national")}>National</button>
            <button aria-pressed={view === "corridor"} onClick={() => setView("corridor")}>Northeast corridor</button>
          </div>}>
          {net.data ? <NetworkMap network={net.data} crowd={crowd.data} weather={wx.data} view={view} selected={validSel} onSelect={(n) => setParams({ node: n.id })} /> : <Skeleton h={340} />}
          {net.data && net.data.failed_assets.length > 0 && (
            <div className="banner danger" style={{ marginTop: 12 }} role="status"><div><b>Failed assets:</b> {net.data.failed_assets.map((a) => `${a.name} (${a.id})`).join("; ")}</div></div>
          )}
        </Card>
        <Card title={node ? node.name : "Terminal details"} sub={node ? `${node.kind === "airport" ? "Airport" : "Rail station"}${node.hub ? " · hub" : ""} · capacity ${node.terminal_capacity.toLocaleString()}` : undefined}
          actions={sel ? <button className="btn sm" onClick={() => setParams({})}>Clear</button> : undefined}>
          {!node ? <Empty icon="map" title={sel ? "Unknown terminal" : "Select a terminal"}>{sel ? `“${sel}” is not a network terminal. Clear the filter or select one on the map.` : "Click an airport or station on the map to inspect it."}</Empty> : (
            <div className="col" style={{ gap: 14 }}>
              {w && (
                <div>
                  <h3>Weather feed (simulated)</h3>
                  <dl className="kv" style={{ marginTop: 6 }}>
                    <dt>Wind</dt><dd>{w.wind_kts} kt, gusts {w.gust_kts} kt</dd>
                    <dt>Visibility</dt><dd>{w.visibility_km} km</dd>
                    <dt>Ceiling</dt><dd>{w.ceiling_ft.toLocaleString()} ft</dd>
                    <dt>Conditions</dt><dd>{w.precip === "none" ? "Clear" : w.precip} {w.lightning && <Badge tone="danger">Lightning</Badge>}</dd>
                  </dl>
                </div>
              )}
              {c && (
                <div>
                  <h3>Crowd density</h3>
                  <div className="row" style={{ marginTop: 6 }}><div className="grow"><Meter value={Math.min(100, c.density_pct)} tone={c.level === "calm" ? "ok" : c.level === "busy" ? "warn" : "danger"} label="Crowd density" /></div><b>{c.density_pct}%</b><Badge tone={c.level === "calm" ? "ok" : c.level === "busy" ? "warn" : "danger"}>{c.level}</Badge></div>
                  <div className="row muted" style={{ marginTop: 6 }}><Sparkline data={c.history} /> <span>{c.people.toLocaleString()} people · {c.stranded_pax} awaiting rebooking · {c.trend}</span></div>
                </div>
              )}
            </div>
          )}
        </Card>
      </div>
      <Card title={node ? `Services at ${node.id}` : "All services"} flush>
        {svc.loading ? <div className="card-body"><SkeletonBlock rows={6} /></div> : (
          <DataTable label="Services" rows={rows} columns={cols} rowKey={(s) => s.id} initialSort={{ key: "dep", dir: "asc" }} searchPlaceholder="Search number, city or vehicle" pageSize={12}
            tools={<>
              <select className="select" style={{ width: 130 }} aria-label="Filter by mode" value={mode} onChange={(e) => setMode(e.target.value)}><option value="all">All modes</option>{Object.entries(MODE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              <select className="select" style={{ width: 140 }} aria-label="Filter by state" value={state} onChange={(e) => setState(e.target.value)}><option value="all">All states</option><option value="ontime">On time</option><option value="delayed">Delayed</option><option value="cancelled">Cancelled</option></select>
            </>} />
        )}
      </Card>
    </>
  );
}
