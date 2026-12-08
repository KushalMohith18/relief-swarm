"""Pure drone physics: battery reserve, headwind, wind ceiling, payload."""
import pytest

from app import drone, tools
from app.data import DRONE_RESERVE_PCT


def test_haversine_matches_known_distance():
    assert drone.haversine_km(9.9312, 76.2673, 10.1004, 76.3570) == pytest.approx(21.2, abs=0.5)  # Kochi to Aluva
    assert drone.haversine_km(1, 1, 1, 1) == 0


def test_bearing_cardinals():
    assert drone.bearing_deg(0, 0, 1, 0) == pytest.approx(0, abs=1e-6)
    assert drone.bearing_deg(0, 0, 0, 1) == pytest.approx(90, abs=1e-6)
    assert drone.bearing_deg(1, 0, 0, 0) == pytest.approx(180, abs=1e-6)
    assert drone.bearing_deg(0, 1, 0, 0) == pytest.approx(270, abs=1e-6)


def test_headwind_component_sign():
    assert drone.headwind_kmh(20, 0, 0) == pytest.approx(20)      # wind from north, flying north: straight headwind
    assert drone.headwind_kmh(20, 180, 0) == pytest.approx(-20)   # from the south: tailwind
    assert drone.headwind_kmh(20, 90, 0) == pytest.approx(0, abs=1e-9)  # crosswind


def test_blend_wind_identity_and_cancellation():
    kmh, deg = drone.blend_wind((12, 270), (12, 270))
    assert kmh == pytest.approx(12) and deg == pytest.approx(270)
    assert drone.blend_wind((10, 0), (10, 180))[0] == pytest.approx(0, abs=1e-9)


def test_range_with_reserve_at_zero_wind():
    # 35 km range, 20% reserve -> 28 km usable, exactly
    assert drone.sortie(28.0, 0, (0, 0))["ok"]
    r = drone.sortie(28.5, 0, (0, 0))
    assert not r["ok"] and "reserve" in r["reason"] and r["battery_after_pct"] < DRONE_RESERVE_PCT


def test_battery_after_never_planned_below_reserve():
    for km in (5, 15, 27.9):
        s = drone.sortie(km, 0, (0, 0))
        assert s["ok"] and s["battery_after_pct"] >= DRONE_RESERVE_PCT


def test_partial_battery_shrinks_usable_range():
    assert drone.sortie(20, 0, (0, 0), battery_pct=100)["ok"]
    assert not drone.sortie(20, 0, (0, 0), battery_pct=70)["ok"]  # 70 - 57 = 13 < 20


def test_headwind_costs_battery_and_tailwind_saves_it():
    calm = drone.sortie(20, 0, (0, 0))["used_pct"]
    head = drone.sortie(20, 0, (15, 0))["used_pct"]   # wind from the north while flying north
    tail = drone.sortie(20, 0, (15, 180))["used_pct"]
    assert head > calm > tail
    assert head == pytest.approx(20 / 35 * 100 * 60 / 45, abs=0.1)


def test_headwind_can_make_a_calm_weather_leg_infeasible():
    assert drone.sortie(24, 0, (0, 0))["ok"]
    r = drone.sortie(24, 0, (15, 0))
    assert not r["ok"] and "reserve" in r["reason"] and r["headwind_kmh"] == pytest.approx(15, abs=0.1)
    assert drone.sortie(24, 0, (15, 180))["ok"]  # same wind as a tailwind is fine


def test_wind_ceiling_aborts_at_45():
    assert drone.sortie(10, 0, (45, 90))["ok"]  # at the ceiling still flies
    r = drone.sortie(10, 0, (45.1, 90))
    assert not r["ok"] and "ceiling" in r["reason"]
    assert not drone.sortie(10, 0, (10, 90), peak_wind_kmh=60)["ok"]  # gust at one endpoint grounds it


def test_extreme_headwind_gives_no_ground_speed():
    r = drone.sortie(5, 0, (55, 0), peak_wind_kmh=40)
    assert not r["ok"] and "ground speed" in r["reason"]


def test_payload_limit():
    assert drone.sortie(5, 0, (0, 0), payload_kg=5.0)["ok"]
    r = drone.sortie(5, 0, (0, 0), payload_kg=5.5)
    assert not r["ok"] and "payload" in r["reason"]


def test_eta_uses_ground_speed():
    assert drone.sortie(30, 0, (0, 0))["eta_h"] == pytest.approx(0.5)
    assert drone.sortie(12, 0, (10, 0))["eta_h"] == pytest.approx(12 / 50)


def test_node_level_headwind_changes_planning():
    # Kochi to Aluva bears roughly 24 degrees; wind from 24 is a headwind, from 204 a tailwind.
    tools.STATE.wind_override = (30.0, 24.0)
    head = tools._leg_sortie("KOC", "EKM")
    tools.STATE.wind_override = (30.0, 204.0)
    tail = tools._leg_sortie("KOC", "EKM")
    assert head["used_pct"] > tail["used_pct"] and head["headwind_kmh"] > 20 > 0 > tail["headwind_kmh"]
