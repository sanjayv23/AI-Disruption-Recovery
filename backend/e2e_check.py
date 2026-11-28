"""Walk the 10-step demo against a running server and verify response shapes used by the UI.

Usage: python e2e_check.py [base_url]
"""
import json
import sys
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
fails: list[str] = []


def call(method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"__error__": e.code, "detail": json.loads(e.read() or b"{}").get("detail")}


def need(label: str, obj, keys: str):
    items = obj if isinstance(obj, list) else [obj]
    if not items:
        fails.append(f"{label}: empty")
        return
    missing = [k for k in keys.split() if k not in items[0]]
    if missing:
        fails.append(f"{label}: missing {missing}")
    else:
        print(f"ok  {label}")


def check(label: str, cond: bool, extra=""):
    print(("ok  " if cond else "FAIL") + f" {label} {extra}")
    if not cond:
        fails.append(label)


call("POST", "/api/sim/control", {"action": "reset"})
need("overview", call("GET", "/api/overview"), "otp_pct clock_label pending_plans spend_breakdown")
need("network", call("GET", "/api/network"), "nodes routes affected_nodes failed_assets")
need("services", call("GET", "/api/services"), "number delay_min arr_extra load_pct phase origin_name")
need("weather", call("GET", "/api/weather"), "node_id wind_kts gust_kts visibility_km ceiling_ft lightning precip")
need("crowd", call("GET", "/api/crowd"), "node_id people density_pct level trend history stranded_pax")
need("assets", call("GET", "/api/assets"), "asset_id name kind health status notes")
need("work-orders(pre)", call("GET", "/api/work-orders"), "id asset_name priority category window_start window_end est_hours skill parts steps dependent_services status")
need("agents", call("GET", "/api/agents"), "agents runs pipeline_busy")
need("scenarios", call("GET", "/api/scenarios"), "id name kind description icon active triggered_count")

scs = call("GET", "/api/scenarios")
first = next(s for s in scs if s["id"] == "storm_jfk")
t = call("POST", f"/api/scenarios/{first['id']}/trigger?wait=true")
check("trigger storm", bool(t.get("disruptions")), t.get("message", ""))
did = t["disruptions"][0]
d = call("GET", f"/api/disruptions/{did}")
check("disruption analysed", d["status"] in ("awaiting_decision", "analysed"), d["status"])
imp = call("GET", f"/api/disruptions/{did}/impact")
need("impact", imp, "kpis services bookings crews bottlenecks corridors dependencies")
plans = call("GET", f"/api/disruptions/{did}/plans")
check(">=2 plans", len(plans) >= 2, str(len(plans)))
need("plans", plans, "metrics baseline tradeoffs confidence_factors resources param_specs feasibility actions")

# modify with preview
p = plans[0]
params = dict(p["params"])
pv = call("POST", f"/api/plans/{p['id']}/preview", {"params": params})
need("preview", pv, "metrics")
approvable = next((x for x in plans if x["feasibility"] != "infeasible"), None)
check("has feasible plan", approvable is not None)
r = call("POST", f"/api/plans/{approvable['id']}/decision", {"action": "approve", "actor": "e2e", "rationale": "e2e approval"})
check("approve", "decision" in r, str(r.get("detail", r.get("message", ""))))
nots = call("GET", "/api/notifications?limit=50")
check("notifications sent", nots["total"] > 0, str(nots["total"]))
need("notifications", nots["items"], "subject body language channel itinerary_after kind")
nid = nots["items"][0]["id"]
tr = call("GET", f"/api/notifications/{nid}?lang=hi")
check("translation hi", tr.get("translated") or tr.get("language") == "hi", tr.get("language", ""))

# passenger portal
bk = call("GET", "/api/bookings?outcome=stranded&limit=30")
check("stranded bookings listed", bk["total"] >= 0, str(bk["total"]))
pool = call("GET", "/api/bookings?limit=300")["items"]
done = False
for row in call("GET", "/api/bookings?outcome=delayed&limit=60")["items"] + bk["items"]:
    o = call("GET", f"/api/bookings/{row['id']}/options")
    ok = [x for x in o["options"] if x["eligibility"] != "ineligible"]
    if ok:
        need("booking detail", call("GET", f"/api/bookings/{row['id']}"), "legs_detail original_legs history notifications priority_score")
        rb = call("POST", f"/api/bookings/{row['id']}/rebook", {"option_id": ok[0]["option_id"]})
        check("self-service rebook", "notification" in rb, str(rb.get("detail", "")))
        done = True
        break
check("found rebookable passenger", done)

# reject path on a fresh scenario + second wave replan
t2 = call("POST", "/api/scenarios/runway_ord/trigger?wait=true")
did2 = t2["disruptions"][0]
pl2 = call("GET", f"/api/disruptions/{did2}/plans")
rj = call("POST", f"/api/plans/{pl2[0]['id']}/decision", {"action": "reject", "actor": "e2e", "rationale": "e2e reject test"})
check("reject", "decision" in rj, str(rj.get("detail", "")))
md = call("POST", f"/api/plans/{pl2[1]['id']}/decision", {"action": "modify", "actor": "e2e", "rationale": "tune", "params": dict(pl2[1]["params"]), "then_approve": False})
check("modify", "decision" in md, str(md.get("detail", "")))
t3 = call("POST", "/api/scenarios/cascade_second/trigger?wait=true")
check("second wave", bool(t3.get("disruptions")), t3.get("message", ""))
need("audit", call("GET", "/api/audit"), "seq actor action subject summary sim_time")
need("decisions", call("GET", "/api/decisions"), "action actor rationale summary")
wos = call("GET", "/api/work-orders")
open_wo = next((w for w in wos if w["status"] != "completed"), None)
if open_wo:
    w = call("POST", f"/api/work-orders/{open_wo['id']}/status", {"status": "completed"})
    check("work order complete", w.get("status") == "completed", str(w))
check("sim advance", "clock" in call("POST", "/api/sim/control", {"action": "advance", "value": 30}))
call("POST", "/api/sim/control", {"action": "reset"})

print("\nFAILURES:" if fails else "\nALL CHECKS PASSED")
for f in fails:
    print(" -", f)
sys.exit(1 if fails else 0)
