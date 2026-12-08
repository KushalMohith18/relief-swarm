"""Drones, hybrid legs, scenarios, autonomous re-plan, explainability, trace, report, brief."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main, tools
from app.data import DRONE_RESERVE_PCT

c = TestClient(main.app)


def req(item="water", quantity=10, destination="IDK", urgency=3):
    return c.post("/api/request", json={"item": item, "quantity": quantity, "destination": destination, "urgency": urgency}).json()


def alerts():
    return c.get("/api/state").json()["alerts"]


# ------------------------------------------------------------------ state contract

def test_state_contract_new_fields():
    s = c.get("/api/state").json()
    assert s["wind"] == {"kmh": 0.0, "dir_deg": 0, "source": "live"}
    assert s["scenario"] == {"name": "live", "title": "Live conditions"}
    assert [d["id"] for d in s["drones"]] == ["D1", "D2", "D3", "D4"]
    assert {"id", "name", "base", "status", "battery_pct", "payload_kg", "range_km"} <= set(s["drones"][0])
    assert s["drones"][0]["payload_kg"] == 5.0 and s["drones"][0]["range_km"] == 35.0
    assert s["alerts"] == [] and s["needs"] == []
    n = s["nodes"]["KTM"]
    assert {"id", "name", "lat", "lon", "risk", "rain_mm", "wind_kmh", "overridden", "cut_off"} <= set(n) and n["id"] == "KTM"


def test_cut_off_flag_and_overridden_flag():
    for pair in [("KTM", "IDK"), ("PTA", "IDK"), ("EKM", "IDK")]:
        tools.toggle_closure(*pair)
    tools.set_override("TVM", "high")
    nodes = c.get("/api/state").json()["nodes"]
    assert nodes["IDK"]["cut_off"] and not nodes["KOC"]["cut_off"] and nodes["TVM"]["overridden"] and not nodes["KOC"]["overridden"]


def test_severe_destination_is_not_cut_off_but_transit_is_blocked():
    tools.set_override("KTM", "severe")
    assert not tools._cut_off("KTM")  # a severe node can still be an endpoint


# ------------------------------------------------------------------ drones and mode choice

def test_urgent_small_load_flies_large_or_routine_load_drives():
    fly = req("medicine", 10, "EKM", urgency=5)["orders"][0]
    assert fly["mode"] == "drone" and fly["vehicle"].startswith("D") and fly["legs"][0]["mode"] == "drone"
    assert fly["legs"][0]["from"] == "KOC" and fly["legs"][0]["to"] == "EKM"
    assert req("medicine", 10, "EKM", urgency=3)["orders"][0]["mode"] == "truck"
    assert req("water", 200, "EKM", urgency=5)["orders"][0]["mode"] == "truck"  # 200 kg cannot fly


def test_drone_payload_is_mass_based():
    assert tools._units_cap("water") == 5 and tools._units_cap("medicine") == 50 and tools._units_cap("food") == 10
    assert req("medicine", 50, "EKM", urgency=5)["orders"][0]["mode"] == "drone"   # 5.0 kg exactly
    assert req("medicine", 51, "EKM", urgency=5)["orders"][0]["mode"] == "truck"   # 5.1 kg


def test_drone_battery_state_and_lifecycle(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(tools, "now", lambda: t[0])
    o = tools.dispatch_delivery("S1", "medicine", 10, "EKM", 5)
    d = next(x for x in c.get("/api/state").json()["drones"] if x["id"] == o["vehicle"])
    assert d["status"] == "flying" and DRONE_RESERVE_PCT <= d["battery_pct"] < 100 and d["eta_remaining_s"] > 0
    t[0] += o["eta_hours"] * tools.SIM_SECONDS_PER_HOUR + 0.1
    assert next(x for x in c.get("/api/state").json()["drones"] if x["id"] == o["vehicle"])["status"] == "charging"
    t[0] += tools.SIM_SECONDS_PER_HOUR * 2
    d = next(x for x in c.get("/api/state").json()["drones"] if x["id"] == o["vehicle"])
    assert d["status"] == "idle" and d["battery_pct"] == 100.0 and "eta_remaining_s" not in d
    assert c.get("/api/state").json()["orders"][-1]["status"] == "delivered"


def test_wind_ceiling_sends_urgent_load_by_truck_and_explains_why():
    tools.set_wind(58)
    o = req("medicine", 10, "EKM", urgency=5)["orders"][0]
    assert o["mode"] == "truck"
    assert any("ceiling" in r["reason"] and r["route"].startswith("Drone") for r in o["explain"]["rejected"])


def test_no_idle_drone_means_truck():
    for d in tools.STATE.drones.values():
        d["status"] = "charging"
        d["_charged_at"] = 1e18
    leg = tools.plan_drone_leg("KOC", "EKM")
    assert leg["feasible"] is False and leg["reason"] == "no idle drone"
    assert req("medicine", 10, "EKM", urgency=5)["orders"][0]["mode"] == "truck"


def test_plan_drone_leg_tool():
    ok = tools.plan_drone_leg("KOC", "EKM")
    assert ok["feasible"] and ok["drone_id"] and 20 < ok["km"] < 23 and ok["reason"] is None
    far = tools.plan_drone_leg("KOC", "TVM")
    assert not far["feasible"] and "reserve" in far["reason"]
    assert "error" in tools.plan_drone_leg("XXX", "EKM")


# ------------------------------------------------------------------ hybrid legs

def cut_off_alp():
    for other in ("KLM", "KTM", "KOC"):
        tools.toggle_closure("ALP", other)


def test_hybrid_truck_to_dry_perimeter_then_drone():
    cut_off_alp()
    tools.STATE.stock["S5"]["water"] = 0  # force a supplier that is not already at the perimeter
    r = req("water", 5, "ALP")
    o = r["orders"][0]
    assert o["mode"] == "hybrid" and r["unmet"] == 0
    modes = [leg["mode"] for leg in o["legs"]]
    assert "truck" in modes and modes[-1] == "drone"
    last = o["legs"][-1]
    assert last["from"] == "KTM" and last["to"] == "ALP" and 20 < last["km"] < 25 and last["note"]
    assert o["path"][-1] == "ALP" and o["path"][-2] == "KTM"
    assert round(sum(leg["km"] for leg in o["legs"]), 1) == o["km"]
    assert "then drone" in o["explain"]["chosen"]
    assert any("closed road" in x["reason"] for x in o["explain"]["rejected"])
    assert c.get("/api/state").json()["nodes"]["ALP"]["cut_off"]


def test_hybrid_is_capped_by_drone_payload_and_reports_shortfall():
    cut_off_alp()
    tools.STATE.stock["S5"]["water"] = 0
    r = req("water", 100, "ALP")
    assert sum(o["quantity"] for o in r["orders"]) == 5 * len(r["orders"]) and r["unmet"] > 0
    assert len(r["orders"]) <= 4  # one sortie per drone, then the fleet is out
    needs = c.get("/api/state").json()["needs"]
    assert [(n["node"], n["item"], n["short_units"]) for n in needs] == [("ALP", "water", r["unmet"])]
    assert needs[0]["reason"] and r["unmet_units"] == r["unmet"] and r["unmet_reason"] == needs[0]["reason"]


def test_plan_route_returns_hybrid_for_cut_off_town():
    cut_off_alp()
    r = tools.plan_route("KOC", "ALP")
    assert r["mode"] == "hybrid" and r["path"][-2:] == ["KTM", "ALP"] and r["legs"][-1]["mode"] == "drone"
    assert tools.plan_route("KOC", "EKM")["mode"] == "truck"


def test_dry_perimeter_must_not_be_flooded():
    cut_off_alp()
    tools.STATE.stock["S5"]["water"] = 0
    tools.set_override("KTM", "high")  # the only perimeter node within drone range is now wet
    r = req("water", 5, "ALP")
    assert r["unmet"] == 5 and r["orders"][0]["status"] == "held"


def test_nothing_works_is_held_with_reason_and_critical_alert():
    for pair in [("KTM", "IDK"), ("PTA", "IDK"), ("EKM", "IDK")]:
        tools.toggle_closure(*pair)
    r = req("water", 100, "IDK")
    o = r["orders"][0]
    assert o["status"] == "held" and "cut off" in o["hold_reason"] and o["legs"] == [] and o["vehicle"] is None
    assert o["explain"]["chosen"].startswith("Held")
    assert alerts()[0]["severity"] == "critical" and alerts()[0]["order_id"] == o["id"]
    assert tools.STATE.stock["S1"]["water"] == 4000  # nothing left the warehouse
    assert any("Held" in e["message"] for e in r["events"])


def test_held_when_no_stock_anywhere():
    for s in tools.STATE.stock.values():
        s["fuel"] = 0
    o = req("fuel", 10, "KOC")["orders"][0]
    assert o["status"] == "held" and o["hold_reason"] == "no supplier stock"


# ------------------------------------------------------------------ explainability

def test_explain_names_closed_road_and_alternative_supplier():
    tools.STATE.stock["S5"]["water"] = 0  # the Kottayam depot is out, so Kochi supplies and its direct road is closed
    tools.toggle_closure("EKM", "IDK")
    o = req("water", 10, "IDK")["orders"][0]
    assert o["explain"]["chosen"].startswith("Truck") and "KTM" in o["explain"]["chosen"]
    reasons = " | ".join(r["reason"] for r in o["explain"]["rejected"])
    assert "closed road EKM-IDK" in reasons and len(o["explain"]["rejected"]) <= 2


def test_explain_reports_missing_stock():
    tools.STATE.stock["S1"]["water"] = 0
    o = req("water", 10, "KOC")["orders"][0]
    assert any(r["reason"] == "no supplier stock" for r in o["explain"]["rejected"])


def test_explain_for_urgency_three_mentions_drone_policy():
    o = req("medicine", 10, "EKM", urgency=3)["orders"][0]
    assert any("urgency 3" in r["reason"] for r in o["explain"]["rejected"])


# ------------------------------------------------------------------ autonomous re-plan

def test_closure_reroutes_in_transit_order_and_raises_alert():
    o = req("water", 300, "IDK")["orders"][0]
    old = o["path"]
    tools.toggle_closure(old[-2], old[-1])
    new = next(x for x in c.get("/api/state").json()["orders"] if x["id"] == o["id"])
    assert new["status"] == "en_route" and new["path"] != old and new["eta_hours"] > 0
    a = alerts()[0]
    assert a["severity"] == "warn" and a["order_id"] == o["id"] and "rerouted" in a["title"] and "closed road" in a["detail"]
    assert new["explain"]["rejected"][0]["route"].startswith("Previous plan")
    assert set(a) >= {"id", "severity", "title", "detail", "at"}


def test_unaffected_orders_are_left_alone():
    o = req("water", 300, "IDK")["orders"][0]
    tools.toggle_closure("TVM", "KLM")
    assert not alerts() and c.get("/api/state").json()["orders"][-1]["path"] == o["path"]


def test_halted_then_resumed_when_conditions_clear():
    o = req("water", 300, "IDK")["orders"][0]
    for pair in [("KTM", "IDK"), ("PTA", "IDK"), ("EKM", "IDK")]:
        tools.toggle_closure(*pair)
    s = c.get("/api/state").json()
    cur = next(x for x in s["orders"] if x["id"] == o["id"])
    assert cur["status"] == "at_risk" and "eta_remaining_s" not in cur and cur["hold_reason"]
    assert s["alerts"][0]["severity"] == "critical" and s["vehicles"][o["vehicle"]]["status"] == "idle"
    n = len(alerts())
    tools.set_wind(3)  # unrelated change: still blocked, must not spam a second critical alert
    assert len(alerts()) == n
    tools.clear_hazards()
    cur = next(x for x in c.get("/api/state").json()["orders"] if x["id"] == o["id"])
    assert cur["status"] == "en_route" and "hold_reason" not in cur and "eta_remaining_s" in cur
    assert "resumed" in alerts()[0]["title"]


def test_drone_order_swaps_to_truck_when_wind_rises():
    o = req("medicine", 10, "EKM", urgency=5)["orders"][0]
    assert o["mode"] == "drone"
    tools.set_wind(60)
    cur = next(x for x in c.get("/api/state").json()["orders"] if x["id"] == o["id"])
    assert cur["mode"] == "truck" and cur["status"] == "en_route" and cur["vehicle"].startswith("V")
    assert "drone swap" in alerts()[0]["title"] and "ceiling" in alerts()[0]["detail"]
    assert tools.STATE.drones[o["vehicle"]]["status"] == "idle"  # drone released


def test_cut_off_drone_order_halts_in_gale_and_resumes_when_it_drops():
    cut_off_alp()
    o = req("medicine", 10, "ALP")["orders"][0]
    assert o["mode"] == "drone"
    tools.set_wind(70)
    cur = next(x for x in c.get("/api/state").json()["orders"] if x["id"] == o["id"])
    assert cur["status"] == "at_risk" and alerts()[0]["severity"] == "critical"
    tools.set_wind(None)
    cur = next(x for x in c.get("/api/state").json()["orders"] if x["id"] == o["id"])
    assert cur["status"] == "en_route" and cur["mode"] == "drone"


def test_large_load_cannot_swap_to_drone():
    cut_off_alp()
    o = tools.dispatch_delivery("S1", "water", 300, "ALP")  # hybrid caps at 5 units, so ships 5
    assert o["quantity"] == 5 and o["mode"] == "hybrid"
    tools.STATE.orders[-1]["quantity"] = 300  # simulate a bigger load already on the truck
    tools.set_wind(70)
    assert tools.STATE.orders[-1]["status"] == "at_risk"
    assert "exceeds the drone payload" in tools.STATE.orders[-1]["hold_reason"] or "ceiling" in tools.STATE.orders[-1]["hold_reason"]


def test_alerts_are_newest_first_and_bounded():
    for i in range(40):
        tools.set_wind(10 + (i % 2))
        tools.apply_scenario("live")
    a = alerts()
    assert len(a) == tools.MAX_ALERTS and int(a[0]["id"][4:]) > int(a[-1]["id"][4:])


def test_delivered_orders_are_not_replanned(monkeypatch):
    t = [0.0]
    monkeypatch.setattr(tools, "now", lambda: t[0])
    o = tools.dispatch_delivery("S1", "water", 10, "EKM")
    t[0] += 1000
    tools.toggle_closure("KOC", "EKM")
    assert tools.get_order(o["id"])["status"] == "delivered" and not tools.STATE.alerts


def test_live_weather_change_triggers_replan(monkeypatch):
    from conftest import REAL_REFRESH
    o = tools.dispatch_delivery("S1", "water", 300, "IDK")
    mid = o["path"][1:-1]
    assert mid, "route should transit at least one town"
    rows = [{"current": {"precipitation": 9.0 if n == mid[0] else 0.0, "wind_speed_10m": 3.0, "wind_direction_10m": 90.0}} for n in tools.NODES]
    monkeypatch.setattr(tools, "refresh_weather", REAL_REFRESH)
    monkeypatch.setattr(tools.httpx, "get", lambda *a, **k: SimpleNamespace(raise_for_status=lambda: None, json=lambda: rows))
    assert tools.refresh_weather(force=True) == "open-meteo"
    assert tools.STATE.weather["KOC"]["wind_dir"] == 90.0
    assert tools.STATE.alerts and "severe" in tools.STATE.alerts[0]["detail"]


# ------------------------------------------------------------------ weather and wind

def test_open_meteo_request_asks_for_wind_direction(monkeypatch):
    seen = {}

    def fake_get(url, params, timeout):
        seen.update(params)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"current": {"precipitation": 0, "wind_speed_10m": 4}})

    monkeypatch.setattr(tools.httpx, "get", fake_get)
    monkeypatch.setattr(tools, "NODES", {"KOC": tools.NODES["KOC"]})
    out = tools._fetch_weather()  # single-object response, missing direction defaults to 0
    assert "wind_direction_10m" in seen["current"] and out["KOC"]["wind_dir"] == 0.0


def test_wind_sources_and_precedence():
    for n in tools.NODES:
        tools.STATE.weather[n].update(wind_kmh=10.0, wind_dir=270.0)
    assert tools.wind_summary() == {"kmh": 10.0, "dir_deg": 270, "source": "live"}
    tools.apply_scenario("cyclone_winds")
    assert tools.wind_summary() == {"kmh": 58.0, "dir_deg": 270, "source": "scenario"}
    tools.set_wind(20, 90)
    assert tools.wind_summary() == {"kmh": 20.0, "dir_deg": 90, "source": "override"}
    assert c.get("/api/state").json()["nodes"]["KOC"]["wind_kmh"] == 20.0
    tools.set_wind(None)
    assert tools.wind_summary()["source"] == "scenario"
    tools.set_wind(33)  # keeps the current direction when none is given
    assert tools.wind_summary()["dir_deg"] == 270


def test_wind_endpoint_validation_and_clear():
    assert c.post("/api/wind", json={"kmh": 30, "dir_deg": 45}).json() == {"ok": True, "wind": {"kmh": 30.0, "dir_deg": 45, "source": "override"}}
    assert c.post("/api/wind", json={"kmh": None}).json()["wind"]["source"] == "live"
    for bad in ({"kmh": 121}, {"kmh": -1}, {}, {"kmh": "fast"}, {"kmh": 5, "dir_deg": 361}):
        assert c.post("/api/wind", json=bad).status_code == 422


# ------------------------------------------------------------------ scenarios

def test_scenarios_listing():
    r = c.get("/api/scenarios").json()["scenarios"]
    assert [s["name"] for s in r] == ["live", "monsoon_surge", "cyclone_winds", "landslide_cutoff", "triage_crunch"]
    assert all(s["title"] and s["description"] and s["watch"] for s in r)


@pytest.mark.parametrize("name", ["monsoon_surge", "cyclone_winds", "landslide_cutoff", "triage_crunch"])
def test_each_scenario_sets_hazards_and_wind(name):
    r = c.post("/api/scenario", json={"name": name}).json()
    s = c.get("/api/state").json()
    assert r["ok"] and r["scenario"]["name"] == name and s["scenario"]["name"] == name
    assert s["wind"]["source"] == "scenario" and any(e["closed"] for e in s["edges"]) and s["alerts"][0]["title"].startswith("Scenario")


def test_live_scenario_clears_everything_and_restores_stock():
    c.post("/api/scenario", json={"name": "triage_crunch"})
    assert tools.STATE.stock["S1"]["water"] == 600
    c.post("/api/scenario", json={"name": "live"})
    s = c.get("/api/state").json()
    assert not any(e["closed"] for e in s["edges"]) and s["wind"]["source"] == "live" and s["suppliers"]["S1"]["stock"]["water"] == 4000
    assert not any(n["overridden"] for n in s["nodes"].values())


def test_cyclone_grounds_drones_and_landslide_cuts_alappuzha():
    c.post("/api/scenario", json={"name": "cyclone_winds"})
    assert req("medicine", 10, "EKM", urgency=5)["orders"][0]["mode"] == "truck"
    c.post("/api/scenario", json={"name": "landslide_cutoff"})
    assert c.get("/api/state").json()["nodes"]["ALP"]["cut_off"]
    assert req("medicine", 10, "ALP")["orders"][0]["mode"] in ("drone", "hybrid")


def test_triage_crunch_returns_prefilled_valid_requests():
    r = c.post("/api/scenario", json={"name": "triage_crunch"}).json()
    assert 1 <= len(r["requests"]) <= 12
    assert c.post("/api/triage", json={"requests": r["requests"]}).status_code == 200
    assert "requests" not in c.post("/api/scenario", json={"name": "live"}).json()


def test_scenario_validation_and_replan_of_in_transit_orders():
    assert c.post("/api/scenario", json={"name": "nope"}).status_code == 422
    assert c.post("/api/scenario", json={}).status_code == 422
    req("water", 300, "ALP")  # in transit when the monsoon hits
    c.post("/api/scenario", json={"name": "monsoon_surge"})
    assert any(a["order_id"] for a in alerts() if "order_id" in a) or tools.STATE.orders[0]["status"] in ("en_route", "at_risk")


# ------------------------------------------------------------------ trace

def test_request_returns_trace_and_orders():
    r = req("water", 100, "IDK")
    assert [t["agent"] for t in r["trace"]] == ["Hazard Monitor", "Supplier Agent", "Route Agent", "Dispatch Agent"]
    for t in r["trace"]:
        assert t["status"] == "ok" and t["mode"] == "fallback" and t["latency_ms"] >= 0 and t["tool"]
    assert len(r["orders"]) == 1 and r["orders"][0]["id"] == "ORD-001" and r["orders"][0]["urgency"] == 3


def test_swarm_trace_is_gemini_mode_with_tokens(monkeypatch):
    from app import agents

    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")

    async def fake(item, qty, dest):
        t = agents.run_ctx.get()["trace"]
        assert agents.run_ctx.get()["urgency"] == 4
        t.add("route_agent", "plan_route", 12, "ok", "gemini", 100, 20)
        tools.dispatch_delivery("S1", item, qty, dest)
        return [{"agent": "dispatch_agent", "message": "ok"}]

    monkeypatch.setattr(agents, "run_swarm", fake)
    r = req("water", 100, "KOC", urgency=4)
    assert r["mode"] == "adk-swarm"
    row = r["trace"][0]
    assert row["mode"] == "gemini" and row["tokens_in"] == 100 and row["tokens_out"] == 20 and row["status"] == "ok"


def test_swarm_failure_trace_records_error_then_fallback(monkeypatch):
    from app import agents

    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")

    async def boom(*a):
        raise RuntimeError("quota")

    monkeypatch.setattr(agents, "run_swarm", boom)
    r = req("water", 100, "KOC")
    assert r["trace"][0] == {"agent": "Swarm", "tool": "run_swarm", "latency_ms": 0, "status": "error", "mode": "gemini", "calls": 1}
    assert any(t["mode"] == "fallback" for t in r["trace"])


def test_run_swarm_collects_events_trace_and_tokens(monkeypatch):
    from app import agents

    class Part(SimpleNamespace):
        function_call = None
        function_response = None
        text = None

    def ev(author, parts, final=False, usage=None):
        return SimpleNamespace(author=author, content=SimpleNamespace(parts=parts), is_final_response=lambda: final, usage_metadata=usage)

    usage = SimpleNamespace(prompt_token_count=50, candidates_token_count=7)
    script = [
        ev("supplier_agent", [Part(function_call=SimpleNamespace(name="find_supply"))], usage=usage),
        ev("supplier_agent", [Part(function_response=SimpleNamespace(name="find_supply"))]),
        ev("supplier_agent", [Part(text=" two suppliers ")], final=True, usage=usage),
        SimpleNamespace(author="x", content=None, is_final_response=lambda: False, usage_metadata=None),
    ]

    class Runner:
        def __init__(self, **k):
            self.session_service = SimpleNamespace(create_session=self._cs)

        async def _cs(self, **k):
            return SimpleNamespace(id="s1")

        async def run_async(self, **k):
            assert "urgency=5" in k["new_message"].parts[0].text
            for e in script:
                yield e

    monkeypatch.setattr(agents, "InMemoryRunner", Runner)
    trace = main.Trace()
    agents.run_ctx.set({"trace": trace, "urgency": 5})
    events = asyncio.run(agents.run_swarm("water", 5, "KOC"))
    assert events == [{"agent": "supplier_agent", "message": "called find_supply"}, {"agent": "supplier_agent", "message": "two suppliers"}]
    rows = {r["tool"]: r for r in trace.as_list()}
    assert rows["find_supply"]["tokens_in"] == 50 and rows["summarize"]["tokens_out"] == 7 and rows["summarize"]["mode"] == "gemini"


def test_trace_helpers():
    t = main.Trace()
    with pytest.raises(ValueError):
        t.timed("a", "boom", lambda: (_ for _ in ()).throw(ValueError("x")))
    t.add("a", "tool", 5)
    t.add("a", "tool", 7, tokens_in=0)
    assert t.as_list()[0]["status"] == "error" and t.as_list()[1]["latency_ms"] == 12 and t.as_list()[1]["calls"] == 2
    t.mark("fallback")
    assert {r["status"] for r in t.as_list()} == {"fallback"}


def test_swarm_tools_are_registered():
    from app.agents import build_swarm

    names = {t.__name__ for a in build_swarm().sub_agents for t in a.tools}
    assert {"get_hazard_report", "find_supply", "plan_route", "plan_drone_leg", "dispatch_delivery"} <= names


# ------------------------------------------------------------------ report

def test_report_json_has_incident_record_without_internals():
    cut_off_alp()
    req("medicine", 10, "ALP")
    req("water", 100, "IDK")
    r = c.get("/api/report").json()
    assert {"generated_at", "scenario", "wind", "hazards", "orders", "alerts", "unmet_needs"} <= set(r)
    assert r["orders"][0]["legs"] and r["orders"][0]["explain"]["chosen"] and "_seq" not in json.dumps(r)
    assert r["hazards"]["closed_roads"] == ["ALP-KLM", "ALP-KOC", "ALP-KTM"]
    assert any(h["node"] == "ALP" and h["cut_off"] for h in r["hazards"]["locations"])
    assert r["summary"]["orders"] == 2


def test_report_markdown_is_readable():
    for pair in [("KTM", "IDK"), ("PTA", "IDK"), ("EKM", "IDK")]:
        tools.toggle_closure(*pair)
    req("medicine", 10, "EKM", urgency=5)
    req("water", 100, "IDK")  # held
    r = c.get("/api/report?format=md")
    assert r.headers["content-type"].startswith("text/markdown") and "attachment" not in r.headers.get("content-disposition", "")
    for needle in ("# Relief Swarm incident record", "## Hazards", "## Orders", "## Alerts", "## Unmet needs", "ORD-001", "Reason held",
                   "Leg: drone KOC>EKM", "Why:", "Idukki: 100 units of water", "[critical]", "Closed roads: "):
        assert needle in r.text
    assert c.get("/api/report?format=xml").status_code == 422


def test_report_empty_state_renders():
    md = c.get("/api/report?format=md").text
    assert "- None" in md and "Orders: 0" in md


# ------------------------------------------------------------------ driver brief

def test_brief_english_is_deterministic_and_short():
    o = req("water", 100, "IDK")["orders"][0]
    r = c.get(f"/api/orders/{o['id']}/brief").json()
    assert r["lang_used"] == "en" and o["id"] in r["text"] and "Idukki" in r["text"] and len(r["text"]) <= 320
    assert "Drive" in r["text"]


def test_brief_for_held_and_drone_orders():
    for pair in [("KTM", "IDK"), ("PTA", "IDK"), ("EKM", "IDK")]:
        tools.toggle_closure(*pair)
    held = req("water", 100, "IDK")["orders"][0]
    assert "HOLD" in c.get(f"/api/orders/{held['id']}/brief").json()["text"]
    fly = req("medicine", 10, "EKM", urgency=5)["orders"][0]
    assert "Fly Kochi to Aluva" in c.get(f"/api/orders/{fly['id']}/brief").json()["text"]


def test_brief_translation_with_gemini_and_graceful_fallback(monkeypatch):
    from app import agents

    o = req("water", 100, "IDK")["orders"][0]
    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")

    async def ok(text, lang):
        return f"[{lang}] {text}"

    monkeypatch.setattr(agents, "translate", ok)
    r = c.get(f"/api/orders/{o['id']}/brief?lang=ml").json()
    assert r["lang_used"] == "ml" and r["text"].startswith("[ml]")

    async def boom(text, lang):
        raise RuntimeError("quota secret-key")

    monkeypatch.setattr(agents, "translate", boom)
    r = c.get(f"/api/orders/{o['id']}/brief?lang=hi")
    assert r.json()["lang_used"] == "en" and r.json()["lang"] == "hi" and "secret" not in r.text


def test_brief_without_llm_falls_back_to_english():
    o = req("water", 100, "IDK")["orders"][0]
    assert c.get(f"/api/orders/{o['id']}/brief?lang=ml").json()["lang_used"] == "en"


def test_brief_validation():
    assert c.get("/api/orders/ORD-999/brief").status_code == 404
    assert c.get("/api/orders/nope/brief").status_code == 422
    assert c.get("/api/orders/ORD-001/brief?lang=fr").status_code == 422


def test_translate_uses_genai_client(monkeypatch):
    import google.genai as genai

    from app import agents

    class Models:
        async def generate_content(self, model, config, contents):
            assert "Malayalam" in contents and model.startswith("gemini-")
            return SimpleNamespace(text="  ഹലോ  ")

    monkeypatch.setattr(genai, "Client", lambda: SimpleNamespace(aio=SimpleNamespace(models=Models())))
    assert asyncio.run(agents.translate("hello", "ml")) == "ഹലോ"

    class Empty:
        async def generate_content(self, **k):
            return SimpleNamespace(text="")

    monkeypatch.setattr(genai, "Client", lambda: SimpleNamespace(aio=SimpleNamespace(models=Empty())))
    with pytest.raises(RuntimeError):
        asyncio.run(agents.translate("hello", "hi"))


# ------------------------------------------------------------------ health, limits, hardening

def test_health_endpoints_unlimited_and_hardened():
    for path in ("/api/health", "/healthz"):
        r = c.get(path)
        assert r.json() == {"ok": True} and r.headers["x-content-type-options"] == "nosniff" and r.headers["x-request-id"]
    assert all(c.get("/api/health").status_code == 200 for _ in range(100))


@pytest.mark.parametrize("path,body", [("/api/scenario", {"name": "live"}), ("/api/wind", {"kmh": 5})])
def test_new_mutating_endpoints_are_rate_limited(path, body):
    codes = [c.post(path, json=body).status_code for _ in range(main.MUTATIONS_PER_MIN + 1)]
    assert codes[:-1] == [200] * main.MUTATIONS_PER_MIN and codes[-1] == 429


def test_triage_has_the_tighter_limit():
    body = {"requests": [{"destination": "KOC", "item": "water", "quantity": 1, "urgency": 1}]}
    codes = [c.post("/api/triage", json=body).status_code for _ in range(main.REQUESTS_PER_MIN + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}


def test_new_posts_enforce_body_cap_and_audit(caplog):
    big = json.dumps({"requests": [], "pad": "x" * 3000})
    for path in ("/api/triage", "/api/scenario", "/api/wind"):
        assert c.post(path, content=big, headers={"content-type": "application/json"}).status_code == 413
    main.audit_log.propagate = True
    try:
        import logging
        with caplog.at_level(logging.INFO, logger="relief.audit"):
            c.post("/api/scenario", json={"name": "live"})
            c.post("/api/wind", json={"kmh": 12})
            c.post("/api/request", json={"item": "water", "quantity": 5, "destination": "KOC", "urgency": 2})
    finally:
        main.audit_log.propagate = False
    lines = list({x["request_id"]: x for x in (json.loads(r.getMessage()) for r in caplog.records if r.name == "relief.audit")}.values())
    assert [x["action"] for x in lines] == ["scenario", "wind", "request"] and lines[2]["args"]["urgency"] == 2


def test_request_urgency_validation():
    for u in (0, 6, "high"):
        assert c.post("/api/request", json={"item": "water", "quantity": 1, "destination": "KOC", "urgency": u}).status_code == 422
    assert c.post("/api/request", json={"item": "water", "quantity": 1, "destination": "KOC"}).status_code == 200  # optional


# ------------------------------------------------------------------ simulated AI (Gemini and Vertex AI unavailable)

def test_no_credentials_runs_simulated_swarm_with_reason():
    r = req("water", 100, "IDK")
    assert r["mode"] == "deterministic" and r["fallback_reason"] == "no Gemini or Vertex AI credentials"
    assert r["events"][0]["agent"] == "System" and "Simulated swarm" in r["events"][0]["message"]
    assert r["unmet"] == 0 and r["orders"]


def test_force_simulated_ai_overrides_credentials(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")
    monkeypatch.setenv("FORCE_SIMULATED_AI", "1")
    assert c.get("/api/state").json()["llm"] is False
    r = req("water", 100, "IDK")
    assert r["mode"] == "deterministic" and r["fallback_reason"] == "FORCE_SIMULATED_AI is set"


def test_vertex_outage_and_timeout_degrade_with_reasons(monkeypatch):
    from app import agents

    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "TRUE")

    async def down(*a):
        raise RuntimeError("503 UNAVAILABLE vertex secret-token")

    monkeypatch.setattr(agents, "run_swarm", down)
    r = c.post("/api/request", json={"item": "water", "quantity": 100, "destination": "IDK"})
    assert r.json()["fallback_reason"] == "model call failed" and r.json()["unmet"] == 0 and "secret" not in r.text

    async def slow(*a):
        raise TimeoutError

    monkeypatch.setattr(agents, "run_swarm", slow)
    assert req("water", 10, "KOC")["fallback_reason"] == "model call timed out"


def test_budget_exhaustion_is_reported(monkeypatch):
    import time

    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")
    main._llm_calls.extend([time.time()] * main.LLM_PER_MINUTE)
    assert req("water", 10, "KOC")["fallback_reason"] == "model budget for this minute is used up"


def test_successful_swarm_has_no_fallback_reason(monkeypatch):
    from app import agents

    monkeypatch.setenv("GOOGLE_API_KEY", "test-not-real")

    async def ok(item, qty, dest):
        tools.dispatch_delivery("S1", item, qty, dest)
        return []

    monkeypatch.setattr(agents, "run_swarm", ok)
    assert req("water", 10, "KOC")["fallback_reason"] is None
