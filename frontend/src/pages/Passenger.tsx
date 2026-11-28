import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { BookingRow, RebookOption } from "../api/types";
import { Badge, Card, Empty, Icon, ErrorBanner, Modal, ModeIcon, PageHead, SkeletonBlock, Spinner, useToast, type Tone } from "../components/ui";
import { LANG_LABEL, OUTCOME_LABEL, dur, hhmm, usd, wallTime } from "../format";
import { useResource } from "../hooks/live";

const OUT_TONE: Record<string, Tone> = { ok: "ok", delayed: "warn", missed_connection: "danger", stranded: "crit" };

export default function Passenger() {
  const [params, setParams] = useSearchParams();
  const sel = params.get("booking");
  const [q, setQ] = useState("");
  const [dq, setDq] = useState("");
  const [outcome, setOutcome] = useState("");
  useEffect(() => { const t = setTimeout(() => setDq(q), 250); return () => clearTimeout(t); }, [q]);
  const list = useResource(() => api.bookings({ q: dq, outcome: outcome || undefined, limit: 30 }), [dq, outcome]);
  const detail = useResource(() => (sel ? api.booking(sel) : Promise.resolve(null)), [sel]);
  const opts = useResource(() => (sel ? api.options(sel) : Promise.resolve(null)), [sel]);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const b = detail.data;
  const confirm: RebookOption | null = opts.data?.options.find((o) => o.option_id === confirmId) ?? null;

  const pick = (r: BookingRow) => setParams({ booking: r.id });

  const doRebook = async () => {
    if (!confirm || !sel) return;
    setBusy(true);
    try {
      const r = await api.rebook(sel, confirm.option_id);
      toast("ok", `Rebooked: ${r.legs.join(" + ")}${r.fee_usd ? `. Fee ${usd(r.fee_usd)}.` : ". No fee."} Confirmation sent.`);
      setConfirmId(null);
      detail.reload(); opts.reload(); list.reload();
    } catch (e) {
      toast("error", (e as Error).message);
      setConfirmId(null);
      opts.reload();
    } finally { setBusy(false); }
  };

  return (
    <>
      <PageHead title="Passenger Portal" sub="Traveler self-service. Find a booking by PNR or surname, review the changed itinerary and rebook within the airline's rules. Payment and delivery are simulated." />
      <div className="grid main-side">
        <Card title="Find a booking" flush>
          <div className="card-body">
            <div className="row wrap" style={{ marginBottom: 10 }}>
              <input className="input grow" style={{ minWidth: 180 }} aria-label="Search by PNR or name" placeholder="PNR or passenger name, e.g. Garcia" value={q} onChange={(e) => setQ(e.target.value)} />
              <select className="select" style={{ width: 170 }} aria-label="Filter by status" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
                <option value="">All passengers</option><option value="stranded">Stranded</option><option value="missed_connection">Missed connection</option><option value="delayed">Delayed</option>
              </select>
            </div>
            {list.error && <ErrorBanner message={list.error} onRetry={list.reload} />}
            {list.loading ? <SkeletonBlock rows={6} /> : !list.data?.items.length ? <Empty icon="user" title="No bookings found">Try a different PNR, name or status. Disrupted passengers appear after a scenario is triggered.</Empty> : (
              <ul className="list" aria-label="Bookings">
                {list.data.items.map((r) => (
                  <li key={r.id}>
                    <button className="btn ghost" style={{ width: "100%", height: "auto", justifyContent: "flex-start", textAlign: "left", padding: "6px 8px" }} aria-current={sel === r.id} onClick={() => pick(r)}>
                      <div className="grow">
                        <div className="row wrap"><b>{r.name}</b><span className="muted mono">{r.pnr}</span>{r.pax_count > 1 && <span className="muted">×{r.pax_count}</span>}</div>
                        <div className="text-2">{r.route} · {r.legs.join(" + ")}</div>
                      </div>
                      <Badge tone={OUT_TONE[r.outcome]}>{OUTCOME_LABEL[r.outcome]}</Badge>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <div className="help" style={{ marginTop: 8 }}>{list.data ? `Showing ${list.data.items.length} of ${list.data.total}` : ""}</div>
          </div>
        </Card>

        <Card title={b ? `${b.name} · ${b.pnr}` : "Your trip"} sub={b ? `${b.tier} · ${b.fare} fare · ${LANG_LABEL[b.language]}` : undefined}>
          {!sel ? <Empty icon="user" title="Select a booking">Pick a passenger on the left to see their itinerary and options.</Empty> : detail.loading && !b ? <SkeletonBlock rows={6} /> : detail.error ? <ErrorBanner message={detail.error} onRetry={detail.reload} /> : b && (
            <div className="col" style={{ gap: 14 }}>
              <div className="row wrap"><Badge tone={OUT_TONE[b.outcome]} dot>{OUTCOME_LABEL[b.outcome]}</Badge>{b.delay_min > 0 && <Badge tone="warn">+{dur(b.delay_min)} vs plan</Badge>}{b.needs.map((n) => <Badge key={n} tone="info">{n}</Badge>)}</div>
              <div>
                <h3>Current itinerary</h3>
                <ul className="list">
                  {b.legs_detail.length === 0 && <li className="muted">No active itinerary. Choose an option below.</li>}
                  {b.legs_detail.map((s) => (
                    <li key={s.id}><ModeIcon mode={s.mode} /><div className="grow"><b>{s.number}</b> {s.origin} → {s.dest}<div className="text-2">{hhmm(s.est_dep)} to {hhmm(s.est_arr)}{s.cancelled ? "" : s.delay_min + s.arr_extra > 0 ? ` · delayed ${s.delay_min + s.arr_extra} min` : ""}</div></div>{s.cancelled && <Badge tone="danger">Cancelled</Badge>}</li>
                  ))}
                </ul>
                {b.original_legs.join() !== b.legs.join() && <div className="help">Originally booked: {b.original_legs.join(" + ")}</div>}
              </div>

              <div>
                <h3>Alternatives you can choose</h3>
                {opts.error ? <ErrorBanner message={opts.error} onRetry={opts.reload} /> : opts.loading && !opts.data ? <SkeletonBlock rows={3} /> : !opts.data || opts.data.options.length === 0 ? (
                  <Empty icon="info" title="No alternatives needed or available">{b.outcome === "ok" ? "Your trip is on track." : "No seats are currently available. You will be contacted as soon as capacity is found."}</Empty>
                ) : (
                  <ul className="list" aria-label="Rebooking options">
                    {opts.data.options.map((o) => (
                      <li key={o.option_id}>
                        <div className="grow">
                          <div className="row wrap"><b>{hhmm(o.depart)} → {hhmm(o.arrive)}</b><span className="muted">{dur(o.duration_min)} · {o.transfers === 0 ? "direct" : `${o.transfers} change`}</span>{o.recommended && <Badge tone="ok">Recommended</Badge>}</div>
                          <div className="text-2 row wrap">{o.legs_detail.map((l) => <span key={l.id} className="row" style={{ gap: 4 }}><ModeIcon mode={l.mode} />{l.number} {l.origin}→{l.dest}</span>)}</div>
                          <div className="help">{o.eligibility_note} · {o.seats_left} seats left</div>
                        </div>
                        <div className="col" style={{ alignItems: "flex-end", gap: 4 }}>
                          <Badge tone={o.eligibility === "free_change" ? "ok" : o.eligibility === "fee_applies" ? "warn" : "neutral"}>{o.eligibility === "free_change" ? "Free change" : o.eligibility === "fee_applies" ? `Fee ${usd(o.fee_usd)}` : "Not eligible"}</Badge>
                          <button className="btn sm primary" disabled={o.eligibility === "ineligible"} onClick={() => setConfirmId(o.option_id)}>Select</button>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {b.history.length > 0 && <div><h3>Itinerary history</h3><ul className="timeline" style={{ marginTop: 6 }}>{b.history.map((h, i) => <li key={i}>{h}</li>)}</ul></div>}
              {b.notifications.length > 0 && <div><h3>Messages received</h3><ul className="list">{b.notifications.map((n) => <li key={n.id}><Icon name="mail" size={14} /><div className="grow"><b>{n.subject}</b><div className="help">{wallTime(n.wall_time)} · {n.channel} · {LANG_LABEL[n.language]} · simulated</div></div></li>)}</ul></div>}
            </div>
          )}
        </Card>
      </div>

      {confirm && (
        <Modal title="Confirm new itinerary" dismissible={!busy} onClose={() => !busy && setConfirmId(null)} footer={<>
          <button className="btn" onClick={() => setConfirmId(null)} disabled={busy}>Cancel</button>
          <button className="btn primary" onClick={doRebook} disabled={busy}>{busy && <Spinner />} {confirm.fee_usd ? `Pay ${usd(confirm.fee_usd)} (simulated) and confirm` : "Confirm free change"}</button></>}>
          <p style={{ margin: 0 }}>Departs <b>{hhmm(confirm.depart)}</b>, arrives <b>{hhmm(confirm.arrive)}</b> ({dur(confirm.duration_min)}).</p>
          <ul className="text-2">{confirm.legs_detail.map((l) => <li key={l.id}>{l.number} {l.origin} → {l.dest}, {hhmm(l.dep)} to {hhmm(l.arr)}</li>)}</ul>
          <div className="banner info">{confirm.eligibility_note}. A confirmation will be sent in your language. No real payment is taken.</div>
        </Modal>
      )}
    </>
  );
}



