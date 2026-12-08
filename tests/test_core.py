from fastapi.testclient import TestClient

from app import tools
from app.data import EDGES
from app.main import app
from app.routing import shortest_path


def test_shortest_path_basic():
    path, km, _ = shortest_path(EDGES, "KOC", "EKM")
    assert path == ["KOC", "EKM"] and km == 20


def test_closed_road_is_avoided():
    path, _, _ = shortest_path(EDGES, "KTM", "IDK", closed={frozenset(("KTM", "IDK"))})
    assert ("KTM", "IDK") not in list(zip(path, path[1:]))


def test_no_route_when_destination_cut_off():
    closed = {frozenset(e[:2]) for e in EDGES if "IDK" in e[:2]}
    assert shortest_path(EDGES, "KOC", "IDK", closed=closed) is None


def test_severe_node_is_not_transited():
    path, _, _ = shortest_path(EDGES, "KOC", "TCR", avoid={"EKM"})
    assert "EKM" not in path


def test_flood_reroutes_dispatch():
    tools.set_override("KTM", "severe")
    route = tools.plan_route("KLM", "IDK")
    assert "KTM" not in route["path"]


def test_find_supply_splits_across_suppliers_and_reports_shortfall():
    r = tools.find_supply("medicine", 99999, "KTM")
    assert r["unfulfilled"] > 0 and len(r["allocations"]) > 1


def test_dispatch_respects_capacity_and_stock():
    o = tools.dispatch_delivery("S1", "water", 4000, "IDK")
    assert o["quantity"] <= 1500 and o["remaining"] == 4000 - o["quantity"]
    assert tools.STATE.stock["S1"]["water"] == 4000 - o["quantity"]


def test_invalid_inputs_return_errors_not_crashes():
    assert "error" in tools.find_supply("gold", 5, "IDK")
    assert "error" in tools.plan_route("XXX", "IDK")
    assert "error" in tools.dispatch_delivery("S9", "water", 5, "IDK")


def test_api_request_fulfills_and_validates():
    c = TestClient(app)
    ok = c.post("/api/request", json={"item": "water", "quantity": 1200, "destination": "IDK"}).json()
    assert ok["mode"] == "deterministic" and ok["unmet"] == 0
    assert c.post("/api/request", json={"item": "gold", "quantity": 1, "destination": "IDK"}).status_code == 422
    assert c.post("/api/request", json={"item": "water", "quantity": 0, "destination": "IDK"}).status_code == 422


def test_security_headers_present():
    r = TestClient(app).get("/healthz")
    assert r.headers["x-content-type-options"] == "nosniff" and "default-src 'self'" in r.headers["content-security-policy"]


def test_override_shows_in_hazard_report():
    tools.set_override("KTM", "severe")
    assert tools.get_hazard_report()["locations"]["KTM"]["risk"] == "severe"
    assert TestClient(app).get("/api/state").json()["nodes"]["KTM"]["risk"] == "severe"


def test_clear_hazards_keeps_orders():
    tools.set_override("KTM", "severe")
    tools.toggle_closure("KTM", "IDK")
    tools.dispatch_delivery("S1", "water", 100, "KOC")
    tools.clear_hazards()
    assert not tools.STATE.overrides and not tools.STATE.closed and len(tools.STATE.orders) == 1


def test_route_agent_event_is_logged():
    r = TestClient(app).post("/api/request", json={"item": "water", "quantity": 500, "destination": "IDK"}).json()
    assert any(e["agent"] == "Route Agent" for e in r["events"])
