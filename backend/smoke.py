import sys, time
from app.main import state
from app.bootstrap import bootstrap
from app.agents import controller
from app.simulation import scenarios

for scn in sys.argv[1:] or ["storm_jfk", "runway_ord", "signal_nec", "aog_aircraft"]:
    bootstrap(state, reset=True)
    t = time.time()
    scenarios.trigger(state, scn)
    ids = controller.run_cycle(state, 0, scn)
    print("=====", scn, ids, f"{time.time() - t:.1f}s")
    for did in ids:
        d = state.disruptions[did]
        print(d.id, d.kind, d.severity, d.severity_score, d.summary)
        print(state.impacts[did].kpis)
    for p in state.plans.values():
        m = p.metrics
        print(f" {p.id} {p.kind:19} rec={p.recommended} rank={p.rank} {p.feasibility:19} conf={p.confidence} cost={m.cost_usd} paxmin={m.pax_delay_minutes} rcv={m.recovery_minutes} str={m.stranded} mis={m.missed_connections} canc={m.cancelled_services} viol={m.crew_violations} acts={len(p.actions)}")
        for i in p.feasibility_issues:
            print("    -", i)
