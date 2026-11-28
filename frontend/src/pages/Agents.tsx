import { api } from "../api/client";
import type { AgentRun } from "../api/types";
import { Badge, Card, DataTable, ErrorBanner, PageHead, SkeletonBlock, type Column, type Tone } from "../components/ui";
import { hhmm, wallTime } from "../format";
import { useResource } from "../hooks/live";

const ST: Record<string, Tone> = { idle: "neutral", running: "info", waiting: "warn", succeeded: "ok", failed: "danger" };

export default function Agents() {
  const r = useResource(() => api.agents(), []);
  const cols: Column<AgentRun>[] = [
    { key: "t", header: "Time", sortValue: (x) => x.wall_time, render: (x) => <span className="mono">{wallTime(x.wall_time)}</span> },
    { key: "a", header: "Agent", sortValue: (x) => x.agent, searchText: (x) => `${x.agent} ${x.summary} ${x.trigger}`, render: (x) => <b>{x.agent}</b> },
    { key: "s", header: "Status", sortValue: (x) => x.status, render: (x) => <Badge tone={ST[x.status]} dot>{x.status}</Badge> },
    { key: "sim", header: "Sim time", sortValue: (x) => x.sim_time, render: (x) => <span className="mono">{hhmm(x.sim_time)}</span>, hideSm: true },
    { key: "d", header: "Duration", align: "right", sortValue: (x) => x.duration_ms, render: (x) => `${x.duration_ms} ms`, hideSm: true },
    { key: "trig", header: "Trigger", sortValue: (x) => x.trigger, render: (x) => <span className="text-2">{x.trigger}</span>, hideSm: true },
    { key: "sum", header: "Outcome", sortValue: (x) => x.summary, render: (x) => <span className="text-2">{x.summary}</span> },
  ];
  return (
    <>
      <PageHead title="Agent Monitor" sub="Six specialised agents share one operational state. Each writes to the audit log; only the controller's decision changes live operations." />
      {r.error && <ErrorBanner message={r.error} onRetry={r.reload} />}
      {r.loading ? <SkeletonBlock rows={5} /> : (
        <>
          <div className="grid cols-3">
            {r.data?.agents.map((a) => (
              <Card key={a.name} title={a.name} actions={<Badge tone={ST[a.status] ?? "neutral"} dot pulse={a.status === "running"}>{a.status}</Badge>}>
                <p className="text-2" style={{ marginTop: 0 }}>{a.role}</p>
                <dl className="kv">
                  <dt>Reads</dt><dd>{a.inputs.join(", ")}</dd>
                  <dt>Produces</dt><dd>{a.outputs.join(", ")}</dd>
                  <dt>Boundary</dt><dd>{a.boundary}</dd>
                  <dt>Protocol</dt><dd>{a.protocol}</dd>
                  <dt>Runs</dt><dd>{a.runs} ({a.failed} failed) · avg {a.avg_ms} ms</dd>
                </dl>
                {a.last_summary && <div className="help" style={{ marginTop: 8 }}>Last: {a.last_summary}</div>}
              </Card>
            ))}
          </div>
          <Card title="Run log" sub={r.data?.pipeline_busy ? "Pipeline running…" : "Pipeline idle"} flush>
            <DataTable label="Agent runs" rows={r.data?.runs ?? []} columns={cols} rowKey={(x) => x.id} initialSort={{ key: "t", dir: "desc" }} searchPlaceholder="Search runs" pageSize={10} />
          </Card>
        </>
      )}
    </>
  );
}
