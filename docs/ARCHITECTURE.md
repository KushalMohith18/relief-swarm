# Architecture

Facts below were checked against the merged `app/`, `tests/` and `frontend/src`.

## Swarm

```mermaid
flowchart LR
  UI["React dashboard<br/>SVG map, triage, alerts, trace"] -->|JSON| API["FastAPI<br/>validation, limits, audit, headers"]
  API --> GATE{"Gemini enabled<br/>and under 5/min?"}
  GATE -- yes --> SW
  GATE -- no --> PL["Deterministic planner"]
  subgraph SW["ADK SequentialAgent via Gemini"]
    HM["Hazard Monitor<br/>get_hazard_report"] --> SA["Supplier Agent<br/>find_supply"] --> RA["Route Agent<br/>plan_route"] --> DA["Dispatch Agent<br/>dispatch_delivery"]
  end
  SW -- "unmet units, error or timeout" --> PL
  SW --> T
  PL --> T["Deterministic tools and routing<br/>app/tools.py, routing.py"]
  T --> S[("In-memory world state<br/>orders, stock, fleet, hazards")]
  OM["Open-Meteo live weather<br/>10 min cache"] --> T
  S --> API
```

The four agents are thin wrappers over plain Python tools, so every decision is reproducible and unit-tested without an LLM.

## Data flow for one request

1. `POST /api/request` validates `{item, quantity, destination}` (enums and bounds), passes the rate-limit gate and takes a plan lock.
2. Weather is refreshed from Open-Meteo (cached 10 minutes; falls back to a low-risk baseline when offline).
3. If Gemini is configured and the global 5/min cap allows, the ADK swarm runs with a 45 s timeout; otherwise go to step 5.
4. Units the swarm delivered are subtracted; remaining units go to the deterministic planner (the "safety net").
5. Planner: nearest suppliers by safe route; Dijkstra with risk penalties that avoids closed roads and severe nodes; nearest idle vehicle; stock updated.
6. Response returns mode, event log and unmet units; one audit line is written.

## Drones, hybrid legs, triage

- **Physics** (`app/drone.py`, constants in `app/data.py`): payload max 5 kg, range 35 km at no wind, 60 km/h airspeed. Battery use per km scales with airspeed over ground speed, so headwind costs more and tailwind less. A hard 20% reserve is never planned into; wind above 45 km/h refuses the sortie. Distances are haversine on node lat/lon.
- **Hybrid planning** (`tools._plan`, `_hybrid`): truck only if the road path is open; if the destination is cut off the truck goes to the nearest reachable perimeter node and a drone flies the rest; if no mode works the order is recorded as `held` with the reason (`record_held`, `diagnose_unmet`). Small urgent orders (urgency 4 or higher) can fly instead of drive.
- **Triage** (`app/triage.py`): requests are ranked by urgency; each idle drone gets an exact 0/1 knapsack over payload and battery above the reserve (drones solved one after another, so the split across drones is greedy); trucks are served greedily by urgency because capacity (400 to 1500 units) is rarely the binding limit, stock is. Output per request: `served`, `deferred`, `reason`.
- **Autonomous re-plan** (`tools._replan`, `_halt`, `_reroute`): on hazard, closure, wind or scenario changes, orders in transit that now cross a closed road or severe node, or whose drone leg breaks the wind ceiling, become `at_risk`, are rerouted or swapped, and raise an alert (max 30 kept, newest first).
- **Explain and trace**: each order carries `explain.chosen` and up to 2 `rejected` alternatives; `app/trace.py` aggregates latency, status, mode and tokens per (agent, tool); tokens appear only when ADK usage metadata provides them.
- **Report and brief** (`app/report.py`): `/api/report` as JSON or Markdown; `/api/orders/{id}/brief` (English deterministic; ml/hi via Gemini with English fallback and `lang_used`; the live Gemini translation is untested).
- **Scenarios** (`app/scenarios.py`): `live`, `monsoon_surge`, `cyclone_winds`, `landslide_cutoff`, `triage_crunch` (stock scaled to 15% plus a prefilled list of ten requests).

## Fallback behaviour

| Failure | Behaviour |
|---|---|
| No Gemini credentials, or `FORCE_SIMULATED_AI=1` | Simulated swarm (the same four agents as deterministic code) serves the request (`mode: deterministic`); the response includes `fallback_reason` |
| Gemini cap (5/min) reached | Same, no error shown |
| Gemini error or 45 s timeout | Logged by exception type only; event says the deterministic planner is used |
| Swarm delivers only part | Safety-net planner covers the remainder |
| Open-Meteo unreachable | Baseline low-risk weather, retried after 60 s |
| No route or no stock | Reported as unmet units; if nothing at all can be dispatched, a `held` order with the reason is recorded and shown |

## API surface

Machine-readable schema: [`openapi.json`](openapi.json), regenerated with `python scripts/export_openapi.py` (CI fails if it is stale).
Health endpoint: `/api/health` (Cloud Run reserves `/healthz`; the old `/healthz` route is kept as an alias).

## PS 02 requirement -> evidence

| PS 02 requirement | Evidence |
|---|---|
| Multi-agent coordination | `app/agents.py`: four ADK agents in a `SequentialAgent` sharing session state |
| Monitor hazards in real time | Live Open-Meteo weather per node (`tools.refresh_weather`); simulated floods and closures via `/api/hazard`, `/api/closure` |
| Supply chain: find stock, allocate | `find_supply` over five suppliers with per-item stock; stock decremented on dispatch |
| Route around hazards | `app/routing.py`: Dijkstra with closure and severe-node avoidance and risk penalties |
| Dispatch and track | `dispatch_delivery` assigns the nearest idle vehicle; orders with ETA in `/api/state` |
| Keeps working under outage or load | Deterministic planner fallback; tests run with no network and no key |
| Secure, responsible operation | `SECURITY.md`; validation, rate limits, audit lines, headers |
| Last-mile drones, hybrid legs, triage, scenarios, autonomous re-plan | `app/drone.py`, `app/triage.py`, `app/scenarios.py`, `tools._replan`; tests in `tests/test_physics.py`, `test_triage.py`, `test_features.py` (136 backend tests, 97.8% line coverage) |
| Explainability and export | `explain` per order, `trace` per request, `/api/report` (JSON or Markdown), report download in the UI |
| Accessibility | 47 frontend tests with jest-axe and Playwright e2e axe scans (colour-contrast enabled, real Chromium) report 0 violations in light and dark, desktop and 375 px mobile. JS 135.3 KB gzip |

## Backend additions
- `/api/sitrep` (EOC situation report): `app/sitrep.py` builds volatile-free facts from state, a deterministic report, and optionally one bounded Gemini rewrite (same client, model, timeout and global per-minute budget as the swarm). Any failure returns the deterministic report with `fallback_reason`. Response includes `sections:[{title,bullets}]`, `mode`, `generated_at`.
- Weather: Open-Meteo cache is warmed in a background task at startup (3 s call timeout); on failure last-good data is kept and `/api/state.weather_stale` is true.
- Unmet demand: `/api/request` returns `unmet_units` and `unmet_reason`; `/api/state.needs[]` carries `reason`. `/api/state.sim_speed.sim_seconds_per_hour` (default 30, env `SIM_SECONDS_PER_HOUR`) sets the demo clock.
