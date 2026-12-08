"""Server-side trace history: survives refresh via /api/state, bounded, newest first, cleared on reset."""
from fastapi.testclient import TestClient

from app import main, tools

c = TestClient(main.app)


def hist():
    return c.get("/api/state").json()["trace_history"]


def test_empty_on_fresh_state():
    assert hist() == []


def test_dispatch_and_triage_recorded_newest_first():
    d = c.post("/api/request", json={"item": "water", "quantity": 100, "destination": "IDK"})
    assert d.status_code == 200
    t = c.post("/api/triage", json={"requests": [{"destination": "IDK", "item": "water", "quantity": 10, "urgency": 3}]})
    assert t.status_code == 200
    h = hist()
    assert [e["source"] for e in h] == ["triage", "dispatch"]
    disp = h[1]
    assert disp["run_id"].startswith("RUN-") and disp["at"] and disp["mode"] == d.json()["mode"]
    assert "100 water" in disp["summary"] and disp["trace"] == d.json()["trace"] and disp["events"] == d.json()["events"]
    assert h[0]["summary"] == "1 requests ranked" and h[0]["events"] == []


def test_idempotent_replay_not_duplicated():
    body = {"item": "water", "quantity": 10, "destination": "IDK"}
    for _ in range(2):
        c.post("/api/request", json=body, headers={"Idempotency-Key": "k-trace-1"})
    assert len(hist()) == 1


def test_bounded_to_ten():
    for i in range(14):
        tools.record_run("dispatch", "deterministic", f"run {i}", [])
    h = hist()
    assert len(h) == tools.TRACE_HISTORY_MAX == 10
    assert h[0]["summary"] == "run 13" and h[-1]["summary"] == "run 4"


def test_fallback_reason_kept():
    tools.record_run("dispatch", "deterministic", "x", [], [], "no key")
    assert hist()[0]["fallback_reason"] == "no key"


def test_sitrep_recorded_and_reset_clears():
    assert c.get("/api/sitrep").status_code == 200
    h = hist()
    assert h[0]["source"] == "sitrep" and h[0]["trace"][0]["tool"] == "write_sitrep"
    c.post("/api/reset")
    assert hist() == []
