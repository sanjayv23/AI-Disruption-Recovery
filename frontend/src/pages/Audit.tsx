import { useState } from "react";
import { api } from "../api/client";
import type { AuditEntry } from "../api/types";
import { Badge, Card, DataTable, Empty, ErrorBanner, Modal, PageHead, SkeletonBlock, type Column } from "../components/ui";
import { hhmm, wallTime } from "../format";
import { useResource } from "../hooks/live";

export default function Audit() {
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("");
  const r = useResource(() => api.audit({ actor: actor || undefined, action: action || undefined }), [actor, action]);
  const all = useResource(() => api.audit({}), []);
  const [open, setOpen] = useState<AuditEntry | null>(null);
  const actors = Array.from(new Set((all.data ?? []).map((a) => a.actor))).sort();
  const actions = Array.from(new Set((all.data ?? []).map((a) => a.action))).sort();

  const cols: Column<AuditEntry>[] = [
    { key: "seq", header: "#", align: "right", sortValue: (x) => x.seq, render: (x) => <span className="mono">{x.seq}</span> },
    { key: "t", header: "Time", sortValue: (x) => x.wall_time, render: (x) => <div><span className="mono">{wallTime(x.wall_time)}</span><div className="muted mono">sim {hhmm(x.sim_time)}</div></div> },
    { key: "actor", header: "Actor", sortValue: (x) => x.actor, render: (x) => <Badge tone={x.actor.startsWith("controller") || x.actor.startsWith("ops") ? "info" : x.actor === "traveler" ? "ok" : "neutral"}>{x.actor}</Badge> },
    { key: "action", header: "Action", sortValue: (x) => x.action, render: (x) => <span className="mono">{x.action}</span> },
    { key: "subj", header: "Subject", sortValue: (x) => x.subject, render: (x) => <span className="mono">{x.subject}</span>, hideSm: true },
    { key: "sum", header: "Summary", sortValue: (x) => x.summary, searchText: (x) => `${x.summary} ${x.rationale} ${x.subject} ${x.actor}`, render: (x) => x.summary },
  ];

  return (
    <>
      <PageHead title="Audit Trail" sub="Every agent output, controller decision, notification and state change, in order. Entries are append-only." />
      {(r.error || all.error) && <ErrorBanner message={(r.error || all.error)!} onRetry={() => { r.reload(); all.reload(); }} />}
      <Card flush>
        {r.loading ? <div className="card-body"><SkeletonBlock rows={8} /></div> : (
          <DataTable label="Audit log" rows={r.data ?? []} columns={cols} rowKey={(x) => String(x.seq)} initialSort={{ key: "seq", dir: "desc" }} onRowClick={setOpen} searchPlaceholder="Search the audit log" pageSize={15}
            tools={<>
              <select className="select" style={{ width: 150 }} aria-label="Filter by actor" value={actor} onChange={(e) => setActor(e.target.value)}><option value="">All actors</option>{actors.map((a) => <option key={a}>{a}</option>)}</select>
              <select className="select" style={{ width: 170 }} aria-label="Filter by action" value={action} onChange={(e) => setAction(e.target.value)}><option value="">All actions</option>{actions.map((a) => <option key={a}>{a}</option>)}</select>
            </>}
            empty={<Empty icon="audit" title="No entries match">Adjust the filters or trigger a scenario.</Empty>} />
        )}
      </Card>
      {open && (
        <Modal title={`Audit entry #${open.seq}`} onClose={() => setOpen(null)} footer={<button className="btn" onClick={() => setOpen(null)}>Close</button>}>
          <dl className="kv">
            <dt>Actor</dt><dd>{open.actor}</dd><dt>Action</dt><dd className="mono">{open.action}</dd><dt>Subject</dt><dd className="mono">{open.subject}</dd>
            <dt>When</dt><dd>{wallTime(open.wall_time)} (sim {hhmm(open.sim_time)})</dd>
            {open.disruption_id && <><dt>Disruption</dt><dd className="mono">{open.disruption_id}</dd></>}
          </dl>
          <div><div className="label">Summary</div>{open.summary}</div>
          {open.rationale && <div><div className="label">Rationale</div>{open.rationale}</div>}
          {(open.before || open.after) && <div className="grid cols-2"><div><div className="label">Before</div><div className="msg-body">{open.before || "-"}</div></div><div><div className="label">After</div><div className="msg-body">{open.after || "-"}</div></div></div>}
        </Modal>
      )}
    </>
  );
}
