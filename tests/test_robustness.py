import json
import logging

from fastapi.testclient import TestClient

from app import main, tools

c = TestClient(main.app)
REQ = {"item": "water", "quantity": 100, "destination": "IDK"}


def test_request_id_header_and_unique():
    a, b = c.get("/healthz"), c.get("/healthz")
    assert a.headers["x-request-id"] != b.headers["x-request-id"]


def test_rate_limit_429_with_retry_after():
    codes = [c.post("/api/clear").status_code for _ in range(main.MUTATIONS_PER_MIN + 1)]
    assert codes[:-1] == [200] * main.MUTATIONS_PER_MIN and codes[-1] == 429
    r = c.post("/api/clear")
    assert int(r.headers["retry-after"]) >= 1 and "x-request-id" in r.headers
    assert c.get("/api/state").status_code == 200  # reads are not limited


def test_request_endpoint_has_tighter_limit():
    codes = [c.post("/api/request", json=REQ).status_code for _ in range(main.REQUESTS_PER_MIN + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}


def test_body_size_limit():
    r = c.post("/api/hazard", content=json.dumps({"node": "KTM", "level": "high", "pad": "x" * 5000}),
               headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_unhandled_error_is_generic(monkeypatch):
    def boom(*a):
        raise RuntimeError("db password=hunter2")
    monkeypatch.setattr(tools, "clear_hazards", boom)
    r = c.post("/api/clear")
    assert r.status_code == 500 and "hunter2" not in r.text and "x-request-id" in r.headers


def test_audit_log_line(caplog):
    main.audit_log.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="relief.audit"):
            c.post("/api/hazard", json={"node": "KTM", "level": "high"})
    finally:
        main.audit_log.propagate = False
    rec = json.loads(caplog.records[-1].getMessage())
    assert rec["action"] == "hazard" and rec["args"] == {"node": "KTM", "level": "high"}
    assert len(rec["client"]) == 12 and "testclient" not in caplog.text and rec["request_id"]


def test_no_cors_headers():
    r = c.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_vehicles_return_to_idle_after_eta(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(tools, "now", lambda: t[0])
    o = tools.dispatch_delivery("S1", "water", 100, "IDK")
    assert o["eta_remaining_s"] > 0
    s = c.get("/api/state").json()
    assert s["vehicles"][o["vehicle"]]["status"] == "en_route" and s["vehicles"][o["vehicle"]]["eta_remaining_s"] > 0
    assert s["orders"][-1]["eta_remaining_s"] > 0 and "_arrives_at" not in json.dumps(s)
    t[0] += o["eta_hours"] * tools.SIM_SECONDS_PER_HOUR + 1
    s = c.get("/api/state").json()
    assert s["vehicles"][o["vehicle"]]["status"] == "idle" and s["vehicles"][o["vehicle"]]["node"] == "IDK"
    assert s["orders"][-1]["eta_remaining_s"] == 0


def test_fleet_exhaustion_then_recovery(monkeypatch):
    t = [0.0]
    monkeypatch.setattr(tools, "now", lambda: t[0])
    ok = [tools.dispatch_delivery("S1", "water", 10, "IDK") for _ in range(8)]
    assert all("id" in o for o in ok)
    assert "error" in tools.dispatch_delivery("S1", "water", 10, "IDK")
    t[0] += 1000
    assert "id" in tools.dispatch_delivery("S1", "water", 10, "IDK")


def test_destination_equals_supplier_node():
    o = tools.dispatch_delivery("S1", "water", 100, "KOC")
    assert o["path"] == ["KOC"] and o["km"] == 0


def test_zero_stock_and_unmet_reported():
    tools.STATE.stock["S5"]["fuel"] = 0
    assert tools.dispatch_delivery("S5", "fuel", 5, "KTM") == {"error": "supplier out of stock"}
    r = c.post("/api/request", json={"item": "medicine", "quantity": 5000, "destination": "KTM"}).json()
    assert r["unmet"] > 0 and any(e["agent"] == "Supplier Agent" for e in r["events"])


def test_destination_unreachable_reports_unmet():
    for a, b in [("KTM", "IDK"), ("PTA", "IDK"), ("EKM", "IDK")]:
        tools.toggle_closure(a, b)
    r = c.post("/api/request", json={"item": "water", "quantity": 100, "destination": "IDK"}).json()
    assert r["unmet"] == 100 and [o["status"] for o in tools.STATE.orders] == ["held"]  # recorded, nothing shipped
    assert r["orders"][0]["hold_reason"] and r["orders"][0]["legs"] == []


def test_closure_invalidates_route_cache():
    before = tools.plan_route("KLM", "IDK")["path"]
    first_hop = (before[-2], before[-1])
    tools.toggle_closure(*first_hop)
    assert tuple(tools.plan_route("KLM", "IDK")["path"][-2:]) != first_hop
    tools.toggle_closure(*first_hop)
    assert tools.plan_route("KLM", "IDK")["path"] == before


def test_quantity_bounds():
    assert c.post("/api/request", json={**REQ, "quantity": 5001}).status_code == 422
    assert c.post("/api/request", json={**REQ, "quantity": 5000}).status_code == 200
    assert c.post("/api/request", json={**REQ, "quantity": 1}).status_code == 200


def test_state_contract_and_reset():
    c.post("/api/request", json=REQ)
    s = c.get("/api/state").json()
    assert {"nodes", "edges", "suppliers", "vehicles", "orders", "weather_source", "llm"} <= set(s)
    assert {"id", "item", "quantity", "supplier", "vehicle", "destination", "path", "km", "eta_hours", "remaining"} <= set(s["orders"][0])
    c.post("/api/reset")
    assert c.get("/api/state").json()["orders"] == []


def test_orders_history_is_bounded():
    tools.STATE.stock["S1"]["water"] = 10**9
    for _ in range(tools.MAX_ORDERS + 5):
        for v in tools.STATE.vehicles.values():
            v["status"] = "idle"
        tools.dispatch_delivery("S1", "water", 1, "KOC")
    assert len(tools.STATE.orders) == tools.MAX_ORDERS and tools.order_seq() == tools.MAX_ORDERS + 5


def test_weather_failure_is_nonfatal(monkeypatch):
    from conftest import REAL_REFRESH
    monkeypatch.setattr(tools, "refresh_weather", REAL_REFRESH)
    monkeypatch.setattr(tools, "_fetch_weather", lambda: (_ for _ in ()).throw(OSError("down")))
    tools.STATE.reset()
    assert "unavailable" in tools.refresh_weather()
    assert tools.get_hazard_report()["locations"]["KOC"]["risk"] == "low"
