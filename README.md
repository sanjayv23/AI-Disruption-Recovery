# AI Disruption Recovery & Asset Response Orchestrator

A multi-agent operations console for a simulated flight and rail network. When a disruption hits, six cooperating agents detect it, quantify the impact, propose competing recovery plans, triage failed infrastructure and notify passengers. A human controller approves, rejects, modifies or overrides each plan.

**Everything is simulated.** Weather, status and asset-health feeds, bookings, crews, payments and message delivery are generated locally and deterministically (seed `2026`). No external API, key or network is used, and no message is actually sent. The UI labels simulated delivery as such.

- **Frontend:** React 19 + TypeScript (Vite)
- **Backend:** Python, FastAPI, Pydantic, Uvicorn, with Server-Sent Events for live updates
- **Data:** 89 services (flights, trains, coaches), about 2,500 bookings, crews, 8 airports, 6 stations, and infrastructure assets

## Quick start (Windows PowerShell)

```powershell
.\run.ps1            # creates the venv, installs packages, builds the UI, serves http://127.0.0.1:8000
.\run.ps1 -Dev       # API on :8000 plus the Vite dev server on http://localhost:5173
.\run.ps1 -Test      # pytest (23 tests) and an end-to-end walk of the demo against a live server
```

Requirements: Python 3.10+ and Node 20+ on `PATH`. Manual equivalent:

```powershell
cd backend; python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt
cd ..\frontend; npm install; npm run build
cd ..\backend; .\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

## The six agents

| Agent | Reads | Produces | Boundary |
|---|---|---|---|
| Detection | Weather, status and asset feeds | Disruptions with severity, confidence and evidence | Never changes operations |
| Impact | Schedule, bookings, crews, assets | Affected services, passengers, crews, bottlenecks, cost | Read-only |
| Recovery Optimization | Impact report, resources | At least 2 strategies (typically 3) with time, cost, passenger impact, feasibility, confidence and trade-offs | Proposes only |
| Infrastructure Fault Triage | Asset health and disruptions | Diagnosis, repair window, work orders | Cannot repair assets itself |
| Passenger Communication | Approved decisions | Personalised, multilingual notifications (en, es, fr, de, hi) | Fires only after a decision |
| Operations Controller | All of the above | Pipeline orchestration, decisions, replanning, audit | Operations change only on a human decision |

Plans are lists of replayable operations. The same code simulates a plan on a copy of the state and applies it to the live state on approval, so the numbers you review are the numbers you get.

## Demo script (about 5 minutes)

1. Open **Command Center** and note the on-time performance, KPIs and map.
2. Go to **Simulator** and trigger **Thunderstorm at JFK**. Agents run in sequence; you land on the disruption.
3. **Disruptions** shows severity, confidence and the evidence behind the detection.
4. The **Impact** tab lists affected services, passengers by priority, crews at risk and bottlenecks.
5. Open **Recovery Plans**. Compare the three strategies side by side, including deltas against doing nothing, the trade-offs and confidence factors.
6. **Modify** a plan: adjust the sliders and watch the live preview recompute before saving.
7. **Approve** a plan (or **Override** an infeasible one, which requires you to acknowledge each risk). State updates and notifications go out, and the decision is logged.
8. **Communications** shows each passenger's message. Switch the preview language.
9. **Passenger Portal**: search a stranded or delayed passenger, review options and rebook. Fees and eligibility rules apply.
10. Back in **Simulator**, trigger **Second wave**. Open plans are superseded and re-proposed with a diff. Then check **Infrastructure** (complete a work order to restore an asset), **Agents** (run log) and **Audit** (every decision).

Other scenarios: runway closure at ORD, signaling failure on the Northeast Corridor, and an aircraft-on-ground equipment breakdown. **Reset demo** restores the initial state.

## Bonus features

- Work orders: corrective and preventive, with priority, repair window, skills, parts and procedure steps. Completing one restores the asset.
- Multilingual notifications: five languages, re-renderable in the preview.
- Crowd density: per-terminal readings, trends and stranded-passenger counts on the map and terminal panel.

## Layout

```
backend/app/   models.py, state.py, engine.py (delay propagation, crew duty, rebooking, plan replay)
               agents/ (detection, impact, recovery, triage, comms, controller)
               simulation/ (feeds, scenarios)  data/seed.py  main.py (REST + SSE)
backend/tests  pytest suite; backend/e2e_check.py walks the demo over HTTP
frontend/src   pages/, components/, api/ (typed client), hooks/ (SSE + data)
```

## Honest limitations

- Simulated time starts at 07:30 and advances while the clock runs, so exact figures can differ slightly between runs depending on when you trigger a scenario. Pause the clock for exactly repeatable numbers.
- Optimization uses transparent heuristics (rule-based strategies evaluated by full simulation), not a solver. Confidence scores are weighted heuristics, not calibrated probabilities.
- State lives in memory; restarting the server resets it.
- There are no real integrations: no airline, rail, weather or messaging systems, and no authentication (single operator).
