"""Situation report, idempotency, weather staleness, structured logs, security headers, concurrency."""
import json
import logging
import threading

import pytest
from conftest import REAL_REFRESH
from fastapi.testclient import TestClient

from app import main, sitrep, tools

c = TestClient(main.app)
BODY = {"item": "water", "quantity": 10, "destination": "IDK", "urgency": 3}


@pytest.fixture(autouse=True)
def _clean():
    sitrep.clear_cache()
    main._idem.clear()
    yield
    sitrep.clear_cache()
    main._idem.clear()


def test_sitrep_shape_and_fallback():
    r = c.get("/api/sitrep")
    assert r.status_code == 200
    j = r.json()
    assert j["mode"] == "fallback" and j["fallback_reason"] and j["lang_used"] == "en"
    assert {"generated_at", "lang", "headline", "what_changed", "risks_next_6h", "recommended_actions", "markdown", "facts"} <= set(j)
    assert 1 <= len(j["recommended_actions"]) <= 5
    assert "Recommended actions" in j["markdown"]
    assert r.headers["cache-control"] == "no-store"


def test_sitrep_reflects_state_and_lang_validation():
    c.post("/api/hazard", json={"node": "IDK", "level": "severe"})
    c.post("/api/wind", json={"kmh": 60, "dir_deg": 90})
    j = c.get("/api/sitrep").json()
    assert any("Wind 60" in x for x in j["risks_next_6h"])
    assert c.get("/api/sitrep?lang=xx").status_code == 422


def test_sitrep_cached_then_invalidated_by_state():
    a = c.get("/api/sitrep").json()
    b = c.get("/api/sitrep").json()
    assert a["generated_at"] == b["generated_at"] and len(sitrep._cache) == 1
    c.post("/api/wind", json={"kmh": 50, "dir_deg": 10})
    c.get("/api/sitrep")
    assert len(sitrep._cache) == 2


def test_sitrep_cache_bounded_and_expires(monkeypatch):
    for i in range(sitrep.CACHE_MAX + 5):
        sitrep.cache_put((str(i), "en"), {"mode": "fallback"})
    assert len(sitrep._cache) == sitrep.CACHE_MAX
    monkeypatch.setattr(sitrep, "CACHE_TTL_S", -1)
    assert sitrep.cache_get((str(sitrep.CACHE_MAX + 4), "en")) is None


def test_sitrep_rate_limited(monkeypatch):
    monkeypatch.setattr(main, "SITREP_PER_MIN", 2)
    codes = [c.get("/api/sitrep").status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_sitrep_audited(caplog):
    main.audit_log.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="relief.audit"):
            c.get("/api/sitrep?lang=hi")
    finally:
        main.audit_log.propagate = False
    rec = json.loads(caplog.records[-1].getMessage())
    assert rec["action"] == "sitrep" and rec["severity"] == "NOTICE" and rec["args"]["lang"] == "hi"


GOOD = {"headline": "Stable overall.", "what_changed": ["No new alerts."], "risks_next_6h": ["None in the next 6 hours."],
        "recommended_actions": ["Monitor."]}


def _llm(monkeypatch, reply):
    monkeypatch.setenv("GOOGLE_API_KEY", "x")

    async def fake(prompt):
        assert "DATA" in prompt and "FACTS:" in prompt
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr("app.agents.rewrite_sitrep", fake)


def test_sitrep_gemini_success(monkeypatch):
    _llm(monkeypatch, "```json\n" + json.dumps(GOOD) + "\n```")
    j = c.get("/api/sitrep?lang=ml").json()
    assert j["mode"] == "gemini" and j["fallback_reason"] is None and j["lang_used"] == "ml"
    assert j["headline"] == "Stable overall."


@pytest.mark.parametrize("reply,why", [
    ("not json", "model reply rejected"),
    (json.dumps({**GOOD, "headline": "Flood of 9999 people"}), "model reply rejected"),
    (json.dumps({**GOOD, "recommended_actions": ["a"] * 6}), "model reply rejected"),
    (json.dumps([1]), "model reply rejected"),
    (json.dumps({**GOOD, "headline": ""}), "model reply rejected"),
    (RuntimeError("boom"), "model call failed"),
    (TimeoutError(), "model call timed out"),
])
def test_sitrep_gemini_rejected_falls_back(monkeypatch, reply, why):
    _llm(monkeypatch, reply)
    j = c.get("/api/sitrep").json()
    assert j["mode"] == "fallback" and j["fallback_reason"] == why and j["lang_used"] == "en"


def test_sitrep_budget_exhausted(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "x")
    monkeypatch.setattr(main, "LLM_PER_MINUTE", 0)
    assert "budget" in c.get("/api/sitrep").json()["fallback_reason"]


def test_deterministic_branches():
    f = sitrep.build_facts()
    f.update(cut_off_towns=["A"], severe_areas=["B"], wind_kmh=50.0, weather_stale=True, min_drone_battery_pct=20.0,
             at_risk_orders=[{"id": "ORD-001", "item": "water", "destination": "A"}],
             unmet_needs=[{"town": "A", "item": "water", "units": 5}], held_orders=1)
    r = sitrep.deterministic(f)
    assert r["headline"].startswith("CRITICAL")
    assert 1 <= len(r["recommended_actions"]) <= 5 and len(r["risks_next_6h"]) <= 5
    assert any("Verify weather" in a for a in r["recommended_actions"])
    f.update(cut_off_towns=[], at_risk_orders=[], unmet_needs=[], severe_areas=[], held_orders=0, wind_kmh=0.0,
             weather_stale=False, min_drone_battery_pct=100.0)
    assert sitrep.deterministic(f)["headline"].startswith("STABLE")


def test_report_markdown_has_situation_summary():
    assert "## Situation summary" in c.get("/api/report?format=md").text


# ---------------------------------------------------------------- idempotency

def _count():
    return len(c.get("/api/state").json()["orders"])


def test_idempotent_request_replays_without_duplicate():
    h = {"Idempotency-Key": "retry-key-0001"}
    a = c.post("/api/request", json=BODY, headers=h)
    b = c.post("/api/request", json=BODY, headers=h)
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json() and b.headers["idempotent-replay"] == "true"
    assert _count() == 1
    d = c.post("/api/request", json=BODY, headers={"Idempotency-Key": "retry-key-0002"})
    assert d.status_code == 200 and _count() == 2


def test_idempotency_key_conflict_and_invalid():
    h = {"Idempotency-Key": "retry-key-0003"}
    assert c.post("/api/request", json=BODY, headers=h).status_code == 200
    assert c.post("/api/request", json={**BODY, "quantity": 11}, headers=h).status_code == 422
    assert c.post("/api/request", json=BODY, headers={"Idempotency-Key": "short"}).status_code == 400
    assert c.post("/api/request", json=BODY, headers={"Idempotency-Key": "bad key!!bad key!!"}).status_code == 400


def test_idempotent_triage_and_bounded_store(monkeypatch):
    t = {"requests": [{"destination": "IDK", "item": "water", "quantity": 5, "urgency": 4}]}
    h = {"Idempotency-Key": "triage-key-001"}
    a, b = c.post("/api/triage", json=t, headers=h), c.post("/api/triage", json=t, headers=h)
    assert a.json() == b.json() and b.headers["idempotent-replay"] == "true"
    monkeypatch.setattr(main, "IDEM_MAX", 3)
    for i in range(6):
        main._idem_store(("c", "/p", f"k{i}"), "d", {})
    assert len(main._idem) == 3


def test_idempotency_entry_expires(monkeypatch):
    h = {"Idempotency-Key": "expire-key-001"}
    c.post("/api/request", json=BODY, headers=h)
    monkeypatch.setattr(main, "IDEM_TTL_S", -1)
    c.post("/api/request", json=BODY, headers=h)
    assert _count() == 2


# ---------------------------------------------------------------- weather degradation

def test_weather_failure_keeps_last_good_and_flags_stale(monkeypatch):
    good = {n: {"precip_mm": 9.0, "wind_kmh": 5.0, "wind_dir": 0.0, "risk": "low"} for n in tools.NODES}
    monkeypatch.setattr(tools, "_fetch_weather", lambda: good)
    REAL_REFRESH(force=True)
    assert tools.snapshot()["weather_stale"] is False

    def boom():
        raise OSError("down")

    monkeypatch.setattr(tools, "_fetch_weather", boom)
    assert REAL_REFRESH(force=True) == "open-meteo (stale)"
    snap = tools.snapshot()  # /api/state would call the conftest-patched refresh
    assert snap["weather_stale"] is True and snap["nodes"]["IDK"]["rain_mm"] == 9.0
    assert "Weather feed unavailable" in " ".join(sitrep.deterministic(sitrep.build_facts())["what_changed"])
    monkeypatch.setattr(tools, "_fetch_weather", lambda: good)
    REAL_REFRESH(force=True)
    assert tools.snapshot()["weather_stale"] is False


def test_weather_never_fetched_and_down_is_flagged(monkeypatch):
    monkeypatch.setattr(tools, "_fetch_weather", lambda: (_ for _ in ()).throw(OSError("down")))
    tools.STATE.reset()
    assert REAL_REFRESH(force=True).startswith("unavailable")
    assert tools.snapshot()["weather_stale"] is True


# ---------------------------------------------------------------- headers, logs, edges

def test_security_headers_and_trace_log(monkeypatch, caplog):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "proj")
    r = c.get("/api/state", headers={"X-Cloud-Trace-Context": "a" * 32 + "/123;o=1"})
    for h in ("strict-transport-security", "cross-origin-opener-policy", "cross-origin-resource-policy", "x-frame-options"):
        assert h in r.headers
    assert r.headers["cache-control"] == "no-store"
    import io
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.setFormatter(main._JsonFormatter())
    main.log.addHandler(h)  # format while the request context is live
    try:
        with caplog.at_level(logging.INFO, logger="relief.api"):
            monkeypatch.setattr(main.tools, "snapshot", lambda: (_ for _ in ()).throw(RuntimeError("x")))
            c2 = TestClient(main.app, raise_server_exceptions=False)
            assert c2.get("/api/state", headers={"X-Cloud-Trace-Context": "b" * 32 + "/1"}).status_code == 500
    finally:
        main.log.removeHandler(h)
    line = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert line["severity"] == "ERROR" and line["logging.googleapis.com/trace"] == "projects/proj/traces/" + "b" * 32
    assert "exception" in line


def test_trace_header_rejects_garbage():
    class R:
        headers = {"x-cloud-trace-context": "zz\nforged/1"}
    assert main._cloud_trace(R()) == ""  # type: ignore[arg-type]
    R.headers = {"x-cloud-trace-context": "c" * 32}
    assert main._cloud_trace(R()) == "c" * 32  # type: ignore[arg-type]


def test_unicode_content_length_is_rejected_not_500():
    r = c.post("/api/clear", content=b"", headers={"Content-Length": b"\xb2"})
    assert r.status_code == 413


def test_reset_clears_caches():
    c.get("/api/sitrep")
    c.post("/api/request", json=BODY, headers={"Idempotency-Key": "reset-key-001"})
    c.post("/api/reset")
    assert not sitrep._cache and not main._idem


# ---------------------------------------------------------------- concurrency hammer

def test_concurrent_requests_no_duplicate_ids_or_errors(monkeypatch):
    monkeypatch.setattr(main, "REQUESTS_PER_MIN", 10_000)
    monkeypatch.setattr(main, "MUTATIONS_PER_MIN", 10_000)
    errors: list[object] = []
    ids: list[str] = []
    lock = threading.Lock()

    def worker(n: int) -> None:
        cl = TestClient(main.app)
        try:
            for k in range(4):
                r = cl.post("/api/request", json={**BODY, "quantity": 1 + (n + k) % 5})
                cl.get("/api/state")
                cl.get("/api/sitrep")
                if r.status_code != 200:
                    errors.append(r.status_code)
                    continue
                with lock:
                    ids.extend(o["id"] for o in r.json()["orders"])
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    assert len(ids) == len(set(ids))
    assert len(tools.STATE.orders) <= tools.MAX_ORDERS


def test_concurrent_same_idempotency_key_creates_one_order(monkeypatch):
    monkeypatch.setattr(main, "REQUESTS_PER_MIN", 10_000)
    res: list[int] = []

    def worker() -> None:
        res.append(TestClient(main.app).post("/api/request", json=BODY, headers={"Idempotency-Key": "same-key-0001"}).status_code)

    ts = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert res == [200] * 6 and len(tools.STATE.orders) == 1


def test_friendly_422_lists_town_names():
    r = c.post("/api/request", json={**BODY, "destination": "NOPE"})
    assert r.status_code == 422
    d = r.json()["detail"]
    assert "Valid destinations" in d and "Alappuzha" in d and "literal" not in d
    r = c.post("/api/request", json={**BODY, "item": "gold"})
    assert "Valid items" in r.json()["detail"]
    assert "quantity" in c.post("/api/request", json={**BODY, "quantity": 0}).json()["detail"]


def test_sitrep_sections_shape_and_sim_speed():
    j = c.get("/api/sitrep").json()
    assert [s["title"] for s in j["sections"]] == ["What changed", "Risks next 6h", "Recommended actions"]
    assert all(len(s["bullets"]) <= 5 for s in j["sections"]) and j["mode"] in ("gemini", "fallback") and j["generated_at"]
    assert c.get("/api/state").json()["sim_speed"]["sim_seconds_per_hour"] == tools.SIM_SECONDS_PER_HOUR >= 30


def test_lifespan_warms_weather(monkeypatch):
    calls = []
    monkeypatch.setattr(main.tools, "refresh_weather", lambda force=False: calls.append(1) or "x")
    with TestClient(main.app) as cl:
        cl.get("/api/health")
        import time as _t
        for _ in range(50):
            if calls:
                break
            _t.sleep(0.02)
    assert calls


def test_brief_never_empty():
    c.post("/api/request", json=BODY)
    oid = c.get("/api/state").json()["orders"][-1]["id"]
    assert c.get(f"/api/orders/{oid}/brief").json()["text"]
