"""End-to-end workflow tests. They exercise the same HTTP API the UI uses."""
import copy

import pytest
from fastapi.testclient import TestClient

from app.agents import controller
from app.bootstrap import bootstrap
from app.engine import crew_duties, eval_booking
from app.main import app, state

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh():
    bootstrap(state, reset=True)
    yield


def trigger(scn: str) -> list[str]:
    r = client.post(f"/api/scenarios/{scn}/trigger?wait=true")
    assert r.status_code == 200, r.text
    return r.json()["disruptions"]


def plans(did: str, status="proposed"):
    return [p for p in client.get(f"/api/disruptions/{did}/plans").json() if p["status"] == status]


def test_dataset_is_realistic_and_consistent():
    assert 50 <= len(state.services) <= 100
    assert len(state.bookings) > 1000
    assert any(s.mode == "flight" for s in state.services.values()) and any(s.mode == "train" for s in state.services.values())
    assert sum(1 for b in state.bookings.values() if len(b.legs) > 1) > 100
    # seat counts are derived from bookings, never above capacity
    for s in state.services.values():
        assert s.booked <= s.capacity
    # no crew roster is illegal before any disruption
    assert not any(c.violation for c in crew_duties(state))
    assert client.get("/api/health").json()["simulated"] is True


@pytest.mark.parametrize("scn,kind", [("storm_jfk", "severe_weather"), ("runway_ord", "runway_closure"),
                                      ("signal_nec", "signaling_failure"), ("aog_aircraft", "equipment_breakdown")])
def test_detect_classify_analyse_and_plan(scn, kind):
    ids = trigger(scn)
    assert len(ids) == 1
    d = client.get(f"/api/disruptions/{ids[0]}").json()
    assert d["kind"] == kind and d["evidence"] and 0 < d["confidence"] <= 1 and d["status"] == "awaiting_decision"
    imp = client.get(f"/api/disruptions/{ids[0]}/impact").json()
    assert imp["kpis"]["services_affected"] > 0 and imp["services"] and imp["bookings"]
    ps = plans(ids[0])
    assert len(ps) >= 2
    for p in ps:
        assert p["actions"] is not None and p["metrics"]["cost_usd"] >= 0 and 0 <= p["confidence"] <= 1
        assert p["confidence_factors"] and p["tradeoffs"] and p["resources"] and p["feasibility"] in ("feasible", "feasible_with_risks", "infeasible")
    assert sum(1 for p in ps if p["recommended"]) == 1


def test_retrigger_active_scenario_is_rejected():
    trigger("signal_nec")
    r = client.post("/api/scenarios/signal_nec/trigger?wait=true")
    assert r.status_code == 409


def test_approve_updates_state_and_notifies():
    did = trigger("aog_aircraft")[0]
    rec = next(p for p in plans(did) if p["recommended"])
    cancelled_before = sum(1 for s in state.services.values() if s.cancelled)
    r = client.post(f"/api/plans/{rec['id']}/decision", json={"action": "approve", "actor": "tester"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plan"]["status"] == "approved" and body["notifications_sent"] > 0
    assert state.disruptions[did].status == "mitigating"
    assert len(state.notifications) == body["notifications_sent"]
    # alternatives are no longer open
    assert not plans(did)
    # operational records changed
    assert sum(1 for s in state.services.values() if s.cancelled) <= cancelled_before
    changed = [b for b in state.bookings.values() if b.legs != b.original_legs]
    assert changed and all(b.status == "rebooked" for b in changed)
    for s in state.services.values():
        assert s.booked <= s.capacity
    # audit trail
    acts = [a.action for a in state.audit]
    assert "decision_approve" in acts and "action_applied" in acts
    assert client.get("/api/decisions").json()[0]["actor"] == "tester"
    # cannot decide twice
    assert client.post(f"/api/plans/{rec['id']}/decision", json={"action": "approve"}).status_code == 409
    n = client.get("/api/notifications").json()["items"][0]
    assert n["delivery"].startswith("simulated")


def test_infeasible_requires_override_with_rationale():
    did = trigger("storm_jfk")[0]
    inf = next(p for p in plans(did) if p["feasibility"] == "infeasible")
    assert client.post(f"/api/plans/{inf['id']}/decision", json={"action": "approve"}).status_code == 409
    assert client.post(f"/api/plans/{inf['id']}/decision", json={"action": "override", "rationale": "x"}).status_code == 422
    assert client.post(f"/api/plans/{inf['id']}/decision", json={"action": "override", "rationale": "Waive duty limits per regulator exemption"}).status_code == 422  # risks not acknowledged
    ok = client.post(f"/api/plans/{inf['id']}/decision", json={"action": "override", "rationale": "Waive duty limits per regulator exemption", "acknowledged_risks": inf["feasibility_issues"]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["plan"]["status"] == "overridden"
    assert state.decisions[-1].accepted_risks


def test_reject_and_modify_and_regenerate():
    did = trigger("signal_nec")[0]
    ps = plans(did)
    a, b = ps[0], ps[1]
    assert client.post(f"/api/plans/{a['id']}/decision", json={"action": "reject", "rationale": "no"}).status_code == 422
    assert client.post(f"/api/plans/{a['id']}/decision", json={"action": "reject", "rationale": "Too many cancellations"}).status_code == 200
    # preview then modify
    c = next(p for p in plans(did) if p["id"] != a["id"])
    pv = client.post(f"/api/plans/{c['id']}/preview", json={"params": {"hold_max": 0}})
    assert pv.status_code == 200 and pv.json()["params"]["hold_max"] == 0
    assert client.post(f"/api/plans/{c['id']}/preview", json={"params": {"hold_max": 999}}).status_code == 422
    assert client.post(f"/api/plans/{c['id']}/preview", json={"params": {"bogus": 1}}).status_code == 422
    m = client.post(f"/api/plans/{c['id']}/decision", json={"action": "modify", "params": {"hold_max": 0}, "rationale": "No holds"})
    assert m.status_code == 200
    new = m.json()["plan"]
    assert new["revision"] == c["revision"] + 1 and new["status"] == "proposed" and new["supersedes"] == c["id"]
    assert state.plans[c["id"]].status == "modified"
    # approve the modified plan
    assert client.post(f"/api/plans/{new['id']}/decision", json={"action": "approve" if new["feasibility"] != "infeasible" else "override", "rationale": "Go ahead after tweak", "acknowledged_risks": new["feasibility_issues"]}).status_code == 200
    # reject everything on another run and regenerate
    bootstrap(state, reset=True)
    did = trigger("signal_nec")[0]
    for p in plans(did):
        client.post(f"/api/plans/{p['id']}/decision", json={"action": "reject", "rationale": "Reject all for test"})
    assert not plans(did)
    r = client.post(f"/api/disruptions/{did}/replan")
    assert r.status_code == 200 and len(plans(did)) >= 2


def test_dynamic_replanning_on_cascading_event():
    first = trigger("storm_jfk")[0]
    old = plans(first)
    second = trigger("cascade_second")[0]
    assert second != first
    stale = [p for p in client.get(f"/api/disruptions/{first}/plans").json() if p["status"] == "stale"]
    new = plans(first)
    assert stale and len(new) >= 2, "overlapping event must replan the open disruption"
    assert state.disruptions[first].revision == 1
    assert all(p["diff"] for p in new)
    assert any(a.action == "replanned" for a in state.audit)
    assert {p["id"] for p in old}.isdisjoint({p["id"] for p in new})
    assert client.post(f"/api/plans/{old[0]['id']}/decision", json={"action": "approve"}).status_code == 409  # stale plan blocked
    assert len(plans(second)) >= 2


def test_self_service_rebooking_flow():
    did = trigger("aog_aircraft")[0]
    rows = client.get("/api/bookings?outcome=stranded&limit=5").json()["items"]
    assert rows
    bid, opts = None, None
    for row in client.get("/api/bookings?outcome=stranded&limit=40").json()["items"]:
        o = client.get(f"/api/bookings/{row['id']}/options").json()
        if o["options"]:
            bid, opts = row["id"], o
            break
    assert bid and opts["booking_state"] == "stranded"
    opt = opts["options"][0]
    assert opt["eligibility"] == "free_change"
    seats_before = {l: state.services[l].booked for l in opt["legs"]}
    r = client.post(f"/api/bookings/{bid}/rebook", json={"option_id": opt["option_id"]})
    assert r.status_code == 200, r.text
    b = state.bookings[bid]
    assert eval_booking(state, b).outcome in ("ok", "delayed") and b.status == "rebooked"
    for l in opt["legs"]:
        assert state.services[l].booked == seats_before[l] + b.pax_count
    assert any(n.kind == "self_service" and n.booking_id == bid for n in state.notifications.values())
    assert any(a.action == "self_service_rebook" for a in state.audit)
    # basic fares cannot change voluntarily when nothing is wrong
    healthy = next(b for b in state.bookings.values() if b.fare == "basic" and eval_booking(state, b).outcome == "ok" and b.status == "confirmed")
    o = client.get(f"/api/bookings/{healthy.id}/options").json()
    assert all(x["eligibility"] == "ineligible" for x in o["options"])
    if o["options"]:
        assert client.post(f"/api/bookings/{healthy.id}/rebook", json={"option_id": o["options"][0]["option_id"]}).status_code == 403
    assert client.post(f"/api/bookings/{bid}/rebook", json={"option_id": "OPT-nonsense"}).status_code == 409


def test_multilingual_notifications():
    did = trigger("signal_nec")[0]
    rec = next(p for p in plans(did) if p["recommended"])
    client.post(f"/api/plans/{rec['id']}/decision", json={"action": "approve"})
    n = client.get("/api/notifications?limit=1").json()["items"][0]
    for lang in ("en", "es", "fr", "de", "hi"):
        t = client.get(f"/api/notifications/{n['id']}?lang={lang}").json()
        assert t["subject"] and t["body"]
    assert client.get(f"/api/notifications/{n['id']}?lang=xx").status_code == 422


def test_work_order_completion_restores_asset():
    did = trigger("signal_nec")[0]
    wos = client.get("/api/work-orders").json()
    wo = next(w for w in wos if w["disruption_id"] == did)
    assert wo["category"] == "corrective" and wo["window_end"] > wo["window_start"]
    r = client.post(f"/api/work-orders/{wo['id']}/status", json={"status": "completed"})
    assert r.status_code == 200
    assert state.assets[wo["asset_id"]].status == "operational"
    assert client.post(f"/api/work-orders/{wo['id']}/status", json={"status": "open"}).status_code == 409
    assert any(w["category"] == "preventive" for w in wos)


def test_sim_controls_and_validation():
    c0 = state.clock
    assert client.post("/api/sim/control", json={"action": "advance", "value": 30}).status_code == 200
    assert state.clock == c0 + 30
    assert client.post("/api/sim/control", json={"action": "advance", "value": 0}).status_code == 422
    assert client.post("/api/sim/control", json={"action": "speed", "value": 7}).status_code == 422
    assert client.post("/api/sim/control", json={"action": "pause"}).json()["paused"] is True
    trigger("signal_nec")
    assert client.post("/api/sim/control", json={"action": "reset"}).status_code == 200
    assert not state.disruptions and state.clock == c0


def test_disruption_resolves_after_cause_clears():
    did = trigger("signal_nec")[0]
    rec = next(p for p in plans(did) if p["recommended"])
    client.post(f"/api/plans/{rec['id']}/decision", json={"action": "approve"})
    client.post("/api/sim/control", json={"action": "advance", "value": 180})
    assert state.disruptions[did].status == "resolved"
    assert state.assets["SIG-NYP-PHL30"].status == "operational"


def test_agents_monitor_and_overview():
    trigger("runway_ord")
    ag = client.get("/api/agents").json()
    assert len(ag["agents"]) == 6 and all(a["runs"] >= 1 for a in ag["agents"] if "Passenger" not in a["name"])
    ov = client.get("/api/overview").json()
    assert ov["active_disruptions"] == 1 and ov["pending_plans"] >= 2
    assert client.get("/api/network").json()["nodes"]
    assert client.get("/api/crowd").json()
    assert client.get("/api/weather").json()


def test_preview_is_read_only_and_parameter_types_are_strict():
    did = trigger("signal_nec")[0]
    p = plans(did)[0]
    counters = copy.deepcopy(state.counters)
    stored = {pid: plan.model_dump() for pid, plan in state.plans.items()}
    r = client.post(f"/api/plans/{p['id']}/preview", json={"params": {"hold_max": 0}})
    assert r.status_code == 200, r.text
    assert state.counters == counters
    assert {pid: plan.model_dump() for pid, plan in state.plans.items()} == stored
    assert client.post(f"/api/plans/{p['id']}/preview", json={"params": {"hold_max": 1.9}}).status_code == 422
    bool_key = next((x["key"] for x in p["param_specs"] if x["type"] == "bool"), None)
    if bool_key:
        assert client.post(f"/api/plans/{p['id']}/preview", json={"params": {bool_key: "false"}}).status_code == 422


def test_stale_passenger_assignment_blocks_plan_atomically():
    did = trigger("aog_aircraft")[0]
    p = next(p for p in plans(did) if any(a["type"] == "reaccommodate_batch" and a["params"]["assignments"] for a in p["actions"]))
    assignment = next(a for a in p["actions"] if a["type"] == "reaccommodate_batch")["params"]["assignments"][0]
    booking = state.bookings[assignment["booking_id"]]
    booking.legs = list(reversed(booking.legs))
    before = {
        "services": {sid: s.model_dump() for sid, s in state.services.items()},
        "bookings": {bid: b.model_dump() for bid, b in state.bookings.items()},
        "spend": copy.deepcopy(state.total_spend),
        "decisions": len(state.decisions),
    }
    r = client.post(f"/api/plans/{p['id']}/decision", json={"action": "approve"})
    assert r.status_code == 409, r.text
    assert state.plans[p["id"]].status == "proposed"
    assert len(state.decisions) == before["decisions"]
    assert state.total_spend == before["spend"]
    assert {sid: s.model_dump() for sid, s in state.services.items()} == before["services"]
    assert {bid: b.model_dump() for bid, b in state.bookings.items()} == before["bookings"]


def test_override_requires_exact_current_risks_and_failed_modify_is_atomic():
    did = trigger("storm_jfk")[0]
    p = next(p for p in plans(did) if p["feasibility"] == "infeasible")
    fake = client.post(f"/api/plans/{p['id']}/decision", json={
        "action": "override", "rationale": "Accept this operational exception", "acknowledged_risks": ["not a real risk"],
    })
    assert fake.status_code == 422
    before_ids = set(state.plans)
    before_status = state.plans[p["id"]].status
    adjustable = next(x for x in p["param_specs"] if x["type"] == "int")
    value = p["params"][adjustable["key"]]
    replacement = adjustable["min"] if value != adjustable["min"] else adjustable["max"]
    failed = client.post(f"/api/plans/{p['id']}/decision", json={
        "action": "modify", "params": {adjustable["key"]: replacement}, "then_approve": True,
        "rationale": "Approve the adjusted strategy",
    })
    if failed.status_code == 422:  # modified result remained infeasible
        assert set(state.plans) == before_ids
        assert state.plans[p["id"]].status == before_status
        assert not state.decisions


def test_work_order_completion_replans_and_pagination_is_validated():
    did = trigger("signal_nec")[0]
    old = {p["id"] for p in plans(did)}
    wo = next(w for w in client.get("/api/work-orders").json() if w["disruption_id"] == did)
    r = client.post(f"/api/work-orders/{wo['id']}/status", json={"status": "completed"})
    assert r.status_code == 200, r.text
    assert old.issubset({p.id for p in state.plans.values() if p.status == "stale"})
    assert plans(did)
    assert state.disruptions[did].revision == 1
    assert client.get("/api/bookings?limit=-1").status_code == 422
    assert client.get("/api/notifications?offset=-1").status_code == 422
    assert client.get("/api/status-feed?limit=9999").status_code == 422


def test_self_service_cost_is_committed_not_left_in_scratch_ledger():
    trigger("aog_aircraft")
    candidate = None
    for row in client.get("/api/bookings?outcome=stranded&limit=100").json()["items"]:
        opts = client.get(f"/api/bookings/{row['id']}/options").json()["options"]
        if opts:
            candidate = row["id"], opts[0]
            break
    assert candidate
    bid, option = candidate
    r = client.post(f"/api/bookings/{bid}/rebook", json={"option_id": option["option_id"]})
    assert r.status_code == 200, r.text
    assert state.total_spend.get("Re-accommodation", 0) > 0
    assert not state.ledger


def test_pipeline_failure_rolls_back_every_scenario_change(monkeypatch):
    before = state.snapshot()

    def fail(*_args, **_kwargs):
        raise RuntimeError("injected pipeline failure")

    monkeypatch.setattr(controller, "process_disruption", fail)
    r = client.post("/api/scenarios/signal_nec/trigger?wait=true")
    assert r.status_code == 500
    assert not state.disruptions
    assert not state.scenarios_triggered
    assert state.assets.keys() == before["assets"].keys()
    assert state.weather_overrides == before["weather_overrides"]
    assert state.audit[-1].action == "pipeline_error"
    assert not state.pipeline_busy


def test_reset_keeps_live_event_versions_monotonic():
    old_version, old_seq = state.version, state.event_seq
    r = client.post("/api/sim/control", json={"action": "reset"})
    assert r.status_code == 200
    assert state.version > old_version
    assert state.event_seq > old_seq

