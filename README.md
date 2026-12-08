# Relief Swarm: Autonomous Emergency Response and Supply Chain Logistics

PromptWars **PS 02**. During a Kerala flood, roads close, towns are cut off and stock is short. Relief Swarm is a swarm of
AI agents that watches the hazards, finds stock, routes around closed roads, dispatches trucks, and (as upgraded) covers
cut-off towns with drones, re-plans on its own when conditions change, and shows why it chose each route.

Built for three users: the **duty coordinator** (one glance: what is cut off, moving, short), the **field dispatcher**
(phone, poor light, one next action) and the **auditor** (why each decision, with an exportable record).

## Chosen vertical

**PS 02: Autonomous Emergency Response and Supply Chain Logistics Swarm.** Persona: the duty coordinator at a state
emergency operations centre during a monsoon flood, supported by field dispatchers. The assistant is smart and dynamic:
it decides from live context (weather, road closures, wind, stock, fleet) and re-plans by itself when that context changes.

## Approach and logic

1. **Sense**: live weather and wind per town (Open-Meteo), plus operator or scenario hazards and road closures.
2. **Decide**: deterministic tools do all the maths (Dijkstra routing around closed or severe areas, supplier ranking by
   safe-route distance, drone battery and wind physics, urgency-based triage). The LLM agents orchestrate and explain; they
   never invent numbers, so every decision can be unit-tested and audited.
3. **Act**: the Dispatch Agent assigns vehicles, creates orders (truck, drone or hybrid legs) and updates stock.
4. **Adapt**: any hazard, closure or wind change re-checks every order in transit and raises alerts (reroute, swap to
   truck, or flag at risk).
5. **Explain**: each order carries why it was chosen and what was rejected; a swarm trace and an incident report can be exported.
6. **Degrade safely**: if Gemini is unavailable the same four agents run as deterministic code, so requests never fail closed.

## Assumptions

- The road network (10 Kerala towns), suppliers, stock and fleet are **simulated demo data**; weather and wind are real.
- Travel speed is 40 km/h for trucks; drones are one-way sorties carried by the truck and recovered afterwards.
- A town is "cut off" when no truck route avoids closed roads and severe-risk nodes.
- State is in memory on a single Cloud Run instance; demo controls (hazards, closures, reset) are unauthenticated by design.
- Item weights are fixed per unit (water 1.0 kg, food 0.5, medicine 0.1, blankets 0.8, fuel 0.8).

## How the swarm works

Four [Google ADK](https://google.github.io/adk-docs/) agents (Gemini) run as a `SequentialAgent` and share results through session state:

| Agent | Tool | Job |
|---|---|---|
| Hazard Monitor | `get_hazard_report` | Live weather (Open-Meteo) plus simulated floods and closures per location |
| Supplier Agent | `find_supply` | Nearest suppliers (by safe route) holding the requested item |
| Route Agent | `plan_route` | Dijkstra route avoiding severe-weather nodes and closed roads |
| Dispatch Agent | `dispatch_delivery` | Assigns the nearest idle vehicle, creates the order, updates stock |

All decision logic is plain deterministic Python (`app/tools.py`, `app/routing.py`), unit-tested without an LLM. If Gemini is
unavailable, capped (5 calls/min) or under-delivers, a deterministic planner (`app/planner.py`) completes the request, so the
system never fails closed. Diagram and data flow: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Features

- Live weather per location, simulated floods and road closures, risk-aware routing, stock-aware multi-supplier allocation.
- **Drones for the last mile**: 4 drones at depots, 5 kg payload (per-item kg: water 1.0, food 0.5, medicine 0.1, blankets 0.8, fuel 0.8), 35 km range at no wind,
  battery use scaled by headwind, hard 20% battery reserve, wind above 45 km/h grounds drones and the order goes by truck. Wind is live Open-Meteo per node or set by a scenario or `/api/wind`.
- **Hybrid legs**: if a town is cut off by closed roads or severe nodes, a truck goes to the nearest reachable perimeter node and a drone covers the rest by straight line. Each order has `legs`; if nothing works it is `held` with a reason.
- **Triage** (`POST /api/triage`, up to 12 requests, urgency 1 to 5): exact 0/1 knapsack per idle drone sortie (payload and battery), greedy by urgency for trucks; returns ranked `served`/`deferred` with reasons.
- **Five scenarios** (`live`, `monsoon_surge`, `cyclone_winds`, `landslide_cutoff`, `triage_crunch`) via `/api/scenario`, described by `/api/scenarios`.
- **Autonomous re-plan**: when a closure, risk or wind change threatens an order in transit, it is marked `at_risk`, rerouted or swapped to a drone/truck, and an alert (`info|warn|critical`) is raised. The last 30 alerts are kept.
- **Explainability and audit**: every order has `explain` (chosen route plus up to 2 rejected alternatives with reasons); `trace` rows per agent tool (latency, status, mode, tokens when the model reports them); `/api/report?format=json|md` incident record.
- **Driver brief** (`/api/orders/{id}/brief?lang=en|ml|hi`): English is deterministic; Malayalam and Hindi go through Gemini and fall back to English (`lang_used`). The Gemini translation path has not been tested against the live model.
- **Simulated swarm fallback**: with no credentials, quota used up, timeout or error, the same four agents run as deterministic code and the response carries `fallback_reason`. `FORCE_SIMULATED_AI=1` forces this mode.
  urgency triage, scenario drills (`monsoon_surge`, `cyclone_winds`, `landslide_cutoff`, `triage_crunch`), autonomous re-plan alerts,
  per-order explanations, swarm trace, incident report export (JSON/Markdown), driver brief.
- Dashboard (React, pure-SVG map): situation bar, scenario drill picker, map with truck legs solid and drone legs dashed, wind arrow and cut-off towns, alerts feed, triage board, order drawer, swarm trace drawer, report export, light/dark theme, Ctrl+K palette, skip link, `aria-live` toasts, reduced-motion support.
- Demo data (suppliers, fleet, roads) is simulated; weather is real.

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8765
```

Build the UI once (output goes to `app/static`, which is git-ignored):

```powershell
cd frontend; npm ci; npm run build; cd ..
```

Open <http://localhost:8765>. With no credentials the app runs on the deterministic planner. To enable the swarm locally
set `GOOGLE_API_KEY` (free Google AI Studio key) in your environment. All variables are listed in [.env.example](.env.example); never commit real values.

## Test and quality gates

```powershell
.venv\Scripts\pip install ruff mypy            # CI installs these too
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m mypy
.venv\Scripts\python -m pytest                 # coverage gate (>= 90% on app/) is configured in pyproject.toml
cd frontend; npm test; npm run build
.venv\Scripts\python scripts/export_openapi.py # refresh docs/openapi.json
.venv\Scripts\python scripts/smoke.py http://localhost:8765   # health, headers, state, one dispatch, validation error
```

CI (`.github/workflows/ci.yml`) runs the Python job (ruff, mypy, pytest with coverage gate, OpenAPI freshness) and the frontend job
(`npm ci`, `npm test`, `npm run build`) with `contents: read` permissions. Set `FORCE_SIMULATED_AI=1` to run the demo without any model.

## Deploy (Google Cloud Run, free tier)

Multi-stage Docker build: a Node stage builds the React UI into `app/static`, then a slim Python stage runs FastAPI as a non-root user on `$PORT`.
Cloud Run calls Gemini through Vertex AI with its service account (grant `roles/aiplatform.user`), so no API key is stored.
Region `us-central1`; Vertex location `global`; model via `GEMINI_MODEL`. Ordered steps, verification and teardown: [deploy/DEPLOY.md](deploy/DEPLOY.md).

```powershell
gcloud run deploy relief-swarm --source . --project <project-id> --region us-central1 --allow-unauthenticated `
  --min-instances 0 --max-instances 2 --memory 512Mi --cpu 1 --concurrency 20 --timeout 120 `
  --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=<project-id>,GOOGLE_CLOUD_LOCATION=global,GEMINI_MODEL=gemini-3.5-flash-lite"
```

Cloud Run reserves `/healthz`; use `/api/health` for health checks.

## Evaluation criteria -> evidence

| Criterion | Evidence |
|---|---|
| Problem fit (PS 02) | Requirement-by-requirement table in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Multi-agent design | `app/agents.py` (4 ADK agents), deterministic tools in `app/tools.py` |
| Reliability and fallback | Deterministic planner; offline tests (no network, no key) |
| Security | [SECURITY.md](SECURITY.md): validation, rate limits, body cap, audit log, security headers, non-root container |
| Testing | Backend: 169 tests, 97.7% line coverage on `app/` (gate 90%), ruff and mypy clean. Frontend: 47 tests (Vitest, Testing Library, jest-axe) pass. End to end: 29 Playwright tests in `e2e/` (flows, scenarios, triage, export, themes, mobile, keyboard, API security) pass |
| Efficiency | Weather cached 10 min; Gemini capped at 5/min; frontend JS 135.3 KB gzip (420.5 KB raw, budget 175 KB), CSS about 7 KB gzip |
| Accessibility | Landmarks, skip link, `aria-live` toasts, severity as text plus icon plus colour, reduced motion. jest-axe reports 0 violations in light and dark, but the colour-contrast rule is disabled because jsdom cannot compute it: contrast is not machine-verified |
| API documentation | [docs/openapi.json](docs/openapi.json) generated by `scripts/export_openapi.py` |

## Known limits

State is in-memory (single instance) and the demo controls are unauthenticated by design for judging. Details and the production
hardening path are in [SECURITY.md](SECURITY.md).

## License

Dashboard text effects adapted from [React Bits](https://reactbits.dev) (MIT with Commons Clause); see `frontend/src/components/reactbits/LICENSE.txt`.
