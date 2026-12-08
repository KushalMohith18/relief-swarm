"""Triage: exact drone knapsack, greedy-by-urgency trucks, ranking, reasons, validation."""
from fastapi.testclient import TestClient

from app import main, tools, triage

c = TestClient(main.app)


def R(destination, item, quantity, urgency):
    return {"destination": destination, "item": item, "quantity": quantity, "urgency": urgency}


def run(*reqs):
    r = c.post("/api/triage", json={"requests": list(reqs)})
    assert r.status_code == 200, r.text
    return r.json()


def ground_all_but_one_drone(keep="D1"):
    for k, d in tools.STATE.drones.items():
        if k != keep:
            d["status"] = "charging"
            d["_charged_at"] = 1e18


# ------------------------------------------------------------------ knapsack

def test_knapsack_is_exact_not_greedy():
    # classic: greedy by value density takes item 0, optimum is items 1 and 2
    items = [(60, 10, 0), (100, 20, 0), (120, 30, 0)]
    assert triage.knapsack(items, 50, 0) == [1, 2]


def test_knapsack_respects_both_limits():
    # weights fit (4 + 4 <= 10) but energy does not (60 + 60 > 100): only one item may ride
    assert len(triage.knapsack([(500, 4, 60), (400, 4, 60)], 10, 100)) == 1
    assert triage.knapsack([(500, 4, 60), (400, 4, 60)], 10, 100) == [0]  # the more urgent one
    assert triage.knapsack([(500, 4, 40), (400, 4, 40)], 10, 100) == [0, 1]


def test_knapsack_edge_cases():
    assert triage.knapsack([], 50, 800) == []
    assert triage.knapsack([(100, 60, 1)], 50, 800) == []   # too heavy
    assert triage.knapsack([(100, 1, 900)], 50, 800) == []  # too much battery


def test_knapsack_prefers_more_items_at_equal_value():
    # 300 (+1) alone versus 100 + 200 (+2) together: equal value, so the pair with more items wins
    assert triage.knapsack([(300, 5, 1), (100, 2, 1), (200, 3, 1)], 5, 10) == [1, 2]


# ------------------------------------------------------------------ ranking and scarce stock

def test_decisions_are_ranked_by_urgency_then_input_order():
    out = run(R("KOC", "water", 5, 2), R("KTM", "food", 5, 5), R("TCR", "water", 5, 2), R("PLK", "fuel", 5, 4))
    ds = out["decisions"]
    assert [d["urgency"] for d in ds] == [5, 4, 2, 2]
    assert [d["destination"] for d in ds[2:]] == ["KOC", "TCR"]  # stable for equal urgency
    assert out["mode"] == "deterministic" and all(d["served"] and not d["deferred"] for d in ds)
    assert all({"destination", "item", "quantity", "urgency", "served", "deferred", "reason", "order_id"} <= set(d) for d in ds)


def test_scarce_stock_goes_to_the_most_urgent():
    for sid, s in tools.STATE.stock.items():
        s["medicine"] = 60 if sid == "S5" else 0
    out = run(R("KTM", "medicine", 40, 2), R("KTM", "medicine", 40, 5))
    high, low = out["decisions"]
    assert high["urgency"] == 5 and high["served"] and not high["deferred"] and high["served_units"] == 40
    assert low["served"] and low["deferred"] and low["served_units"] == 20 and low["reason"].startswith("partial: 20 of 40")
    assert tools.STATE.stock["S5"]["medicine"] == 0
    assert any(n["node"] == "KTM" and n["item"] == "medicine" and n["short_units"] == 20 and n["reason"]
               for n in c.get("/api/state").json()["needs"])


def test_fully_deferred_request_has_reason_and_no_order():
    for s in tools.STATE.stock.values():
        s["fuel"] = 0
    d = run(R("KOC", "fuel", 10, 3))["decisions"][0]
    assert not d["served"] and d["deferred"] and d["reason"] == "no supplier stock" and "order_id" not in d


def test_unreachable_town_is_deferred_with_cut_off_reason():
    for pair in [("KTM", "IDK"), ("PTA", "IDK"), ("EKM", "IDK")]:
        tools.toggle_closure(*pair)
    d = run(R("IDK", "water", 100, 5))["decisions"][0]
    assert d["deferred"] and not d["served"] and "cut off" in d["reason"]


def test_fleet_exhaustion_defers_lowest_urgency_with_reason():
    reqs = [R("IDK", "water", 10, 1 + i % 5) for i in range(12)]  # 12 requests, 8 vehicles on long trips
    ds = run(*reqs)["decisions"]
    served = [d for d in ds if d["served"]]
    assert len(served) == 8 and all(d["urgency"] >= 2 for d in served)
    lost = [d for d in ds if not d["served"]]
    assert max(d["urgency"] for d in lost) <= min(d["urgency"] for d in served)
    assert all("no idle vehicle left" in d["reason"] for d in lost)


# ------------------------------------------------------------------ drone sortie

def test_drone_sortie_takes_the_most_urgent_load_that_fits():
    ground_all_but_one_drone()
    # 4 kg + 3 kg do not fit one 5 kg drone: the urgency 5 load flies, the other drives
    ds = run(R("EKM", "medicine", 30, 4), R("EKM", "medicine", 40, 5))["decisions"]
    assert ds[0]["urgency"] == 5 and "drone D1" in ds[0]["reason"]
    assert "truck" in ds[1]["reason"] and ds[1]["served"]


def test_battery_limits_how_many_loads_share_a_sortie():
    ground_all_but_one_drone()
    ds = run(R("EKM", "medicine", 20, 5), R("EKM", "medicine", 20, 4))["decisions"]
    assert "drone" in ds[0]["reason"] and "truck" in ds[1]["reason"]  # 2 x ~60% battery cannot fit above the reserve


def test_tailwind_lets_two_drops_share_one_sortie():
    ground_all_but_one_drone()
    tools.set_wind(40, 204)  # tailwind on Kochi to Aluva: ~36% battery per drop
    out = run(R("EKM", "medicine", 20, 5), R("EKM", "medicine", 20, 4))
    assert all("drone D1" in d["reason"] for d in out["decisions"])
    assert 20 <= tools.STATE.drones["D1"]["battery_pct"] < 40
    assert tools.STATE.drones["D1"]["status"] == "flying"


def test_cut_off_town_is_served_by_drone_in_triage():
    for other in ("KLM", "KTM", "KOC"):
        tools.toggle_closure("ALP", other)
    d = run(R("ALP", "medicine", 10, 3))["decisions"][0]
    assert d["served"] and "drone" in d["reason"]


def test_gale_removes_drone_candidates():
    tools.set_wind(60)
    d = run(R("EKM", "medicine", 10, 5))["decisions"][0]
    assert "truck" in d["reason"]


def test_trace_names_the_algorithms():
    out = run(R("EKM", "medicine", 10, 5), R("KOC", "water", 5, 1))
    tools_used = {t["tool"] for t in out["trace"]}
    assert {"drone_candidates", "knapsack_drone_sortie", "greedy_trucks"} <= tools_used
    assert all(t["agent"] == "Triage Agent" and t["mode"] == "fallback" for t in out["trace"])


# ------------------------------------------------------------------ validation

def test_triage_validation():
    ok = R("KOC", "water", 5, 3)
    for body in ({"requests": []}, {"requests": [ok] * 13}, {"requests": [{**ok, "urgency": 0}]}, {"requests": [{**ok, "urgency": 6}]},
                 {"requests": [{**ok, "item": "gold"}]}, {"requests": [{**ok, "destination": "XXX"}]}, {"requests": [{**ok, "quantity": 0}]},
                 {"requests": [{**ok, "quantity": 5001}]}, {}, {"requests": [{"item": "water"}]}):
        assert c.post("/api/triage", json=body).status_code == 422, body


def test_twelve_requests_fit_the_body_cap():
    assert c.post("/api/triage", json={"requests": [R("KOC", "water", 5, 3)] * 12}).status_code == 200
