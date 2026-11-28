import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { api } from "../api/client";
import { useLive, useResource } from "../hooks/live";
import { Badge, Icon, Modal, Spinner, useToast } from "./ui";

const NAV: { to: string; label: string; icon: string; section?: string; badge?: "dis" | "plans" }[] = [
  { to: "/", label: "Command Center", icon: "dashboard", section: "Operations" },
  { to: "/disruptions", label: "Disruptions", icon: "alert", badge: "dis" },
  { to: "/recovery", label: "Recovery Plans", icon: "plan", badge: "plans" },
  { to: "/network", label: "Network Map", icon: "map" },
  { to: "/infrastructure", label: "Infrastructure", icon: "wrench" },
  { to: "/communications", label: "Communications", icon: "mail", section: "Passengers" },
  { to: "/passenger", label: "Passenger Portal", icon: "user" },
  { to: "/agents", label: "Agent Monitor", icon: "agents", section: "System" },
  { to: "/audit", label: "Audit Log", icon: "audit" },
  { to: "/simulator", label: "Simulator", icon: "sim" },
];

export default function Layout() {
  const [open, setOpen] = useState(false);
  const { connected } = useLive();
  const loc = useLocation();
  const ov = useResource(() => api.overview(), []);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [mobile, setMobile] = useState(() => window.matchMedia("(max-width: 860px)").matches);
  const menuRef = useRef<HTMLButtonElement>(null);
  const sideRef = useRef<HTMLElement>(null);
  const o = ov.data;

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 860px)");
    const change = () => setMobile(mq.matches);
    mq.addEventListener("change", change);
    return () => mq.removeEventListener("change", change);
  }, []);

  useEffect(() => {
    if (!mobile || !open) return;
    const side = sideRef.current;
    const focusables = () => Array.from(side?.querySelectorAll<HTMLElement>("a, button, input, select, textarea, [tabindex]:not([tabindex='-1'])") ?? []);
    focusables()[0]?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); setOpen(false); menuRef.current?.focus(); }
      if (e.key === "Tab") {
        const f = focusables();
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [mobile, open]);

  const sim = async (action: Parameters<typeof api.sim>[0], value?: number) => {
    setBusy(true);
    try {
      await api.sim(action, value);
      if (action === "reset") toast("info", "Demo reset to the start of the operating day.");
      return true;
    } catch (e) {
      toast("error", (e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="shell">
      <div className={`scrim${open ? " open" : ""}`} onClick={() => setOpen(false)} />
      <aside id="primary-navigation" ref={sideRef} className={`sidebar${open ? " open" : ""}`} aria-label="Primary" inert={mobile && !open}>
        <div className="brand">
          <div className="brand-mark"><Icon name="shield" size={17} className="" /></div>
          <div>
            <div className="brand-name">Meridian Ops</div>
            <div className="brand-sub">Recovery Orchestrator</div>
          </div>
        </div>
        <nav>
          {NAV.map((n) => (
            <div key={n.to}>
              {n.section && <div className="nav-section">{n.section}</div>}
              <NavLink to={n.to} end={n.to === "/"} className={({ isActive }) => `nav-link${isActive ? " active" : ""}`} onClick={() => setOpen(false)}>
                <Icon name={n.icon} size={17} />
                {n.label}
                {n.badge === "dis" && !!o?.active_disruptions && <span className="nav-badge">{o.active_disruptions}</span>}
                {n.badge === "plans" && !!o?.pending_plans && <span className="nav-badge">{o.pending_plans}</span>}
              </NavLink>
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="row"><Badge tone="warn">Simulation</Badge></div>
          <p style={{ marginTop: 6 }}>All feeds, bookings and notifications are simulated. No external systems are connected.</p>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button ref={menuRef} className="btn icon menu-btn" onClick={() => setOpen(true)} aria-label="Open navigation"
            aria-expanded={open} aria-controls="primary-navigation"><Icon name="menu" /></button>
          <div>
            <div className="clock" aria-label="Simulated time">{o?.clock_label ?? "--:--"}</div>
            <div className="clock-sub">Sim time · day 1</div>
          </div>
          <div className="row hide-sm" role="group" aria-label="Simulation controls" style={{ marginLeft: 8 }}>
            <button className="btn sm icon" onClick={() => sim(o?.paused ? "resume" : "pause")} disabled={busy} aria-label={o?.paused ? "Resume clock" : "Pause clock"} title={o?.paused ? "Resume" : "Pause"}>
              <Icon name={o?.paused ? "play" : "pause"} size={14} />
            </button>
            <select className="select" style={{ width: 118, height: 28, fontSize: 12.5 }} aria-label="Clock speed" value={o?.speed ?? 1} onChange={(e) => sim("speed", Number(e.target.value))}>
              {[1, 2, 5, 10, 15, 30].map((s) => <option key={s} value={s}>{s} min/sec</option>)}
            </select>
            <button className="btn sm" onClick={() => sim("advance", 30)} disabled={busy} title="Advance the clock 30 minutes"><Icon name="forward" size={14} /> +30 min</button>
          </div>
          <div className="right row">
            {o?.pipeline_busy && <Badge tone="info" pulse dot>Agents working</Badge>}
            <span className="row hide-sm muted" title={connected ? "Live event stream connected" : "Reconnecting; polling"}>
              <span className={`live-dot${connected ? " on" : ""}`} />{connected ? "Live" : "Polling"}
            </span>
            <button className="btn sm" onClick={() => setResetOpen(true)} disabled={busy || o?.pipeline_busy} title="Reset the demo to its initial state">
              {busy ? <Spinner /> : <Icon name="reset" size={14} />}<span className="hide-sm">Reset demo</span>
            </button>
          </div>
        </header>
        <main className="page" key={loc.pathname.split("/")[1]} id="main">
          <Outlet />
        </main>
      </div>
      {resetOpen && (
        <Modal title="Reset the entire demo?" onClose={() => setResetOpen(false)} dismissible={!busy} footer={<>
          <button className="btn" disabled={busy} onClick={() => setResetOpen(false)}>Cancel</button>
          <button className="btn danger" disabled={busy} onClick={async () => { if (await sim("reset")) setResetOpen(false); }}>
            {busy && <Spinner />} Reset disruptions and history
          </button>
        </>}>
          This permanently clears the current disruptions, decisions, notifications, work progress and audit history, then restores the initial simulated day.
        </Modal>
      )}
    </div>
  );
}
