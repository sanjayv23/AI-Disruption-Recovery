"""FastAPI application: REST API + server-sent events for the command-center UI."""
from __future__ import annotations

import asyncio
import json
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .agents import comms, controller, recovery
from .agents.controller import AGENT_REGISTRY, DecisionError
from .bootstrap import bootstrap
from .engine import break_context, crew_duties, eval_booking, hhmm, priority
from .models import (
    DecisionRequest, PreviewRequest, RebookRequest, SimControl, WorkOrderUpdate,
)
from .simulation import feeds, scenarios
from .state import OpsState

state = OpsState()
bootstrap(state, reset=False)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    async def ticker() -> None:
        while True:
            await asyncio.sleep(1.0)
            await asyncio.to_thread(controller.tick_if_runnable, state)

    task = asyncio.create_task(ticker())
    yield
    task.cancel()


app = FastAPI(title="Disruption Recovery & Asset Response Orchestrator", version="1.0.0", lifespan=lifespan,
              description="Multi-agent operations API. All data and feeds are simulated; no external integrations are used.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(DecisionError)
async def decision_error_handler(_req: Request, exc: DecisionError):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=exc.status, content={"detail": exc.message})


def _d(did: str):
    d = state.disruptions.get(did)
    if not d:
        raise HTTPException(404, f"Unknown disruption {did}")
    return d


# ---------------------------------------------------------------- overview
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "simulated": True, "services": len(state.services), "bookings": len(state.bookings)}


@app.get("/api/overview")
def overview() -> dict[str, Any]:
    with state.lock:
        live = [s for s in state.services.values() if s.phase != "cancelled"]
        late = [s for s in live if s.delay_min + s.arr_extra >= 15]
        otp = round(100 * (1 - len(late) / max(1, len(live))))
        open_d = [d for d in state.disruptions.values() if d.status != "resolved"]
        pax_open = exposure = 0
        for d in open_d:
            r = state.impacts.get(d.id)
            if r:
                pax_open += r.kpis.pax_affected
                exposure += r.kpis.cost_exposure_usd
        stranded = 0
        for b in state.bookings.values():
            if eval_booking(state, b).outcome in ("stranded", "missed_connection"):
                stranded += b.pax_count
        viol = sum(1 for c in crew_duties(state) if c.violation)
        sev = {k: sum(1 for d in open_d if d.severity == k) for k in ("low", "moderate", "high", "critical")}
        return {
            "clock": state.clock, "clock_label": hhmm(state.clock), "speed": state.speed, "paused": state.paused, "version": state.version,
            "pipeline_busy": state.pipeline_busy, "otp_pct": otp, "services_total": len(state.services), "services_delayed": len(late),
            "services_cancelled": len(state.services) - len(live), "active_disruptions": len(open_d), "severity": sev,
            "pax_affected_open": pax_open, "cost_exposure_open_usd": exposure, "pax_without_itinerary": stranded, "crew_violations": viol,
            "work_orders_open": sum(1 for w in state.work_orders.values() if w.status != "completed"),
            "notifications_sent": len(state.notifications), "decisions": len(state.decisions),
            "pending_plans": sum(1 for p in state.plans.values() if p.status == "proposed"),
            "spend_usd": sum(state.total_spend.values()), "spend_breakdown": state.total_spend,
            "coaches_available": state.coaches_available, "coaches_total": state.coaches_total,
            "standby_crews_free": sum(1 for c in state.crews.values() if c.standby and not any(c.id in s.crew_ids and not s.cancelled for s in state.services.values())),
            "spare_vehicles_free": len([a for a in state.assets.values() if a.spare and not any(s.vehicle_id == a.id and not s.cancelled for s in state.services.values())]),
        }


@app.get("/api/network")
def network() -> dict[str, Any]:
    with state.lock:
        routes: dict[str, dict[str, Any]] = {}
        for s in state.services.values():
            if s.phase == "arrived" and not s.cancelled:
                continue
            key = f"{s.origin}-{s.dest}-{s.mode}"
            r = routes.setdefault(key, {"origin": s.origin, "dest": s.dest, "mode": s.mode, "services": 0, "delayed": 0, "cancelled": 0, "max_delay": 0})
            r["services"] += 1
            if s.cancelled:
                r["cancelled"] += 1
            elif s.delay_min + s.arr_extra >= 15:
                r["delayed"] += 1
                r["max_delay"] = max(r["max_delay"], s.delay_min + s.arr_extra)
        affected_nodes = {nid for d in state.disruptions.values() if d.status != "resolved" for nid in d.node_ids}
        return {"nodes": [n.model_dump() for n in state.nodes.values()], "routes": list(routes.values()), "affected_nodes": sorted(affected_nodes),
                "failed_assets": [a.model_dump() for a in state.assets.values() if a.status == "failed"]}


@app.get("/api/services")
def services(mode: Optional[str] = None, q: Optional[str] = None) -> list[dict[str, Any]]:
    with state.lock:
        out = []
        for s in sorted(state.services.values(), key=lambda s: s.sched_dep):
            if mode and s.mode != mode:
                continue
            if q and q.lower() not in f"{s.number} {s.origin} {s.dest} {s.vehicle_id}".lower():
                continue
            out.append({**s.model_dump(), "load_pct": round(100 * s.booked / s.capacity) if s.capacity else 0,
                        "origin_name": state.nodes[s.origin].name, "dest_name": state.nodes[s.dest].name})
        return out


@app.get("/api/crews")
def crews() -> list[dict[str, Any]]:
    with state.lock:
        duties = {c.crew_id: c for c in crew_duties(state)}
        out = []
        for c in state.crews.values():
            du = duties.get(c.id)
            out.append({**c.model_dump(), "services": du.services if du else [], "projected_duty_end": du.projected_duty_end if du else None,
                        "margin_min": du.margin_min if du else None, "violation": du.violation if du else False})
        return out


@app.get("/api/assets")
def assets() -> list[dict[str, Any]]:
    with state.lock:
        return feeds.asset_health_feed(state)


@app.get("/api/weather")
def weather() -> list[dict[str, Any]]:
    with state.lock:
        return [c.model_dump() for c in feeds.weather_feed(state)]


@app.get("/api/crowd")
def crowd() -> list[dict[str, Any]]:
    with state.lock:
        return [c.model_dump() for c in feeds.crowd_feed(state)]


@app.get("/api/status-feed")
def status_feed(limit: int = Query(60, ge=1, le=500)) -> list[dict[str, Any]]:
    with state.lock:
        return [e.model_dump() for e in reversed(state.status_events[-limit:])]


# -------------------------------------------------------------- disruptions
@app.get("/api/disruptions")
def disruptions() -> list[dict[str, Any]]:
    with state.lock:
        out = []
        for d in sorted(state.disruptions.values(), key=lambda d: d.created_at, reverse=True):
            r = state.impacts.get(d.id)
            plans = [p for p in state.plans.values() if p.disruption_id == d.id]
            out.append({**d.model_dump(), "kpis": r.kpis.model_dump() if r else None,
                        "pending_plans": sum(1 for p in plans if p.status == "proposed"), "plan_count": len(plans)})
        return out


@app.get("/api/disruptions/{did}")
def disruption(did: str) -> dict[str, Any]:
    with state.lock:
        d = _d(did)
        return {**d.model_dump(), "work_orders": [w.model_dump() for w in state.work_orders.values() if w.disruption_id == did]}


@app.get("/api/disruptions/{did}/impact")
def impact_report(did: str):
    with state.lock:
        _d(did)
        r = state.impacts.get(did)
        if not r:
            raise HTTPException(404, "Impact analysis not available yet")
        return r


@app.get("/api/disruptions/{did}/plans")
def disruption_plans(did: str):
    with state.lock:
        _d(did)
        return sorted([p for p in state.plans.values() if p.disruption_id == did], key=lambda p: (p.status != "proposed", p.rank, p.id))


@app.post("/api/disruptions/{did}/replan")
def replan(did: str):
    plans = controller.manual_replan(state, did)
    return {"plans": plans, "message": f"Generated {len(plans)} new strategies."}


# ------------------------------------------------------------------- plans
@app.get("/api/plans")
def plans(status: Optional[str] = None):
    with state.lock:
        return [p for p in state.plans.values() if not status or p.status == status]


@app.get("/api/plans/{pid}")
def plan(pid: str):
    with state.lock:
        p = state.plans.get(pid)
        if not p:
            raise HTTPException(404, "Unknown plan")
        return p


@app.post("/api/plans/{pid}/preview")
def preview(pid: str, req: PreviewRequest):
    with state.lock:
        p = state.plans.get(pid)
        if not p:
            raise HTTPException(404, "Unknown plan")
        if p.status != "proposed":
            raise HTTPException(409, f"Plan is {p.status}")
        d = state.disruptions[p.disruption_id]
        try:
            trial = state.fork()
            return recovery.revise(
                trial,
                p.model_copy(deep=True),
                d.model_copy(deep=True),
                state.impacts[d.id].model_copy(deep=True),
                req.params,
                [x.model_copy(deep=True) for x in state.plans.values() if x.disruption_id == d.id],
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc))


@app.post("/api/plans/{pid}/decision")
def decision(pid: str, req: DecisionRequest):
    return controller.decide(state, pid, req)


@app.get("/api/decisions")
def decisions():
    with state.lock:
        return list(reversed(state.decisions))


@app.get("/api/audit")
def audit(q: Optional[str] = None, actor: Optional[str] = None, action: Optional[str] = None,
          limit: int = Query(300, ge=1, le=1000)):
    with state.lock:
        rows = state.audit
        if actor:
            rows = [r for r in rows if actor.lower() in r.actor.lower()]
        if action:
            rows = [r for r in rows if action.lower() in r.action.lower()]
        if q:
            rows = [r for r in rows if q.lower() in f"{r.subject} {r.summary} {r.rationale}".lower()]
        return list(reversed(rows[-limit:])) if not (q or actor or action) else list(reversed(rows))[:limit]


# ----------------------------------------------------------------- bookings
def _booking_row(b) -> dict[str, Any]:
    ev = eval_booking(state, b)
    first, last = state.services[b.original_legs[0]], state.services[b.original_legs[-1]]
    return {"id": b.id, "pnr": b.pnr, "name": b.name, "tier": b.tier, "language": b.language, "pax_count": b.pax_count, "fare": b.fare, "needs": b.needs,
            "route": f"{first.origin}→{last.dest}", "legs": b.legs, "status": b.status, "outcome": ev.outcome, "delay_min": ev.delay,
            "planned_arrival": b.planned_arrival, "notifications": len(b.notification_ids)}


@app.get("/api/bookings")
def bookings(q: Optional[str] = None, outcome: Optional[str] = None,
             limit: int = Query(40, ge=1, le=500), offset: int = Query(0, ge=0)) -> dict[str, Any]:
    with state.lock:
        rows = []
        ql = (q or "").lower()
        for b in state.bookings.values():
            if ql and ql not in f"{b.pnr} {b.name} {b.id} {b.email}".lower():
                continue
            row = _booking_row(b)
            if outcome == "affected" and row["outcome"] == "ok":
                continue
            if outcome and outcome not in ("affected",) and row["outcome"] != outcome:
                continue
            rows.append(row)
        if not ql:
            order = {"stranded": 0, "missed_connection": 1, "delayed": 2, "ok": 3}
            rows.sort(key=lambda r: (order[r["outcome"]], r["id"]))
        return {"total": len(rows), "items": rows[offset:offset + limit]}


@app.get("/api/bookings/{bid}")
def booking(bid: str) -> dict[str, Any]:
    with state.lock:
        b = state.bookings.get(bid)
        if not b:
            raise HTTPException(404, "Unknown booking")
        ev = eval_booking(state, b)
        legs = [{**state.services[l].model_dump(), "origin_name": state.nodes[state.services[l].origin].name, "dest_name": state.nodes[state.services[l].dest].name} for l in b.legs]
        sc, label, reasons = priority(state, b, ev)
        return {**_booking_row(b), "email": b.email, "phone": b.phone, "legs_detail": legs, "original_legs": b.original_legs, "priority_score": sc,
                "priority_label": label, "priority_reasons": reasons, "history": b.change_history,
                "notifications": [state.notifications[n].model_dump() for n in reversed(b.notification_ids)]}


@app.get("/api/bookings/{bid}/options")
def booking_options(bid: str) -> dict[str, Any]:
    with state.lock:
        b = state.bookings.get(bid)
        if not b:
            raise HTTPException(404, "Unknown booking")
        label, opts = comms.options_for(state, b)
        return {"booking_state": label, "options": opts}


@app.post("/api/bookings/{bid}/rebook")
def rebook(bid: str, req: RebookRequest):
    return controller.self_service_rebook(state, bid, req.option_id)


# ------------------------------------------------------------ notifications
@app.get("/api/notifications")
def notifications(booking_id: Optional[str] = None, disruption_id: Optional[str] = None, kind: Optional[str] = None,
                  q: Optional[str] = None, limit: int = Query(60, ge=1, le=500),
                  offset: int = Query(0, ge=0)):
    with state.lock:
        rows = list(state.notifications.values())
        rows.reverse()
        if booking_id:
            rows = [n for n in rows if n.booking_id == booking_id]
        if disruption_id:
            rows = [n for n in rows if n.disruption_id == disruption_id]
        if kind:
            rows = [n for n in rows if n.kind == kind]
        if q:
            rows = [n for n in rows if q.lower() in f"{n.passenger_name} {n.pnr} {n.subject}".lower()]
        return {"total": len(rows), "items": rows[offset:offset + limit]}


@app.get("/api/notifications/{nid}")
def notification(nid: str, lang: Optional[str] = None):
    with state.lock:
        n = state.notifications.get(nid)
        if not n:
            raise HTTPException(404, "Unknown notification")
        if lang and lang != n.language:
            if lang not in ("en", "es", "fr", "de", "hi"):
                raise HTTPException(422, "Unsupported language")
            b = state.bookings[n.booking_id]
            d = state.disruptions.get(n.disruption_id) if n.disruption_id else None
            old = [l for l in b.original_legs]
            from .agents.comms import CAUSE, ON_TIME, DELAY_FMT, itinerary_text, render
            delay = n.delay_min
            ctx = {"name": b.name, "pnr": b.pnr, "cause": CAUSE[d.kind][lang] if d else CAUSE["severe_weather"][lang],
                   "delay": DELAY_FMT[lang].format(n=delay) if delay >= 5 else ON_TIME[lang], "old": " | ".join(n.itinerary_before) or "-",
                   "new": " | ".join(n.itinerary_after) or "-", "eta": "see itinerary", "alts": "-"}
            subj, body = render(n.kind, lang, ctx)
            return {**n.model_dump(), "language": lang, "subject": subj, "body": body, "translated": True}
        return {**n.model_dump(), "translated": False}


# --------------------------------------------------------- work orders etc.
@app.get("/api/work-orders")
def work_orders():
    with state.lock:
        return sorted(state.work_orders.values(), key=lambda w: (w.status == "completed", w.priority, w.id))


@app.post("/api/work-orders/{wid}/status")
def work_order_status(wid: str, req: WorkOrderUpdate):
    with state.lock:
        w = state.work_orders.get(wid)
        if not w:
            raise HTTPException(404, "Unknown work order")
        if w.status == "completed":
            raise HTTPException(409, "Work order already completed")
        if w.status == "in_progress" and req.status == "open":
            raise HTTPException(409, "An in-progress work order cannot be moved back to open")
        if w.category == "preventive" and req.status == "completed" and state.clock < w.window_start:
            raise HTTPException(409, f"Preventive work cannot be completed before its window starts at {hhmm(w.window_start)}")
        old = w.status
        w.status = req.status
        msg = f"{w.id} {old} -> {req.status}"
        if req.status == "completed":
            a = state.assets[w.asset_id]
            a.status, a.health, a.notes = "operational", 96, f"Repaired under {w.id}"
            state.restore_at.pop(a.id, None)
            if w.disruption_id and w.category == "corrective":
                d = state.disruptions[w.disruption_id]
                if d.kind != "severe_weather" and state.clock < d.expected_end:
                    d.expected_end = state.clock
                    msg += f"; {a.name} restored early, disruption cause cleared"
                if d.status == "awaiting_decision":
                    extra = set(state.impacts[d.id].scope_services) if d.id in state.impacts else set()
                    controller.replan(state, d, f"{w.id} completed; {a.name} restored", extra=extra, actor="controller")
            state.log_status("restored", f"{a.name} returned to service ({w.id})")
        state.add_audit("controller", "work_order_status", w.id, msg, disruption_id=w.disruption_id)
        return w


@app.get("/api/agents")
def agents() -> dict[str, Any]:
    with state.lock:
        latest: dict[str, Any] = {}
        for r in state.agent_runs:
            latest[r.agent] = r
        stats: dict[str, dict[str, Any]] = {}
        for r in state.agent_runs:
            s = stats.setdefault(r.agent, {"runs": 0, "failed": 0, "total_ms": 0})
            s["runs"] += 1
            s["failed"] += r.status == "failed"
            s["total_ms"] += r.duration_ms
        out = []
        for a in AGENT_REGISTRY:
            st = stats.get(a["name"], {"runs": 0, "failed": 0, "total_ms": 0})
            last = latest.get(a["name"])
            out.append({**a, "status": last.status if last else "idle", "runs": st["runs"], "failed": st["failed"],
                        "avg_ms": int(st["total_ms"] / st["runs"]) if st["runs"] else 0, "last_summary": last.summary if last else "No runs yet",
                        "last_run_at": last.wall_time if last else None})
        return {"agents": out, "runs": [r.model_dump() for r in reversed(state.agent_runs[-80:])], "pipeline_busy": state.pipeline_busy}


# ----------------------------------------------------------- simulation
@app.get("/api/scenarios")
def scenario_list():
    with state.lock:
        return scenarios.scenario_list(state)


def _run_pipeline(scn: str, pace: float, snapshot: dict[str, Any]) -> None:
    try:
        controller.run_cycle(state, pace=pace, scenario=scn)
    except Exception as exc:  # pipeline failures are surfaced in the agent monitor and audit log
        with state.lock:
            state.restore(snapshot)
            state.add_audit("system", "pipeline_error", scn, f"{type(exc).__name__}: {exc}")
            state.pipeline_busy = False


@app.post("/api/scenarios/{sid}/trigger")
def trigger(sid: str, wait: bool = Query(False)):
    with state.lock:
        if state.pipeline_busy:
            raise HTTPException(409, "The agent pipeline is still processing the previous event. Try again in a moment.")
        snapshot = state.snapshot()
        try:
            msg = scenarios.trigger(state, sid)
        except KeyError:
            raise HTTPException(404, f"Unknown scenario {sid}")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        state.add_audit("controller", "scenario_triggered", sid, msg)
        state.log_status("info", f"FEED ANOMALY: {msg}")
        state.pipeline_busy = True
    if wait:
        try:
            ids = controller.run_cycle(state, pace=0, scenario=sid)
        except Exception as exc:
            with state.lock:
                state.restore(snapshot)
                state.add_audit("system", "pipeline_error", sid, f"{type(exc).__name__}: {exc}")
            raise HTTPException(500, "The agent pipeline failed and all changes were rolled back")
        return {"message": msg, "disruptions": ids}
    threading.Thread(target=_run_pipeline, args=(sid, 0.7, snapshot), daemon=True).start()
    return {"message": msg, "disruptions": []}


@app.post("/api/sim/control")
def sim_control(req: SimControl) -> dict[str, Any]:
    with state.lock:
        if req.action == "pause":
            state.paused = True
        elif req.action == "resume":
            state.paused = False
        elif req.action == "speed":
            if req.value not in (1, 2, 5, 10, 15, 30):
                raise HTTPException(422, "Speed must be one of 1, 2, 5, 10, 15, 30 simulated minutes per second")
            state.speed = int(req.value)
        elif req.action == "advance":
            if not req.value or not (1 <= req.value <= 240):
                raise HTTPException(422, "Advance must be between 1 and 240 minutes")
            controller.tick(state, int(req.value))
        elif req.action == "reset":
            if state.pipeline_busy:
                raise HTTPException(409, "Pipeline busy; try again shortly")
            bootstrap(state, reset=True)
        state.bump("sim", action=req.action)
        return {"clock": state.clock, "clock_label": hhmm(state.clock), "paused": state.paused, "speed": state.speed}


@app.get("/api/events")
async def events(request: Request):
    async def gen():
        with state.lock:
            last_version = state.version
            last_seq = state.event_seq
        yield f"data: {json.dumps({'version': last_version, 'kind': 'hello'})}\n\n"
        beat = 0
        while True:
            if await request.is_disconnected():
                break
            await asyncio.sleep(0.4)
            beat += 1
            with state.lock:
                fresh = [e for e in state.events if e["seq"] > last_seq]
                current_version = state.version
                current_clock = state.clock
            if fresh:
                last_seq = fresh[-1]["seq"]
                last_version = current_version
                kinds = sorted({e["kind"] for e in fresh})
                yield f"data: {json.dumps({'version': last_version, 'kind': 'update', 'kinds': kinds, 'clock': current_clock})}\n\n"
            elif beat % 25 == 0:
                yield ": keep-alive\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --------------------------------------------------- optional static frontend
_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(404)
        f = _dist / full_path
        return FileResponse(f if f.is_file() else _dist / "index.html")
