import asyncio
import re
import time

import pytest
from fastapi.testclient import TestClient

from app import main, tools

BODY = {"item": "water", "quantity": 1200, "destination": "IDK"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")
    monkeypatch.setattr(main, "SWARM_TIMEOUT_S", 0.2)
    return TestClient(main.app)


def _patch(monkeypatch, fn):
    import app.agents as agents
    monkeypatch.setattr(agents, "run_swarm", fn)


def test_build_swarm_constructs_with_valid_placeholders():
    from google.adk.agents import LlmAgent, SequentialAgent

    from app.agents import GEN_CONFIG, MODEL, build_swarm
    swarm = build_swarm()
    assert isinstance(swarm, SequentialAgent) and len(swarm.sub_agents) == 4
    assert all(isinstance(a, LlmAgent) for a in swarm.sub_agents)
    assert MODEL.startswith("gemini-") and GEN_CONFIG.temperature <= 0.2 and GEN_CONFIG.max_output_tokens <= 1024
    assert all(a.generate_content_config is GEN_CONFIG for a in swarm.sub_agents)
    # ADK raises KeyError on a missing plain {key}; every cross-agent placeholder must be optional
    for a in swarm.sub_agents:
        for key in re.findall(r"\{(\w+\??)\}", a.instruction):
            assert key.endswith("?"), (a.name, key)
    assert {a.output_key for a in swarm.sub_agents} >= {"hazards", "supply_plan", "route_plan"}


def test_default_model_is_current_and_overridable(monkeypatch):
    import importlib

    import app.agents as agents
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert importlib.reload(agents).MODEL == "gemini-3.5-flash-lite"
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    assert importlib.reload(agents).MODEL == "gemini-3.8-flash"
    monkeypatch.delenv("GEMINI_MODEL")
    importlib.reload(agents)


def test_missing_state_key_renders_empty_in_adk():
    from google.adk.utils.instructions_utils import inject_session_state

    class Ctx:
        class _I:
            class session:
                state: dict = {}
        _invocation_context = _I()

    assert asyncio.run(inject_session_state("x {hazards?} y", Ctx())) == "x  y"


def test_swarm_success_creates_orders(client, monkeypatch):
    async def ok(item, qty, dest):
        tools.dispatch_delivery("S1", item, 1200, dest)
        return [{"agent": "dispatch_agent", "message": "done"}]
    _patch(monkeypatch, ok)
    r = client.post("/api/request", json=BODY).json()
    assert r["mode"] == "adk-swarm" and r["unmet"] == 0 and len(tools.STATE.orders) == 1
    assert not any("Safety net" in e["message"] for e in r["events"])


def test_swarm_raises_falls_back_without_leaking(client, monkeypatch):
    async def boom(*a):
        raise RuntimeError("secret-api-key-123 stacktrace")
    _patch(monkeypatch, boom)
    r = client.post("/api/request", json=BODY)
    assert r.json()["mode"] == "deterministic" and r.json()["unmet"] == 0 and tools.STATE.orders
    assert "secret" not in r.text


def test_model_404_falls_back(client, monkeypatch):
    async def gone(*a):
        raise RuntimeError("404 NOT_FOUND: models/gemini-retired is not found")
    _patch(monkeypatch, gone)
    r = client.post("/api/request", json=BODY).json()
    assert r["mode"] == "deterministic" and r["unmet"] == 0 and "404" not in str(r)


def test_swarm_hang_times_out_and_falls_back(client, monkeypatch):
    async def hang(*a):
        await asyncio.sleep(30)
    _patch(monkeypatch, hang)
    r = client.post("/api/request", json=BODY).json()
    assert r["mode"] == "deterministic" and r["unmet"] == 0 and tools.STATE.orders


def test_swarm_no_orders_triggers_safety_net(client, monkeypatch):
    async def chatty(*a):
        return [{"agent": "dispatch_agent", "message": "I did stuff"}]
    _patch(monkeypatch, chatty)
    r = client.post("/api/request", json=BODY).json()
    assert r["mode"] == "adk-swarm" and r["unmet"] == 0 and tools.STATE.orders
    assert any("Safety net" in e["message"] for e in r["events"])


def test_swarm_partial_then_raise_does_not_double_deliver(client, monkeypatch):
    async def partial(item, qty, dest):
        tools.dispatch_delivery("S1", item, 1000, dest)
        raise RuntimeError("quota")
    _patch(monkeypatch, partial)
    r = client.post("/api/request", json=BODY).json()
    assert r["unmet"] == 0 and sum(o["quantity"] for o in tools.STATE.orders) == 1200


def test_llm_budget_exhausted_uses_deterministic(client, monkeypatch):
    called = []

    async def ok(*a):
        called.append(1)
        return []
    _patch(monkeypatch, ok)
    main._llm_calls.extend([time.time()] * main.LLM_PER_MINUTE)
    assert client.post("/api/request", json=BODY).json()["mode"] == "deterministic" and not called
