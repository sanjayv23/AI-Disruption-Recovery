import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { Badge, Card, Icon, Modal, PageHead, SkeletonBlock, Spinner, ErrorBanner, useToast } from "../components/ui";
import { KIND_LABEL } from "../format";
import { useResource } from "../hooks/live";

export default function Simulator() {
  const sc = useResource(() => api.scenarios(), []);
  const ov = useResource(() => api.overview(), []);
  const [busy, setBusy] = useState<string | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  const toast = useToast();
  const nav = useNavigate();

  const trigger = async (id: string, name: string) => {
    setBusy(id);
    try {
      const r = await api.trigger(id);
      toast("ok", r.message || `${name} injected. Agents are analysing.`);
      nav(r.disruptions[0] ? `/disruptions/${r.disruptions[0]}` : "/disruptions");
    } catch (e) { toast("error", (e as Error).message); } finally { setBusy(null); }
  };
  const ctl = async (a: Parameters<typeof api.sim>[0], v?: number) => {
    try { await api.sim(a, v); ov.reload(); } catch (e) { toast("error", (e as Error).message); }
  };
  const reset = async () => {
    setBusy("reset");
    try { await api.sim("reset"); toast("ok", "Demo reset to 07:30 with a clean network."); setResetOpen(false); nav("/"); } catch (e) { toast("error", (e as Error).message); } finally { setBusy(null); }
  };
  const o = ov.data;

  return (
    <>
      <PageHead title="Scenario Simulator" sub="Inject deterministic disruptions into the simulated network and control time. All feeds are synthetic; no external systems are contacted." />
      {(sc.error || ov.error) && <ErrorBanner message={(sc.error || ov.error)!} onRetry={() => { sc.reload(); ov.reload(); }} />}
      <Card title="Simulation clock" sub={o ? `Now ${o.clock_label} · ${o.paused ? "paused" : `running at ${o.speed}x`}` : undefined}>
        <div className="row wrap">
          <button className="btn" disabled={!o || !!busy} onClick={() => ctl(o?.paused ? "resume" : "pause")}><Icon name={o?.paused ? "play" : "pause"} size={15} /> {o?.paused ? "Resume" : "Pause"}</button>
          <div className="seg" role="group" aria-label="Speed">{[1, 2, 5, 10].map((s) => <button key={s} disabled={!o || !!busy} aria-pressed={o?.speed === s} onClick={() => ctl("speed", s)}>{s}x</button>)}</div>
          {[15, 30, 60].map((m) => <button key={m} className="btn" disabled={!o || !!busy} onClick={() => ctl("advance", m)}><Icon name="forward" size={15} /> +{m} min</button>)}
          <span className="grow" />
          <button className="btn danger" onClick={() => setResetOpen(true)}><Icon name="reset" size={15} /> Reset demo</button>
        </div>
      </Card>
      <h2 style={{ margin: "8px 0 0" }}>Disruption scenarios</h2>
      {sc.loading ? <SkeletonBlock rows={4} /> : (
        <div className="grid cols-2">
          {sc.data?.map((s) => (
            <Card key={s.id} title={<span className="row"><Icon name={s.icon} size={18} />{s.name}</span>} actions={<>{s.active && <Badge tone="warn" dot>Active</Badge>}{s.triggered_count > 0 && <Badge tone="neutral">Run ×{s.triggered_count}</Badge>}</>}>
              <p className="text-2" style={{ marginTop: 0 }}>{s.description}</p>
              <div className="row"><Badge tone="info">{KIND_LABEL[s.kind]}</Badge><span className="grow" />
                <button className="btn primary" disabled={!!busy} onClick={() => trigger(s.id, s.name)}>{busy === s.id ? <Spinner /> : <Icon name="lightning" size={15} />} Trigger</button></div>
            </Card>
          ))}
        </div>
      )}
      <div className="banner info">Tip: run a first scenario, approve a plan, then trigger <b>Second wave</b> to see dynamic replanning supersede open plans.</div>
      {resetOpen && (
        <Modal title="Reset demo?" onClose={() => setResetOpen(false)} footer={<><button className="btn" onClick={() => setResetOpen(false)}>Cancel</button><button className="btn danger" disabled={busy === "reset"} onClick={reset}>{busy === "reset" && <Spinner />} Reset everything</button></>}>
          This restores the original schedule, bookings and assets and clears disruptions, decisions, notifications and the audit log.
        </Modal>
      )}
    </>
  );
}
