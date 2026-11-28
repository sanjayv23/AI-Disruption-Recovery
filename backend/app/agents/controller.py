"""Operations Controller Agent.

Responsibility: orchestrate the other agents, enforce decision boundaries and guard rails,
apply human decisions to operational state and keep the audit trail.
Decision boundary: agents recommend, humans decide. Plans are never applied without an
explicit approve/override decision from a controller; infeasible plans need an override
with a written rationale and acknowledged risks.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Optional

from ..engine import apply_effects, eval_booking, hhmm, propagate, recount_seats, replay
from ..models import (
    AgentRun, Decision, Disruption, ImpactReport, RebookOption, RecoveryPlan, DecisionRequest, Notification,
)
from ..simulation import feeds, scenarios
from ..state import OpsState, wall_now
from . import comms, detection, impact, recovery, triage

AGENT = "Operations Controller Agent"

AGENT_REGISTRY = [
    {"name": detection.AGENT, "role": "Monitors weather, asset-health and status feeds; classifies anomalies and raises disruptions.",
     "inputs": ["Weather feed", "Asset-health feed", "Status feed"], "outputs": ["Disruption (kind, severity, evidence, confidence)"],
     "boundary": "Detects only. Never proposes or applies actions.", "protocol": "Publishes DisruptionDetected to the controller"},
    {"name": impact.AGENT, "role": "Walks the dependency graph to compute delay propagation, missed connections, crew duty-time breaches and bottlenecks.",
     "inputs": ["Disruption", "Schedule and rotations", "Bookings", "Crew rosters"], "outputs": ["ImpactReport"],
     "boundary": "Read-only. Simulates on a forked state; the controller commits effects.", "protocol": "Publishes ImpactAssessed"},
    {"name": recovery.AGENT, "role": "Generates and ranks recovery strategies, each simulated with the same operations that would be applied.",
     "inputs": ["ImpactReport", "Seat inventory", "Spare resources"], "outputs": ["3 RecoveryPlans with metrics, confidence and trade-offs"],
     "boundary": "Proposes only. Cannot mutate live state.", "protocol": "Publishes PlansProposed"},
    {"name": triage.AGENT, "role": "Prioritises asset faults and issues work orders with repair windows and dependent services.",
     "inputs": ["Disruption", "Asset health"], "outputs": ["WorkOrders"],
     "boundary": "Maintenance scope only; no operational plan changes.", "protocol": "Publishes WorkOrdersIssued"},
    {"name": comms.AGENT, "role": "Writes personalised multilingual notifications and powers passenger self-service rebooking.",
     "inputs": ["Approved decisions", "Updated itineraries"], "outputs": ["Notifications (simulated delivery)", "Rebooking options"],
     "boundary": "Communicates approved decisions only.", "protocol": "Triggered by DecisionApplied"},
    {"name": AGENT, "role": "Sequences the pipeline, enforces guard rails, applies approved plans, triggers replanning and writes the audit log.",
     "inputs": ["All agent events", "Controller decisions"], "outputs": ["Operational state changes", "Audit entries"],
     "boundary": "Final authority is the human controller.", "protocol": "Orchestrates all agents"},
]


class DecisionError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.message, self.status = message, status


# ----------------------------------------------------------- stage runner
def stage(state: OpsState, agent: str, trigger: str, did: Optional[str], fn: Callable[[], tuple[Any, str, dict[str, Any]]], pace: float = 0.0) -> Any:
    with state.lock:
        run = AgentRun(id=state.next_id("RUN"), agent=agent, status="running", sim_time=state.clock, wall_time=wall_now(), trigger=trigger,
                       summary="Working...", disruption_id=did)
        state.agent_runs.append(run)
        state.bump("agent", agent=agent, status="running")
    if pace:
        time.sleep(pace * 0.5)
    t0 = time.perf_counter()
    try:
        with state.lock:
            result, summary, detail = fn()
            run.status, run.summary, run.detail = "succeeded", summary, detail
    except Exception as exc:  # recorded, then re-raised so callers can react
        with state.lock:
            run.status, run.summary = "failed", f"{type(exc).__name__}: {exc}"
            run.duration_ms = int((time.perf_counter() - t0) * 1000)
            state.bump("agent", agent=agent, status="failed")
        raise
    with state.lock:
        run.duration_ms = int((time.perf_counter() - t0) * 1000)
        state.bump("agent", agent=agent, status="succeeded")
    if pace:
        time.sleep(pace * 0.5)
    return result


# --------------------------------------------------------------- pipeline
def run_cycle(state: OpsState, pace: float = 0.0, scenario: Optional[str] = None) -> list[str]:
    """Detection -> Impact -> Triage -> Recovery for every newly detected disruption."""
    with state.lock:
        state.pending_scenario = scenario
        state.pipeline_busy = True
    try:
        new: list[Disruption] = stage(
            state, detection.AGENT, "feed scan", None,
            lambda: _detect(state), pace,
        )
        for d in new:
            process_disruption(state, d, pace)
        return [d.id for d in new]
    finally:
        with state.lock:
            state.pending_scenario = None
            state.pipeline_busy = False
            state.bump("pipeline", busy=False)


def _detect(state: OpsState):
    found = detection.scan(state)
    for d in found:
        state.add_audit("agent:detection", "detected", d.id, f"{d.title} ({d.severity}, confidence {d.confidence:.0%})", disruption_id=d.id)
        state.log_status("info", f"DETECTED {d.severity.upper()}: {d.title}")
    return found, (f"Detected {len(found)} new disruption(s): " + "; ".join(f"{d.id} {d.kind}" for d in found)) if found else "No anomalies above thresholds", {"found": [d.id for d in found]}


def process_disruption(state: OpsState, d: Disruption, pace: float = 0.0) -> None:
    def _impact():
        report, effects = impact.analyze(state, d)
        apply_effects(state, effects, d.id)
        state.impacts[d.id] = report
        d.status = "analysed"
        k = report.kpis
        for s in report.services[:6]:
            state.log_status("cancelled" if s.cancelled else "delayed", f"{s.number} {s.route} {'cancelled' if s.cancelled else f'delayed {s.delay_min} min'}: {s.reason}", s.service_id)
        state.add_audit("agent:impact", "impact_assessed", d.id, f"{k.services_affected} services, {k.pax_affected} passengers, {k.missed_connections} pax missing connections, {k.crew_violations} crew violations, exposure ${k.cost_exposure_usd:,}", disruption_id=d.id)
        return report, f"{k.services_affected} services / {k.pax_affected} pax affected; {k.crew_violations} crew violation(s); exposure ${k.cost_exposure_usd:,}", k.model_dump()

    report: ImpactReport = stage(state, impact.AGENT, f"disruption {d.id}", d.id, _impact, pace)

    def _triage():
        wos = triage.triage(state, d)
        for w in wos:
            state.add_audit("agent:triage", "work_order_created", w.id, f"{w.priority} {w.title} on {w.asset_name}, window {hhmm(w.window_start)}-{hhmm(w.window_end)}", disruption_id=d.id)
        return wos, f"Issued {len(wos)} work order(s)", {"work_orders": [w.id for w in wos]}

    stage(state, triage.AGENT, f"disruption {d.id}", d.id, _triage, pace)

    def _recover():
        plans = recovery.propose(state, d, report)
        for p in plans:
            state.plans[p.id] = p
        d.status = "awaiting_decision"
        best = next((p for p in plans if p.recommended), plans[0])
        state.add_audit("agent:recovery", "plans_proposed", d.id, f"{len(plans)} strategies; recommended '{best.name}' (confidence {best.confidence:.0%})", disruption_id=d.id)
        return plans, f"Proposed {len(plans)} strategies; recommended '{best.name}'", {"plans": [p.id for p in plans]}

    stage(state, recovery.AGENT, f"impact {d.id}", d.id, _recover, pace)

    def _ctrl():
        touched = set(report.scope_services)
        replanned = replan_overlapping(state, d, touched, pace=0)
        state.log_status("info", f"{d.id}: recovery plans ready for controller review")
        return replanned, f"{d.id} queued for controller decision" + (f"; replanned {', '.join(replanned)}" if replanned else ""), {"replanned": replanned}

    stage(state, AGENT, f"disruption {d.id}", d.id, _ctrl, pace)


def _open_with_pending(state: OpsState, exclude: Optional[str]) -> list[Disruption]:
    out = []
    for x in state.disruptions.values():
        if x.id == exclude or x.status != "awaiting_decision":
            continue
        if any(p.disruption_id == x.id and p.status == "proposed" for p in state.plans.values()):
            out.append(x)
    return out


def plan_touch_set(state: OpsState, d: Disruption) -> set[str]:
    touched = set(state.impacts[d.id].scope_services) if d.id in state.impacts else set()
    for p in state.plans.values():
        if p.disruption_id == d.id and p.status == "proposed":
            for a in p.actions:
                if a.type == "reaccommodate_batch":
                    for asg in a.params["assignments"]:
                        touched.update(asg["new_legs"])
                elif a.type == "add_coach":
                    touched.add(a.params["service"]["id"])
                    touched.add("resource:coaches")
                elif a.type == "swap_vehicle":
                    touched.add(f"resource:vehicle:{a.params['to']}")
                    touched.update(a.params["service_ids"])
                elif a.type == "assign_standby":
                    touched.add(f"resource:crew:{a.params['standby_id']}")
                    touched.update(a.params["service_ids"])
                else:
                    sid = a.params.get("service_id")
                    if sid:
                        touched.add(sid)
                    touched.update(a.params.get("service_ids", []))
    return touched


def replan_overlapping(state: OpsState, cause: Disruption, changed: set[str], pace: float = 0.0) -> list[str]:
    done: list[str] = []
    for other in _open_with_pending(state, cause.id):
        if plan_touch_set(state, other) & changed:
            replan(state, other, f"{cause.id} ({cause.title}) changed shared services/resources", extra=changed, pace=pace)
            done.append(other.id)
    return done


def replan(state: OpsState, d: Disruption, reason: str, extra: Optional[set[str]] = None, pace: float = 0.0, actor: str = "agent:controller") -> list[RecoveryPlan]:
    old_plans = {p.kind: p for p in state.plans.values() if p.disruption_id == d.id and p.status == "proposed"}
    for p in old_plans.values():
        p.status = "stale"
    d.revision += 1
    prior = state.impacts.get(d.id)
    report = impact.reanalyze(state, d, prior, extra or set())
    state.impacts[d.id] = report
    plans = recovery.propose(state, d, report, supersedes=old_plans, revision=d.revision)
    for p in plans:
        state.plans[p.id] = p
    d.status = "awaiting_decision"
    state.add_audit(actor, "replanned", d.id, f"Revision {d.revision}: {len(plans)} new strategies replace {len(old_plans)} stale plan(s)", rationale=reason, disruption_id=d.id)
    state.log_status("info", f"{d.id} REPLANNED (rev {d.revision}): {reason}")
    state.bump("replan", disruption=d.id)
    return plans


def manual_replan(state: OpsState, did: str, pace: float = 0.0) -> list[RecoveryPlan]:
    with state.lock:
        d = state.disruptions.get(did)
        if not d:
            raise DecisionError("Unknown disruption", 404)
        if d.status == "resolved":
            raise DecisionError("Disruption is resolved; nothing to replan.")
        if d.status == "mitigating":
            raise DecisionError("A plan has already been approved for this disruption.")
        return replan(state, d, "Controller requested regeneration of strategies", actor="controller")


# --------------------------------------------------------------- decisions
def _scope(state: OpsState, d: Disruption) -> set[str]:
    return set(state.impacts[d.id].scope_bookings) if d.id in state.impacts else set()


def _validate_decision(plan: RecoveryPlan, action: str, rationale: str, acknowledged: list[str]) -> None:
    if action == "approve" and plan.feasibility == "infeasible":
        raise DecisionError("This plan breaches hard constraints (" + "; ".join(plan.feasibility_issues[:2]) + "). Use Override with a rationale and acknowledged risks.")
    if action == "override":
        if len(rationale) < 8:
            raise DecisionError("A rationale of at least 8 characters is required to override.", 422)
        missing = [risk for risk in plan.feasibility_issues if risk not in acknowledged]
        if missing:
            raise DecisionError("Acknowledge every current plan risk before overriding: " + "; ".join(missing), 422)


def _validate_replay(state: OpsState, plan: RecoveryPlan) -> None:
    """Prove every stored action still applies before touching live state."""
    trial = state.fork()
    try:
        replay(trial, plan.actions)
        recount_seats(trial)
    except (KeyError, ValueError) as exc:
        raise DecisionError(f"Plan is stale and cannot be applied safely: {exc}. Replan and review the new options.") from exc


def decide(state: OpsState, plan_id: str, req: DecisionRequest) -> dict[str, Any]:
    with state.lock:
        plan = state.plans.get(plan_id)
        if not plan:
            raise DecisionError("Unknown plan", 404)
        d = state.disruptions[plan.disruption_id]
        if plan.status != "proposed":
            raise DecisionError(f"Plan is '{plan.status}' and can no longer be decided." + (" It was superseded by a replan; use the latest plans." if plan.status == "stale" else ""))
        if d.status == "mitigating":
            raise DecisionError("Another plan was already approved for this disruption.")
        actor = req.actor.strip() or "controller"
        rat = req.rationale.strip()

        if req.action == "reject":
            if len(rat) < 8:
                raise DecisionError("A rationale of at least 8 characters is required to reject a plan.", 422)
            plan.status, plan.decided_by = "rejected", actor
            dec = _record(state, plan, d, "reject", actor, rat, f"Rejected '{plan.name}'")
            remaining = [p for p in state.plans.values() if p.disruption_id == d.id and p.status == "proposed"]
            return {"decision": dec, "plan": plan, "notifications_sent": 0, "message": "Plan rejected." + ("" if remaining else " No strategies remain; regenerate to get new options.")}

        if req.action == "modify":
            if not req.params:
                raise DecisionError("Provide parameters to modify.", 422)
            report = state.impacts[d.id]
            siblings = [p for p in state.plans.values() if p.disruption_id == d.id]
            counters_before = dict(state.counters)
            try:
                new = recovery.revise(state, plan, d, report, req.params, siblings)
                if req.then_approve:
                    next_action = "override" if new.feasibility == "infeasible" else "approve"
                    _validate_decision(new, next_action, rat or "Approved after modification", req.acknowledged_risks)
                    _validate_replay(state, new)
            except ValueError as exc:
                state.counters = counters_before
                raise DecisionError(str(exc), 422)
            except DecisionError:
                state.counters = counters_before
                raise
            plan.status = "modified"
            plan.decided_by = actor
            state.plans[new.id] = new
            dec = _record(state, plan, d, "modify", actor, rat or "Parameters adjusted", f"Modified '{plan.name}' -> revision {new.revision}: " + "; ".join(new.diff), new.id)
            if req.then_approve:
                return decide(state, new.id, DecisionRequest(action="override" if new.feasibility == "infeasible" else "approve", actor=actor, rationale=rat or "Approved after modification", acknowledged_risks=req.acknowledged_risks))
            return {"decision": dec, "plan": new, "notifications_sent": 0, "message": "Modified plan saved as a new revision. Review and approve it."}

        _validate_decision(plan, req.action, rat, req.acknowledged_risks)
        _validate_replay(state, plan)

        # apply to live state
        scope = _scope(state, d) | set(b for b in state.bookings if any(l in plan_touch_set_actions(plan) for l in state.bookings[b].legs))
        before = {bid: list(state.bookings[bid].legs) for bid in scope}
        before_metrics = recovery.evaluate_scope  # noqa: F841 (kept for clarity)
        state.ledger = {}
        replay(state, plan.actions)
        recount_seats(state)
        for k, v in state.ledger.items():
            state.total_spend[k] = state.total_spend.get(k, 0) + v
        state.ledger = {}
        plan.status = "approved" if req.action == "approve" else "overridden"
        plan.decided_by = actor
        d.status = "mitigating"
        for p in state.plans.values():
            if p.disruption_id == d.id and p.id != plan.id and p.status == "proposed":
                p.status = "rejected"
                p.decided_by = "system (alternative approved)"
        dec = _record(state, plan, d, req.action, actor, rat or "Approved as recommended" if plan.recommended else rat or "Approved", f"{'Overrode with' if req.action == 'override' else 'Approved'} '{plan.name}': " + f"{len(plan.actions)} actions, cost ${plan.metrics.cost_usd:,}, recovery {plan.metrics.recovery_minutes} min", None, req.acknowledged_risks if req.action == "override" else [])
        for a in plan.actions:
            state.add_audit(actor, "action_applied", plan.id, a.description, disruption_id=d.id)

        def _comms():
            n = comms.notify_decision(state, d, dec, before, scope)
            dec.notifications_sent = n
            return n, f"Sent {n} personalised notifications (simulated) in {len({state.bookings[b].language for b in scope})} languages", {"notifications": n}

        n = stage(state, comms.AGENT, f"decision {dec.id}", d.id, _comms, 0)
        changed = plan_touch_set_actions(plan)
        replanned = replan_overlapping(state, d, changed)
        state.bump("decision", plan=plan.id)
        msg = f"Plan approved and applied. {n} passengers notified (simulated)."
        if replanned:
            msg += f" Replanned open disruption(s): {', '.join(replanned)}."
        return {"decision": dec, "plan": plan, "notifications_sent": n, "message": msg}


def plan_touch_set_actions(plan: RecoveryPlan) -> set[str]:
    touched: set[str] = set()
    for a in plan.actions:
        if a.type == "reaccommodate_batch":
            for asg in a.params["assignments"]:
                touched.update(asg["new_legs"])
        elif a.type == "add_coach":
            touched.add(a.params["service"]["id"])
            touched.add("resource:coaches")
        elif a.type == "swap_vehicle":
            touched.add(f"resource:vehicle:{a.params['to']}")
            touched.update(a.params["service_ids"])
        elif a.type == "assign_standby":
            touched.add(f"resource:crew:{a.params['standby_id']}")
            touched.update(a.params["service_ids"])
        else:
            sid = a.params.get("service_id")
            if sid:
                touched.add(sid)
            touched.update(a.params.get("service_ids", []))
    return touched


def _record(state: OpsState, plan: RecoveryPlan, d: Disruption, action: str, actor: str, rationale: str, summary: str,
            resulting: Optional[str] = None, risks: Optional[list[str]] = None) -> Decision:
    dec = Decision(id=state.next_id("DEC"), plan_id=plan.id, disruption_id=d.id, action=action, actor=actor, rationale=rationale,  # type: ignore[arg-type]
                   sim_time=state.clock, wall_time=wall_now(), resulting_plan_id=resulting, summary=summary, accepted_risks=risks or [])
    state.decisions.append(dec)
    state.add_audit(actor, f"decision_{action}", plan.id, summary, rationale=rationale, before=f"Plan status: proposed", after=f"Plan status: {plan.status}", disruption_id=d.id)
    return dec


# ------------------------------------------------------------ self-service
def self_service_rebook(state: OpsState, booking_id: str, option_id: str) -> dict[str, Any]:
    with state.lock:
        b = state.bookings.get(booking_id)
        if not b:
            raise DecisionError("Unknown booking", 404)
        label, options = comms.options_for(state, b, limit=20)
        opt = next((o for o in options if o.option_id == option_id), None)
        if not opt:
            raise DecisionError("That option is no longer available (seats may have been taken). Refresh options and choose again.")
        if opt.eligibility == "ineligible":
            raise DecisionError(opt.eligibility_note, 403)
        ev = eval_booking(state, b)
        old = list(b.legs)
        from ..engine import break_context
        if ev.outcome in ("stranded", "missed_connection"):
            _node, _ready, keep = break_context(state, b, ev)
        else:
            _node, _ready, keep = comms.self_service_context(state, b)
        if keep >= len(old):
            raise DecisionError("This journey has already been completed and can no longer be changed.", 409)
        a = {"booking_id": b.id, "keep": keep, "new_legs": opt.legs, "extra_min": opt.extra_min, "expected_legs": old, "interline": False}
        from ..engine import apply_one_reaccommodation
        prior_cost = state.ledger.get("Re-accommodation", 0)
        if not apply_one_reaccommodation(state, a):
            raise DecisionError("Seats on that option were just taken. Please choose another.")
        added_cost = state.ledger.get("Re-accommodation", 0) - prior_cost
        if added_cost:
            state.total_spend["Re-accommodation"] = state.total_spend.get("Re-accommodation", 0) + added_cost
            if prior_cost:
                state.ledger["Re-accommodation"] = prior_cost
            else:
                state.ledger.pop("Re-accommodation", None)
        b.change_history.append(f"Self-service change at {hhmm(state.clock)}: {opt.option_id}")
        did = next((n for n in (state.notifications[x].disruption_id for x in reversed(b.notification_ids)) if n), None)
        d = state.disruptions.get(did) if did else None
        n = comms._make(state, b, "self_service", d, old, None)
        state.add_audit(f"passenger:{b.pnr}", "self_service_rebook", b.id, f"{b.name} changed {', '.join(old)} -> {', '.join(b.legs)}" + (f" (fee ${opt.fee_usd})" if opt.fee_usd else ""), disruption_id=did)
        state.bump("rebook", booking=b.id)
        return {"booking_id": b.id, "legs": b.legs, "fee_usd": opt.fee_usd, "notification": n}


# ------------------------------------------------------------- sim control
def tick_if_runnable(state: OpsState) -> bool:
    """Atomically check ticker guards and advance one configured step."""
    with state.lock:
        if state.paused or state.pipeline_busy or state.speed <= 0:
            return False
        tick(state, state.speed)
        return True


def tick(state: OpsState, minutes: int, pace: float = 0.0) -> list[str]:
    with state.lock:
        notes = feeds.advance_clock(state, minutes)
        # resolve disruptions whose cause has cleared
        for d in state.disruptions.values():
            if d.status == "resolved" or state.clock < d.expected_end:
                continue
            if d.status == "mitigating":
                d.status = "resolved"
                state.add_audit("agent:controller", "resolved", d.id, f"{d.title} cleared and recovery plan completed", disruption_id=d.id)
                state.log_status("restored", f"{d.id} resolved")
            elif d.status == "awaiting_decision" and "Cause cleared" not in d.summary:
                d.summary += f" Cause cleared at {hhmm(state.clock)}; a recovery decision is still required."
        for w in state.work_orders.values():
            if w.status != "completed" and w.category == "corrective" and state.clock >= w.window_end and w.asset_id not in state.restore_at and state.assets[w.asset_id].status == "operational":
                w.status = "completed"
        state.bump("tick", clock=state.clock)
    return notes

