"""FastAPI app: validated JSON API plus a static, accessible dashboard.

SECURITY MODEL. The demo controls (/api/hazard, /api/closure, /api/clear, /api/reset, /api/request) are
UNAUTHENTICATED BY DESIGN (also /api/scenario, /api/wind, /api/triage) so judges can try them; all state is one shared in-memory world. Compensating
controls: strict input validation, per-client rate limits on every mutating endpoint, a request body cap,
generic error responses (details only in server logs), JSON audit lines, security headers, no CORS.
For production add: authentication (OIDC/IAP), tenant-scoped authorization (verify user, tenant membership,
permission and resource ownership server-side on every call; never trust Origin/tenant headers), per-tenant
state (Firestore), role separation for destructive controls (reset/clear), and a durable audit sink.
"""
import asyncio
import contextlib
import contextvars
import hashlib
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
import uuid
from collections import OrderedDict, deque
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import planner, report, scenarios, sitrep, tools, triage
from .data import ITEMS, NODES, RISK_LEVELS
from .trace import Trace

STATIC = Path(__file__).parent / "static"
NodeId = Literal[tuple(NODES)]  # type: ignore[valid-type]
ItemName = Literal[ITEMS]  # type: ignore[valid-type]
LLM_PER_MINUTE = 5  # protects the free Gemini quota; excess requests use the deterministic planner
SWARM_TIMEOUT_S = float(os.getenv("SWARM_TIMEOUT_S", "45"))
MAX_BODY_BYTES = 2048  # real payloads are ~80 bytes
MUTATIONS_PER_MIN = 30  # per client, all mutating endpoints combined
REQUESTS_PER_MIN = 10  # per client, the heavier /api/request
MAX_CLIENTS = 10_000  # bounds limiter memory; fails closed beyond it
TRUSTED_PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "1" if os.getenv("K_SERVICE") else "0"))  # Cloud Run: 1
SITREP_PER_MIN = 20  # per client
SITREP_TIMEOUT_S = float(os.getenv("SITREP_TIMEOUT_S", "15"))
IDEM_MAX, IDEM_TTL_S = 500, 600.0  # bounded Idempotency-Key store
IDEM_KEY_RE = r"^[A-Za-z0-9_.:-]{8,64}$"
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
HEAVY_PATHS = {"/api/request", "/api/triage"}  # planning endpoints get the tighter REQUESTS_PER_MIN limit

log = logging.getLogger("relief.api")
audit_log = logging.getLogger("relief.audit")
if not audit_log.handlers:
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(message)s"))
    audit_log.addHandler(_h)
    audit_log.setLevel(logging.INFO)
    audit_log.propagate = False

class _JsonFormatter(logging.Formatter):
    """Cloud Logging structured line: severity, message, request id and trace correlation."""

    def format(self, record: logging.LogRecord) -> str:
        out = {"severity": record.levelname, "message": record.getMessage(), "logger": record.name,
               "request_id": _request_id.get()}
        if _trace.get():
            out["logging.googleapis.com/trace"] = _trace.get()
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, separators=(",", ":"))


_request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
_client: contextvars.ContextVar[str] = contextvars.ContextVar("client", default="-")
_trace: contextvars.ContextVar[str] = contextvars.ContextVar("trace", default="")
_idem: OrderedDict[tuple[str, str, str], tuple[float, str, dict]] = OrderedDict()
_SALT = secrets.token_hex(8)  # per-process: client hashes are not linkable across restarts
_llm_calls: deque = deque()
_PLAN_LOCK = threading.Lock()


@contextlib.asynccontextmanager
async def _plan_lock():
    """Serialise planning across all event loops/threads without blocking the loop (production has one loop;
    a threading lock also keeps idempotent retries and order ids correct if several loops ever exist)."""
    while not _PLAN_LOCK.acquire(blocking=False):
        await asyncio.sleep(0.005)
    try:
        yield
    finally:
        _PLAN_LOCK.release()


for _lg in (log, tools.log):
    if not any(isinstance(h.formatter, _JsonFormatter) for h in _lg.handlers):
        _jh = logging.StreamHandler(sys.stdout)
        _jh.setFormatter(_JsonFormatter())
        _lg.addHandler(_jh)
        _lg.setLevel(logging.INFO)


class RateLimiter:
    """Sliding-window limiter keyed by arbitrary strings (single process)."""

    def __init__(self) -> None:
        self.hits: dict[str, deque] = {}

    def clear(self) -> None:
        self.hits.clear()

    def check(self, key: str, limit: int, window: float = 60.0) -> int:
        """Record a hit; return 0 if allowed, else seconds to wait (Retry-After)."""
        t = time.monotonic()
        q = self.hits.get(key)
        if q is None:
            if len(self.hits) >= MAX_CLIENTS:
                self._prune(t, window)
                if len(self.hits) >= MAX_CLIENTS:
                    return int(window)
            q = self.hits[key] = deque()
        while q and t - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            return max(int(window - (t - q[0])) + 1, 1)
        q.append(t)
        return 0

    def _prune(self, t: float, window: float) -> None:
        for k in [k for k, q in self.hits.items() if not q or t - q[-1] > window]:
            del self.hits[k]


limiter = RateLimiter()

@contextlib.asynccontextmanager
async def _lifespan(_: FastAPI):
    """Warm the Open-Meteo cache in the background so the first /api/state is fast."""
    task = asyncio.create_task(asyncio.to_thread(tools.refresh_weather))
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="Relief Swarm", docs_url=None, redoc_url=None, lifespan=_lifespan)


def _client_ip(request: Request) -> str:
    """Socket peer, or the Nth-from-right X-Forwarded-For entry when behind trusted proxies."""
    fwd = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if TRUSTED_PROXY_HOPS and len(fwd) >= TRUSTED_PROXY_HOPS:
        return fwd[-TRUSTED_PROXY_HOPS]
    return request.client.host if request.client else "unknown"


def audit(action: str, **args: object) -> None:
    """One JSON line per mutating action. Contains only validated args and a salted client hash: no PII."""
    line = {"severity": "NOTICE", "ts": round(time.time(), 3), "request_id": _request_id.get(), "client": _client.get(),
            "action": action, "args": args}
    if _trace.get():
        line["logging.googleapis.com/trace"] = _trace.get()
    audit_log.info(json.dumps(line, separators=(",", ":")))


def _cloud_trace(request: Request) -> str:
    """Cloud Logging trace id from X-Cloud-Trace-Context ("TRACE_ID/SPAN;o=1"); only a strict 32-hex id is accepted."""
    raw = request.headers.get("x-cloud-trace-context", "").split("/")[0]
    if len(raw) != 32 or not all(c in "0123456789abcdefABCDEF" for c in raw):
        return ""
    project = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    return f"projects/{project}/traces/{raw.lower()}" if project else raw.lower()


def _reject(status: int, detail: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)


def _gate(request: Request) -> JSONResponse | None:
    """Body-size and rate-limit checks for mutating requests; returns a rejection or None."""
    if request.method not in MUTATING:
        return None
    length = request.headers.get("content-length")
    if length is None and request.headers.get("transfer-encoding"):
        return _reject(411, "Content-Length required")
    if length is not None and (not (length.isascii() and length.isdigit()) or int(length) > MAX_BODY_BYTES):
        return _reject(413, "Request body too large")
    client = _client.get()
    wait = limiter.check(f"m:{client}", MUTATIONS_PER_MIN)
    if not wait and request.url.path in HEAVY_PATHS:
        wait = limiter.check(f"r:{client}", REQUESTS_PER_MIN)
    if wait:
        audit("rate_limited", path=request.url.path)
        return _reject(429, "Too many requests; slow down.", {"Retry-After": str(wait)})
    return None


@app.middleware("http")
async def guard(request: Request, call_next):
    """Request id, abuse limits, generic 500s and security headers for every response."""
    rid = uuid.uuid4().hex[:16]  # never trust a client-supplied id (log injection)
    _request_id.set(rid)
    _trace.set(_cloud_trace(request))
    _client.set(hashlib.sha256(f"{_SALT}{_client_ip(request)}".encode()).hexdigest()[:12])
    try:
        resp = _gate(request) or await call_next(request)
    except Exception:
        log.exception("unhandled error")  # details stay server-side
        resp = _reject(500, "Internal error")
    resp.headers.update({
        "X-Request-ID": rid,
        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
        "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
        "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
        "Referrer-Policy": "no-referrer", "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
    })
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


class ReliefRequest(BaseModel):
    item: ItemName
    quantity: int = Field(ge=1, le=5000)
    destination: NodeId
    urgency: int = Field(default=3, ge=1, le=5)


class TriageItem(BaseModel):
    destination: NodeId
    item: ItemName
    quantity: int = Field(ge=1, le=5000)
    urgency: int = Field(ge=1, le=5)


class TriageIn(BaseModel):
    requests: list[TriageItem] = Field(min_length=1, max_length=triage.MAX_REQUESTS)


class ScenarioIn(BaseModel):
    name: Literal[tuple(scenarios.SCENARIOS)]  # type: ignore[valid-type]


class WindIn(BaseModel):
    kmh: float | None = Field(..., ge=0, le=120)  # null clears the override
    dir_deg: float | None = Field(default=None, ge=0, le=360)


class HazardIn(BaseModel):
    node: NodeId
    level: Literal[RISK_LEVELS]  # type: ignore[valid-type]


class ClosureIn(BaseModel):
    a: NodeId
    b: NodeId


def _forced_simulation() -> bool:
    """Operator switch for a Gemini/Vertex outage or an offline demo: never call a model, simulate the swarm."""
    return os.getenv("FORCE_SIMULATED_AI", "").lower() in ("1", "true", "yes")


def _llm_on() -> bool:
    if _forced_simulation():
        return False
    return bool(os.getenv("GOOGLE_API_KEY") or os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").upper() in ("TRUE", "1"))


def _llm_block_reason() -> str | None:
    """Why a model call is not allowed right now, or None. A permitted call consumes one unit of the budget."""
    if _forced_simulation():
        return "FORCE_SIMULATED_AI is set"
    if not _llm_on():
        return "no Gemini or Vertex AI credentials"
    now = time.time()
    while _llm_calls and now - _llm_calls[0] > 60:
        _llm_calls.popleft()
    if len(_llm_calls) >= LLM_PER_MINUTE:
        return "model budget for this minute is used up"
    _llm_calls.append(now)
    return None


def _llm_allowed() -> bool:
    """Global (not per-client) cap on Gemini calls to protect the free quota."""
    return _llm_block_reason() is None


async def _try_swarm(req: ReliefRequest, trace: Trace) -> tuple[str, list[dict], str | None]:
    """Run the ADK swarm if allowed. Returns (mode, events, fallback_reason). Any failure of Gemini or Vertex AI
    (credentials, quota, timeout, bad model, crash) degrades to the simulated swarm: the same four agents as
    deterministic code, so dispatching never depends on a model being reachable."""
    reason = _llm_block_reason()
    if reason:
        return "deterministic", [], reason
    try:
        from .agents import run_ctx, run_swarm  # lazy: ADK import is slow and unneeded offline
        run_ctx.set({"trace": trace, "urgency": req.urgency})
        events = await asyncio.wait_for(run_swarm(req.item, req.quantity, req.destination), SWARM_TIMEOUT_S)
        return "adk-swarm", events, None
    except Exception as exc:
        log.warning("swarm failed: %s", type(exc).__name__)
        trace.add("Swarm", "run_swarm", 0, "error", "gemini")
        why = "model call timed out" if isinstance(exc, TimeoutError) else "model call failed"
        return "deterministic", [{"agent": "System", "message": "Gemini swarm unavailable; using the deterministic planner."}], why


def _idem_lookup(key: str | None, path: str, body: dict) -> tuple[tuple[str, str, str] | None, str, JSONResponse | None]:
    """Return (store key, body digest, replay). Same key + same body replays the stored response; a different
    body under the same key is rejected (422) so a client bug cannot silently dispatch something else."""
    if key is None:
        return None, "", None
    if not re.fullmatch(IDEM_KEY_RE, key):
        raise HTTPException(400, "Invalid Idempotency-Key (8-64 chars: letters, digits, _ . : -)")
    k, digest = (_client.get(), path, key), hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    hit = _idem.get(k)
    if hit and time.monotonic() - hit[0] < IDEM_TTL_S:
        if hit[1] != digest:
            raise HTTPException(422, "Idempotency-Key was already used with a different request")
        return k, digest, JSONResponse(hit[2], headers={"Idempotent-Replay": "true"})
    return k, digest, None


def _idem_store(k: tuple[str, str, str] | None, digest: str, result: dict) -> None:
    if k is None:
        return
    _idem[k] = (time.monotonic(), digest, result)
    _idem.move_to_end(k)
    while len(_idem) > IDEM_MAX:
        _idem.popitem(last=False)


@app.exception_handler(RequestValidationError)
async def friendly_422(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Readable validation errors: list valid town names instead of raw pydantic literal ids."""
    msgs = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e.get("loc", ()) if x != "body")
        if e.get("type") == "literal_error" and loc.split(".")[-1] in ("destination", "node", "a", "b"):
            names = ", ".join(sorted(v[0] for v in NODES.values()))
            msgs.append(f"{loc}: unknown town. Valid destinations: {names}")
        elif e.get("type") == "literal_error" and loc.split(".")[-1] == "item":
            msgs.append(f"{loc}: unknown item. Valid items: {', '.join(ITEMS)}")
        else:
            msgs.append(f"{loc}: {e.get('msg', 'invalid value')}")
    return JSONResponse({"detail": "; ".join(msgs) or "Invalid request"}, status_code=422)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/healthz")
def healthz() -> dict:
    """Alias kept for older probes; Cloud Run reserves /healthz on some paths, so prefer /api/health."""
    return {"ok": True}


@app.get("/api/state")
def state() -> dict:
    tools.refresh_weather()  # TTL-cached (10 min); a failed fetch keeps last-good data and sets weather_stale
    return {**tools.snapshot(), "llm": _llm_on()}


@app.post("/api/request")
async def relief(req: ReliefRequest, idempotency_key: Annotated[str | None, Header()] = None):
    """Plan and dispatch. Whatever the swarm did or failed to do, the deterministic planner covers the rest.
    Optional Idempotency-Key header: a retry with the same key and body replays the first response."""
    async with _plan_lock():
        ik, digest, replay = _idem_lookup(idempotency_key, "/api/request", req.model_dump())
        if replay:
            return replay
        await run_in_threadpool(tools.refresh_weather)
        seq, trace = tools.order_seq(), Trace()
        mode, events, fallback_reason = await _try_swarm(req, trace)
        if fallback_reason and mode == "deterministic" and not events:
            events.append({"agent": "System", "message": f"Simulated swarm ({fallback_reason}): the four agents run as deterministic code."})
        left = req.quantity - tools.delivered_since(seq, req.item, req.destination)  # swarm may have partly worked
        if left > 0 and mode == "adk-swarm":
            events.append({"agent": "System", "message": f"Safety net: planner covering {left} unmet units."})
            left = await run_in_threadpool(planner.fulfill, req.item, left, req.destination, events,
                                           "Dispatch Agent", trace, req.urgency)
        elif left > 0:
            plan = await run_in_threadpool(planner.plan_relief, req.item, left, req.destination, trace, req.urgency)
            events, left = events + plan["events"], plan["unmet"]
        left = max(left, 0)
        if left and not tools.orders_since(seq):
            reason = tools.diagnose_unmet(req.item, req.destination, req.urgency)
            tools.record_held(req.item, req.quantity, req.destination, req.urgency, reason)
            events.append({"agent": "Dispatch Agent", "message": f"Held: {reason}."})
        unmet_reason = None
        if left:
            unmet_reason = tools.diagnose_unmet(req.item, req.destination, req.urgency)
            served = req.quantity - left
            unmet_reason = (f"{served} of {req.quantity} units dispatched; {left} unmet: {unmet_reason}")
        tools.set_need(req.destination, req.item, left, unmet_reason)
        if mode == "adk-swarm" and not trace.rows:  # swarm replaced in tests or gave no tool events
            trace.add("Swarm", "run_swarm", 0, "ok", "gemini")
        audit("request", item=req.item, quantity=req.quantity, destination=req.destination, urgency=req.urgency,
              mode=mode, unmet=left)
        result = {"mode": mode, "events": events, "unmet": left, "trace": trace.as_list(), "orders": tools.orders_since(seq),
                  "fallback_reason": fallback_reason, "unmet_units": left, "unmet_reason": unmet_reason}
        tools.record_run("dispatch", mode, f"{req.quantity} {req.item} to {req.destination}", trace.as_list(), events, fallback_reason)
        _idem_store(ik, digest, result)
        return result


@app.post("/api/triage")
async def triage_endpoint(body: TriageIn, idempotency_key: Annotated[str | None, Header()] = None):
    """Rank up to 12 requests and allocate scarce stock, vehicles and drone payload by urgency.
    Optional Idempotency-Key header: a retry with the same key and body replays the first response."""
    async with _plan_lock():
        ik, digest, replay = _idem_lookup(idempotency_key, "/api/triage", body.model_dump())
        if replay:
            return replay
        await run_in_threadpool(tools.refresh_weather)
        trace = Trace()
        reqs = [r.model_dump() for r in body.requests]
        decisions = await run_in_threadpool(triage.run, reqs, trace)
        audit("triage", n=len(reqs), served=sum(d["served"] for d in decisions), deferred=sum(d["deferred"] for d in decisions))
        result = {"decisions": decisions, "trace": trace.as_list(), "mode": "deterministic"}
        tools.record_run("triage", "deterministic", f"{len(reqs)} requests ranked", trace.as_list())
        _idem_store(ik, digest, result)
        return result


@app.get("/api/scenarios")
def scenario_list() -> dict:
    return {"scenarios": scenarios.listing()}


@app.post("/api/scenario")
def scenario(body: ScenarioIn) -> dict:
    audit("scenario", name=body.name)
    return tools.apply_scenario(body.name)


@app.post("/api/wind")
def wind(body: WindIn) -> dict:
    audit("wind", kmh=body.kmh, dir_deg=body.dir_deg)
    return tools.set_wind(body.kmh, body.dir_deg)


@app.get("/api/report", response_model=None)
def incident_report(format: Literal["json", "md"] = "json"):
    rep = report.build()
    return rep if format == "json" else PlainTextResponse(report.to_markdown(rep), media_type="text/markdown; charset=utf-8")


@app.get("/api/sitrep")
async def sitrep_endpoint(lang: Literal["en", "ml", "hi"] = "en") -> JSONResponse:
    """Situation report: deterministic text first, optionally rewritten by one bounded Gemini call."""
    wait = limiter.check(f"s:{_client.get()}", SITREP_PER_MIN)
    if wait:
        audit("rate_limited", path="/api/sitrep")
        return _reject(429, "Too many requests; slow down.", {"Retry-After": str(wait)})
    t_start = time.perf_counter()
    facts = await run_in_threadpool(sitrep.build_facts)
    key = sitrep.cache_key(facts, lang)
    cached = sitrep.cache_get(key)
    if cached:
        audit("sitrep", lang=lang, mode=cached["mode"], cached=True)
        return JSONResponse(cached)
    base = sitrep.deterministic(facts)
    body, mode, used, reason = base, "fallback", "en", _llm_block_reason()
    if reason is None:
        facts_json, base_json = json.dumps(facts, sort_keys=True), json.dumps(base)
        try:
            from .agents import rewrite_sitrep  # lazy: ADK/genai import is slow and unneeded offline
            raw = await asyncio.wait_for(rewrite_sitrep(sitrep.prompt(facts_json, base_json, lang)), SITREP_TIMEOUT_S)
            body, mode, used = sitrep.validate_rewrite(raw, facts_json, base), "gemini", lang
        except Exception as exc:
            log.warning("sitrep rewrite failed: %s", type(exc).__name__)
            reason = ("model call timed out" if isinstance(exc, TimeoutError)
                      else "model reply rejected" if isinstance(exc, ValueError) else "model call failed")
    out = sitrep.envelope(body, facts, lang, used, mode, reason)
    sitrep.cache_put(key, out)
    st = Trace()
    st.add("Sitrep Agent", "write_sitrep", (time.perf_counter() - t_start) * 1000, "ok" if mode == "gemini" else "fallback", mode)
    tools.record_run("sitrep", mode, f"Situation report ({lang})", st.as_list(), None, reason)
    audit("sitrep", lang=lang, mode=mode, cached=False)
    return JSONResponse(out)


@app.get("/api/orders/{order_id}/brief")
async def brief(order_id: Annotated[str, PathParam(pattern=r"^ORD-\d{3,6}$")], lang: Literal["en", "ml", "hi"] = "en") -> dict:
    """SMS-length driver brief. English is deterministic; ml/hi use Gemini and fall back to English."""
    order = tools.get_order(order_id)
    if order is None:
        raise HTTPException(404, "Unknown order")
    text, used = report.brief_text(order).strip() or f"{order_id}: status {order['status']}.", "en"
    if lang != "en" and _llm_allowed():
        try:
            from .agents import translate  # lazy: ADK/genai import is slow and unneeded offline
            text, used = await asyncio.wait_for(translate(text, lang), SWARM_TIMEOUT_S), lang
        except Exception as exc:
            log.warning("brief translation failed: %s", type(exc).__name__)
    return {"order_id": order_id, "lang": lang, "lang_used": used, "text": text}


@app.post("/api/hazard")
def hazard(body: HazardIn) -> dict:
    audit("hazard", node=body.node, level=body.level)
    return tools.set_override(body.node, body.level)


@app.post("/api/closure")
def closure(body: ClosureIn) -> dict:
    audit("closure", a=body.a, b=body.b)
    return tools.toggle_closure(body.a, body.b)


@app.post("/api/clear")
def clear() -> dict:
    audit("clear")
    return tools.clear_hazards()


@app.post("/api/reset")
def reset() -> dict:
    audit("reset")
    with tools.LOCK:
        tools.STATE.reset()
    sitrep.clear_cache()
    _idem.clear()
    return {"ok": True}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


if STATIC.is_dir():  # the UI bundle is built by the Docker image; API-only runs (CI) have no bundle
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
