# Security

Scope: a public, single-tenant, in-memory **demo** with simulated depots, fleet and roads, plus live public weather.
It has no user accounts, no tenants, no database and stores no personal data. Controls below were checked against the code
(`app/main.py`, `app/tools.py`, `app/agents.py`, `app/triage.py`, `app/report.py`, `Dockerfile`) after the backend upgrade.

## Assets and threat model

| Threat | Why it matters here | Mitigation (where) |
|---|---|---|
| Abuse of unauthenticated demo controls (flooding, closing every road, reset) | Anyone with the URL can mutate the one shared world | Per-client rate limits on every mutating call, body cap, validation (`_gate`, `RateLimiter` in `app/main.py`). Accepted by design so judges can try it; see Known limits |
| Cost and quota exhaustion of Gemini | Free tier; a loop of requests could drain it | Global cap of 5 Gemini calls/min (`LLM_PER_MINUTE`), swarm timeout (`SWARM_TIMEOUT_S`), then the deterministic planner serves the request |
| Malformed or oversized input | Parser DoS, injection into logs or prompts | Pydantic enums and bounds (item, node codes, quantity 1..5000); `Content-Length` required and capped at 2048 bytes (411/413) |
| Prompt injection via the model path | Model output reaches the UI | Agents only receive enum-validated values; tools return data, not instructions; events capped at 30 entries x 600 chars (`MAX_EVENTS`, `MAX_EVENT_CHARS`); the deterministic planner finishes any unmet quantity |
| Log injection and forged request ids | Audit trail integrity | Request id is generated server-side (never taken from the client); audit values are validated args serialised as JSON |
| Client IP spoofing to dodge limits | `X-Forwarded-For` is client-controlled | Only the Nth-from-right entry is trusted (`TRUSTED_PROXY_HOPS`: 1 on Cloud Run, 0 otherwise) |
| Limiter memory exhaustion | Unbounded client keys | `MAX_CLIENTS` = 10,000 with pruning; fails closed (429) beyond it |
| XSS / clickjacking / sniffing | Public web UI | CSP `default-src 'self'; frame-ancestors 'none'; base-uri 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, restrictive `Permissions-Policy`; no CORS enabled; React escapes rendered values |
| Information leakage in errors | Stack traces expose internals | Unhandled errors return a generic `{"detail":"Internal error"}`; details only in server logs |
| Secret exposure | API keys in repo or image | No keys in code or image; on Cloud Run Gemini is called through Vertex AI with the service account; `.env` is git-ignored; `.env.example` has empty values |
| Container compromise blast radius | Public service | Non-root user (uid 10001), slim base image |

## Audit logging

Every mutating action writes one JSON line to stdout (`audit()` in `app/main.py`): timestamp, request id, salted
12-char client hash, action and validated args. The salt is per-process, so hashes cannot be linked across restarts and
no raw IP is logged. Cloud Run forwards stdout to Cloud Logging. Rate-limit rejections are audited too.
The new POST endpoints `/api/triage`, `/api/scenario` and `/api/wind` call `audit()` and pass through the same middleware gate (2048-byte body cap, 30 mutations/min per client); `/api/request` and `/api/triage` additionally share a 10/min per-client limit. Triage audit lines carry counts only. `GET /api/health` and the `/healthz` alias are not rate limited; read-only GETs (`/api/report`, `/api/scenarios`, brief) are not audited.

## Data handling

Public and simulated data only. `/api/report` contains scenario, hazards, orders, alerts and unmet needs and no personal data
(built in `app/report.py` from order, alert and hazard data only). Weather is requested from Open-Meteo by node coordinates only; no user data leaves the
service except the validated request values, and for non-English driver briefs the deterministic English brief text, sent to Gemini when enabled. `FORCE_SIMULATED_AI=1` disables every model call. The brief path parameter is pattern-validated (`ORD-` plus digits) and unknown ids return 404.

## Known limits (not production-ready)

- **Unauthenticated by design**: `/api/hazard`, `/api/closure`, `/api/clear`, `/api/reset`, `/api/request` and the scenario, wind and triage
  controls change one shared world. There is no authentication, role separation or tenant model.
- **In-memory, single-process state**: restarts reset it; the rate limiter and Gemini cap are per instance, so scaling beyond one
  instance multiplies the limits. Cloud Run is deployed with `--max-instances 2`.
- **Audit log is stdout only**: no tamper-evident or durable sink.
- **No CSRF token**: there are no cookies or sessions, so the exposure is limited to the shared-world abuse above.
- **Simulated data**: depots, fleet and roads are fictional; do not use for real dispatch.

## Production hardening path

Authenticate with OIDC/IAP; add tenant membership, permission and resource-ownership checks on the server for every call
(never rely on frontend logic, Origin or client-supplied tenant headers); per-tenant state in a managed database;
separate roles for destructive controls (reset, clear); durable append-only audit sink; Cloud Armor or a gateway for
distributed rate limiting; dependency and image scanning in CI.

## Reporting

Use a private security advisory on the repository or contact the maintainers directly. Do not post exploit details publicly.

## Backend hardening notes (verified in code and tests)
- `Idempotency-Key` on POST /api/request and /api/triage: bounded in-memory store (500 entries, 10 min), keyed per client hash; same key and body replays, different body returns 422. Cleared on /api/reset.
- `GET /api/sitrep`: rate limited (20/min per client), audited, 5 s cache keyed on a hash of state facts. Model output is treated as untrusted: facts are passed as quoted data, reply must be strict JSON, length-capped and every number must appear in the facts; otherwise the deterministic text is returned with `fallback_reason`.
- Structured JSON logs with Cloud Logging `severity`; `X-Cloud-Trace-Context` is accepted only as a strict 32-hex id. Orders (200), alerts (30), idempotency and sitrep caches are bounded.
- Validation errors return plain-language 422s (valid town and item names) and never echo internals.
- Planning is serialised by a thread-level lock, covered by a threaded concurrency test (no duplicate order ids, no errors).
