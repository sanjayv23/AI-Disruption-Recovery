import { useMemo, useState } from "react";
import type { CrowdReading, NetworkData, Node, WeatherCell } from "../api/types";

type View = "national" | "corridor";
const VIEWS: Record<View, { lon: [number, number]; lat: [number, number] }> = {
  national: { lon: [-90.5, -69.5], lat: [32.6, 43.4] },
  corridor: { lon: [-77.9, -70.6], lat: [38.4, 42.7] },
};
const W = 1000, H = 560;

const levelColor = { calm: "#43b98e", busy: "#e3a948", crowded: "#e5645a", critical: "#f0505f" } as const;

export default function NetworkMap({ network, crowd, weather, view, onSelect, selected, height }: {
  network: NetworkData; crowd?: CrowdReading[]; weather?: WeatherCell[]; view: View; onSelect?: (n: Node) => void; selected?: string | null; height?: number;
}) {
  const [tip, setTip] = useState<{ x: number; y: number; node: Node } | null>(null);
  const v = VIEWS[view];
  const pos = useMemo(() => {
    const raw: Record<string, [number, number]> = {};
    network.nodes.forEach((n) => {
      raw[n.id] = [((n.lon - v.lon[0]) / (v.lon[1] - v.lon[0])) * W, ((v.lat[1] - n.lat) / (v.lat[1] - v.lat[0])) * H];
    });
    // push co-located stations away from airports so both stay selectable
    const placed: [number, number][] = [];
    network.nodes.forEach((n) => {
      let [x, y] = raw[n.id];
      for (let i = 0; i < 6; i++) {
        const hit = placed.find(([px, py]) => Math.hypot(px - x, py - y) < 22);
        if (!hit) break;
        y += n.kind === "station" ? 24 : -24;
      }
      raw[n.id] = [x, y];
      placed.push([x, y]);
    });
    return raw;
  }, [network.nodes, v]);

  const crowdBy = useMemo(() => Object.fromEntries((crowd ?? []).map((c) => [c.node_id, c])), [crowd]);
  const wxBy = useMemo(() => Object.fromEntries((weather ?? []).map((c) => [c.node_id, c])), [weather]);
  const affected = new Set(network.affected_nodes);
  const failedAssetNodes = new Set(network.failed_assets.flatMap((a) => [a.node_id, a.span_to]).filter(Boolean) as string[]);

  const curve = (a: [number, number], b: [number, number], mode: string) => {
    const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const len = Math.hypot(dx, dy) || 1;
    const bend = mode === "flight" ? 0.16 : 0.05;
    return `M${a[0]},${a[1]} Q${mx - (dy / len) * len * bend},${my + (dx / len) * len * bend} ${b[0]},${b[1]}`;
  };

  const routeColor = (r: NetworkData["routes"][number]) => (r.cancelled ? "#e5645a" : r.delayed ? "#e3a948" : r.mode === "train" ? "#43b98e" : "#6c9bf0");

  return (
    <div className="map-wrap" style={height ? { maxHeight: height } : undefined}>
      <svg className="map-svg" viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Interactive network map of affected routes and assets">
        <defs>
          <pattern id="grid" width="50" height="50" patternUnits="userSpaceOnUse"><path d="M50 0H0V50" fill="none" stroke="#18222f" strokeWidth="1" /></pattern>
        </defs>
        <rect width={W} height={H} fill="url(#grid)" />
        {network.routes.map((r, i) => {
          const a = pos[r.origin], b = pos[r.dest];
          if (!a || !b) return null;
          const hot = r.cancelled || r.delayed;
          return (
            <path key={i} className="route-line" d={curve(a, b, r.mode)} stroke={routeColor(r)} strokeWidth={hot ? 2.4 : 1.2} strokeOpacity={hot ? 0.95 : 0.4}
              strokeDasharray={r.cancelled ? "6 5" : r.mode === "flight" ? "2 4" : undefined}>
              <title>{`${r.origin} to ${r.dest} (${r.mode}): ${r.services} services, ${r.delayed} delayed, ${r.cancelled} cancelled`}</title>
            </path>
          );
        })}
        {network.nodes.map((n) => {
          const [x, y] = pos[n.id];
          const c = crowdBy[n.id];
          const isAff = affected.has(n.id) || failedAssetNodes.has(n.id);
          const color = isAff ? "#f0505f" : c ? levelColor[c.level] : "#6c9bf0";
          const sel = selected === n.id;
          const weatherBad = wxBy[n.id] && (wxBy[n.id].lightning || wxBy[n.id].visibility_km < 3);
          return (
            <g key={n.id} className="map-node" transform={`translate(${x},${y})`} tabIndex={0} role="button" aria-label={`${n.name}${isAff ? ", affected" : ""}`} style={{ cursor: "pointer" }}
              onClick={() => onSelect?.(n)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect?.(n); } }}
              onMouseEnter={(e) => { const r = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect(); setTip({ x: (x / W) * r.width + 14, y: (y / H) * r.height - 10, node: n }); }}
              onMouseLeave={() => setTip(null)} onFocus={() => setTip(null)}>
              {isAff && <circle className="node-pulse" r="16" fill={color} opacity="0.5" />}
              {weatherBad && <circle r="22" fill="none" stroke="#e3a948" strokeWidth="1.5" strokeDasharray="3 3" />}
              {n.kind === "airport"
                ? <circle r={n.hub ? 8 : 6} fill="#0b1118" stroke={color} strokeWidth={sel ? 4 : 2.5} />
                : <rect x="-6" y="-6" width="12" height="12" rx="2" fill="#0b1118" stroke={color} strokeWidth={sel ? 4 : 2.5} />}
              <text className="node-label" x="11" y="4">{n.id}</text>
            </g>
          );
        })}
      </svg>
      {tip && (
        <div className="map-tip" style={{ left: tip.x, top: tip.y }}>
          <b>{tip.node.name}</b>
          <div className="muted">{tip.node.kind === "airport" ? "Airport" : "Rail station"}{tip.node.hub ? " · hub" : ""}</div>
          {crowdBy[tip.node.id] && <div>Crowd {crowdBy[tip.node.id].density_pct}% ({crowdBy[tip.node.id].level}), {crowdBy[tip.node.id].people} people</div>}
          {wxBy[tip.node.id] && <div>Wind {wxBy[tip.node.id].wind_kts} kt, vis {wxBy[tip.node.id].visibility_km} km{wxBy[tip.node.id].lightning ? ", lightning" : ""}</div>}
          {affected.has(tip.node.id) && <div style={{ color: "#ff9aa4" }}>Under active disruption</div>}
        </div>
      )}
      <div className="map-legend" aria-hidden="true">
        <span><i style={{ background: "#6c9bf0" }} />Flight route</span>
        <span><i style={{ background: "#43b98e" }} />Rail route</span>
        <span><i style={{ background: "#e3a948" }} />Delayed</span>
        <span><i style={{ background: "#e5645a" }} />Cancelled</span>
        <span>○ airport · □ station</span>
      </div>
    </div>
  );
}
