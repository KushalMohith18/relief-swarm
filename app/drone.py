"""Drone physics. Pure functions, no state, no I/O.

Energy model: the motor draws constant power, so energy per km scales with 1 / ground speed.
Flying into a headwind h (km/h) cuts ground speed to V - h and raises battery use by V / (V - h);
a tailwind lowers it. Planning always keeps DRONE_RESERVE_PCT of the battery untouched."""
import math
from typing import Any

from .data import (
    DRONE_PAYLOAD_KG,
    DRONE_RANGE_KM,
    DRONE_RESERVE_PCT,
    DRONE_SPEED_KMH,
    DRONE_WIND_CEILING_KMH,
)

EARTH_KM = 6371.0
MIN_GROUND_SPEED = 10.0  # below this the drone makes no useful progress


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(a))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial compass bearing from point 1 to point 2, degrees clockwise from north."""
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360


def headwind_kmh(wind_kmh: float, wind_from_deg: float, bearing: float) -> float:
    """Wind component against the direction of travel (negative = tailwind). Wind direction is where it blows FROM."""
    return wind_kmh * math.cos(math.radians(wind_from_deg - bearing))


def blend_wind(w1: tuple[float, float], w2: tuple[float, float]) -> tuple[float, float]:
    """Vector-average two (speed, from_deg) winds."""
    u = v = 0.0
    for kmh, deg in (w1, w2):
        u += -kmh * math.sin(math.radians(deg))
        v += -kmh * math.cos(math.radians(deg))
    u, v = u / 2, v / 2
    return math.hypot(u, v), math.degrees(math.atan2(-u, -v)) % 360


def sortie(km: float, bearing: float, wind: tuple[float, float], peak_wind_kmh: float | None = None,
           battery_pct: float = 100.0, payload_kg: float = 0.0) -> dict:
    """Evaluate a one-way drone leg. Returns ok, reason (when not ok), km, eta_h, used_pct, battery_after_pct, headwind_kmh."""
    w_kmh, w_from = wind
    peak = w_kmh if peak_wind_kmh is None else peak_wind_kmh
    head = headwind_kmh(w_kmh, w_from, bearing)
    out: dict[str, Any] = {"ok": False, "reason": None, "km": round(km, 1), "eta_h": 0.0, "used_pct": 0.0,
           "battery_after_pct": round(battery_pct, 1), "headwind_kmh": round(head, 1), "wind_kmh": round(peak, 1)}
    if payload_kg > DRONE_PAYLOAD_KG + 1e-9:
        out["reason"] = f"payload {payload_kg:g} kg over the {DRONE_PAYLOAD_KG:g} kg drone limit"
        return out
    if peak > DRONE_WIND_CEILING_KMH:
        out["reason"] = f"wind {peak:.0f} km/h over drone ceiling ({DRONE_WIND_CEILING_KMH:g} km/h)"
        return out
    ground = DRONE_SPEED_KMH - head
    if ground < MIN_GROUND_SPEED:
        out["reason"] = f"headwind {head:.0f} km/h leaves no ground speed"
        return out
    used = km / DRONE_RANGE_KM * 100.0 * (DRONE_SPEED_KMH / ground)
    after = battery_pct - used
    out.update(used_pct=round(used, 1), battery_after_pct=round(after, 1), eta_h=round(km / ground, 2))
    if after < DRONE_RESERVE_PCT:
        usable = max(battery_pct - DRONE_RESERVE_PCT, 0.0)
        out["reason"] = (f"{km:.0f} km needs {used:.1f}% battery but only {usable:.1f}% is usable "
                         f"above the {DRONE_RESERVE_PCT:g}% reserve (headwind {head:+.0f} km/h)")
        return out
    out["ok"] = True
    return out
