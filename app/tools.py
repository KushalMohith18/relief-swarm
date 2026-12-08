"""Deterministic tools shared by the ADK agents and the offline fallback planner.
State is in-memory and process-local. shortcut: single Cloud Run instance only; use Firestore to scale out."""
import logging
import math
import os
import secrets
import threading
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from .data import (
    DRONE_CHARGE_HOURS,
    DRONE_PAYLOAD_KG,
    DRONE_RANGE_KM,
    DRONES,
    EDGES,
    ITEMS,
    KG_PER_UNIT,
    NODES,
    RISK_LEVELS,
    RISK_PENALTY,
    SPEED_KMH,
    SUPPLIERS,
    VEHICLES,
)
from .drone import bearing_deg, blend_wind, haversine_km, sortie
from .routing import shortest_path
from .scenarios import SCENARIOS

log = logging.getLogger("relief.tools")

LOCK = threading.RLock()
_FETCH = threading.Lock()  # serialises Open-Meteo calls so the network is never hit while holding LOCK
WEATHER_TTL = 600  # seconds; keeps us far inside Open-Meteo's free limits
WEATHER_RETRY = 60  # seconds before retrying after a failed fetch
SIM_SECONDS_PER_HOUR = float(os.getenv("SIM_SECONDS_PER_HOUR", "30"))  # 1 simulated hour = N real seconds
MAX_ORDERS = 200  # bounded history; ids keep counting past this
MAX_ALERTS = 30
EDGE_KM = {frozenset((a, b)): km for a, b, km in EDGES}
SUPPLIER_NODES = sorted({v[1] for v in SUPPLIERS.values()})
DRONE_PREFERRED_URGENCY = 4  # urgency at or above which a small order flies instead of driving

_route_cache: dict[tuple[str, str], tuple | None] = {}


def now() -> float:
    """Wall clock; a single seam so tests can fast-forward the simulation."""
    return time.time()


def _iso() -> str:
    return datetime.fromtimestamp(now(), UTC).isoformat(timespec="seconds")


def _seed_stock(scale: float = 1.0) -> dict:
    return {k: {i: int(q * scale) for i, q in v[2].items()} for k, v in SUPPLIERS.items()}


class State:
    """Process-local mutable world state. Always access under LOCK."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.weather: dict[str, dict] = {}
        self.weather_at, self.weather_source = 0.0, "none"
        self.weather_stale = False  # True while the last Open-Meteo fetch failed (last-good data still in use)
        self.overrides: dict[str, str] = {}
        self.closed: set[frozenset] = set()
        self.orders: list[dict[str, Any]] = []
        self.trace_history: list[dict[str, Any]] = []  # newest first, bounded by TRACE_HISTORY_MAX
        self.order_seq = 0
        self.stock = _seed_stock()
        self.vehicles: dict[str, dict[str, Any]] = {k: {"type": v[0], "node": v[1], "cap": v[2], "status": "idle"} for k, v in VEHICLES.items()}
        self.drones: dict[str, dict[str, Any]] = {k: {"name": v[0], "base": v[1], "status": "idle", "battery_pct": 100.0,
                           "payload_kg": DRONE_PAYLOAD_KG, "range_km": DRONE_RANGE_KM} for k, v in DRONES.items()}
        self.scenario = "live"
        self.scenario_wind: tuple[float, float] | None = None
        self.wind_override: tuple[float, float] | None = None
        self.alerts: list[dict] = []
        self.alert_seq = 0
        self.needs: dict[tuple[str, str], int] = {}
        self.need_reasons: dict[tuple[str, str], str] = {}
        _route_cache.clear()


STATE = State()


# ---------------------------------------------------------------- weather

def _risk_from_weather(precip_mm: float, wind_kmh: float) -> str:
    if precip_mm >= 7.5 or wind_kmh >= 70:
        return "severe"
    if precip_mm >= 2.5 or wind_kmh >= 50:
        return "high"
    if precip_mm >= 0.5 or wind_kmh >= 30:
        return "moderate"
    return "low"


def _fetch_weather() -> dict[str, dict]:
    """One Open-Meteo call for all nodes. Raises on any network or schema problem."""
    ids = list(NODES)
    r = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": ",".join(str(NODES[i][1]) for i in ids),
            "longitude": ",".join(str(NODES[i][2]) for i in ids),
            "current": "precipitation,wind_speed_10m,wind_direction_10m",
        },
        timeout=3.0,
    )
    r.raise_for_status()
    rows = r.json()
    rows = rows if isinstance(rows, list) else [rows]
    out = {}
    for i, row in zip(ids, rows, strict=True):
        cur = row["current"]
        p, w = float(cur["precipitation"]), float(cur["wind_speed_10m"])
        out[i] = {"precip_mm": p, "wind_kmh": w, "wind_dir": float(cur.get("wind_direction_10m", 0.0)),
                  "risk": _risk_from_weather(p, w)}
    return out


def _weather_fresh() -> bool:
    with LOCK:
        return bool(STATE.weather) and now() - STATE.weather_at < WEATHER_TTL


def refresh_weather(force: bool = False) -> str:
    """Refresh live weather (10-minute cache). Never raises; on failure keeps stale data or assumes low risk."""
    if not force and _weather_fresh():
        return STATE.weather_source
    with _FETCH:  # network I/O happens outside LOCK so reads/dispatches never wait on it
        if not force and _weather_fresh():
            return STATE.weather_source
        try:
            fetched, source, stamp = _fetch_weather(), "open-meteo", now()
        except Exception as exc:  # network or schema failure must never take the system down
            log.warning("weather fetch failed: %s", type(exc).__name__)
            fetched, source, stamp = None, "unavailable (assuming low risk)", now() - WEATHER_TTL + WEATHER_RETRY
        with LOCK:
            if fetched is not None:
                STATE.weather = fetched
            elif STATE.weather_source.startswith("open-meteo"):
                source = "open-meteo (stale)"  # keep last-good data, flagged
            elif not STATE.weather:
                STATE.weather = {i: {"precip_mm": 0.0, "wind_kmh": 0.0, "wind_dir": 0.0, "risk": "low"} for i in NODES}
            STATE.weather_source, STATE.weather_at = source, stamp
            STATE.weather_stale = fetched is None
            _route_cache.clear()
            if fetched is not None:
                _replan("live weather update")
            return source


def _risk(node: str) -> str:
    base = STATE.weather.get(node, {}).get("risk", "low")
    over = STATE.overrides.get(node, "low")
    return max(base, over, key=RISK_LEVELS.index)


def _wind_at(node: str) -> tuple[float, float]:
    """Effective (km/h, from-degrees) at a node: operator override, then scenario, then live."""
    if STATE.wind_override:
        return STATE.wind_override
    if STATE.scenario_wind:
        return STATE.scenario_wind
    w = STATE.weather.get(node, {})
    return float(w.get("wind_kmh", 0.0)), float(w.get("wind_dir", 0.0))


def wind_summary() -> dict:
    """Headline wind for the dashboard."""
    with LOCK:
        if STATE.wind_override:
            return {"kmh": round(STATE.wind_override[0], 1), "dir_deg": round(STATE.wind_override[1]) % 360, "source": "override"}
        if STATE.scenario_wind:
            return {"kmh": round(STATE.scenario_wind[0], 1), "dir_deg": round(STATE.scenario_wind[1]) % 360, "source": "scenario"}
        rows = [_wind_at(n) for n in NODES]
        u = sum(-k * math.sin(math.radians(d)) for k, d in rows) / len(rows)
        v = sum(-k * math.cos(math.radians(d)) for k, d in rows) / len(rows)
        speed = math.hypot(u, v)
        deg = round(math.degrees(math.atan2(-u, -v)) % 360) % 360 if speed >= 0.05 else 0  # calm: direction is meaningless
        return {"kmh": round(speed, 1), "dir_deg": deg, "source": "live"}


# ---------------------------------------------------------------- routing and drone planning

def _route(a: str, b: str) -> tuple | None:
    """Safe route (path, km, cost); cached until weather, hazards or closures change."""
    key = (a, b)
    if key not in _route_cache:
        risks = {n: _risk(n) for n in NODES}
        _route_cache[key] = shortest_path(
            EDGES, a, b, frozenset(STATE.closed),
            frozenset(n for n, r in risks.items() if r == "severe"),
            {n: RISK_PENALTY[r] for n, r in risks.items()},
        )
    return _route_cache[key]


def _cut_off(node: str) -> bool:
    """True when no supplier depot can reach `node` by truck."""
    return node not in SUPPLIER_NODES and not any(_route(s, node) for s in SUPPLIER_NODES)


def _leg_sortie(a: str, b: str, battery_pct: float = 100.0, payload_kg: float = 0.0) -> dict:
    """Drone physics for the straight line a -> b under the current effective wind."""
    la, lo, lb, lp = NODES[a][1], NODES[a][2], NODES[b][1], NODES[b][2]
    wa, wb = _wind_at(a), _wind_at(b)
    s = sortie(haversine_km(la, lo, lb, lp), bearing_deg(la, lo, lb, lp), blend_wind(wa, wb),
               max(wa[0], wb[0]), battery_pct, payload_kg)
    s.update({"from": a, "to": b})
    return s


def _idle_drones() -> list[tuple[str, dict]]:
    return sorted(((k, d) for k, d in STATE.drones.items() if d["status"] == "idle"),
                  key=lambda kd: (-kd[1]["battery_pct"], kd[0]))


def _best_drone(a: str, b: str, payload_kg: float = 0.0) -> tuple[str | None, dict]:
    """First idle drone (fullest battery first) that can fly a -> b, else (None, failing sortie)."""
    idle = _idle_drones()
    if not idle:
        return None, {"ok": False, "reason": "no idle drone", "km": 0.0}
    first = None
    for did, d in idle:
        s = _leg_sortie(a, b, d["battery_pct"], payload_kg)
        if s["ok"]:
            return did, s
        first = first or s
    return None, first or {"ok": False, "reason": "no idle drone", "km": 0.0}


def _hybrid(sup: str, dest: str) -> dict:
    """Truck from `sup` to the nearest dry perimeter node, then a drone straight to `dest`.
    Returns a plan dict, or {"reason": ...} when no truck+drone combination works."""
    best, why = None, None
    for p in NODES:
        if p == dest or (p != sup and _risk(p) in ("high", "severe")):
            continue
        route = _route(sup, p)
        if not route:
            continue
        did, s = _best_drone(p, dest)
        if did is None:
            if why is None or s["km"] < why[0]:
                why = (s["km"], s["reason"])
            continue
        key = (s["km"], route[2])  # nearest to the cut-off town first, then cheapest truck leg
        if best is None or key < best[0]:
            best = (key, p, route, did, s)
    if best is None:
        return {"reason": why[1] if why else "no dry perimeter node is reachable by truck"}
    _, p, route, did, s = best
    return {"mode": "drone" if p == sup else "hybrid", "perimeter": p, "truck": route, "drone_id": did, "sortie": s}


def _units_cap(item: str) -> int:
    return int(round(DRONE_PAYLOAD_KG / KG_PER_UNIT[item], 6))  # floor; rounding absorbs float noise (5 / 0.1)


def _plan(sup: str, dest: str, item: str, qty: int, urgency: int = 3, prefer_drone: bool = True) -> dict:
    """Choose truck, hybrid (truck + drone) or drone for sup -> dest. Result has mode (None if impossible),
    reason, drone_note (why a drone was not used) and cap (max units a drone can carry)."""
    kg, cap = KG_PER_UNIT[item], _units_cap(item)
    truck = _route(sup, dest)
    drone_note = None
    if sup != dest:
        fits = qty * kg <= DRONE_PAYLOAD_KG + 1e-9
        did, s = _best_drone(sup, dest)
        if truck and prefer_drone and urgency >= DRONE_PREFERRED_URGENCY and fits and did:
            return {"mode": "drone", "perimeter": sup, "truck": (_route(sup, sup)), "drone_id": did, "sortie": s,
                    "cap": cap, "drone_note": None}
        if not fits:
            drone_note = f"payload {qty * kg:g} kg over the {DRONE_PAYLOAD_KG:g} kg drone limit"
        elif not did:
            drone_note = s["reason"]
        else:
            drone_note = f"truck preferred (urgency {urgency}, drone reserved for 4 and 5)"
    if truck:
        return {"mode": "truck", "truck": truck, "cap": None, "drone_note": drone_note}
    h = _hybrid(sup, dest)
    if "reason" in h:
        return {"mode": None, "reason": h["reason"], "drone_note": h["reason"]}
    return {**h, "cap": cap, "drone_note": None}


def _hops(path: list[str], note: str = "") -> list[dict]:
    legs = []
    for a, b in zip(path, path[1:], strict=False):
        km = EDGE_KM[frozenset((a, b))]
        legs.append({"mode": "truck", "from": a, "to": b, "km": km, "eta_h": round(km / SPEED_KMH, 2), "note": note})
    return legs


def _build(plan: dict, dest: str, pos_path: list[str] | None = None) -> dict:
    """Legs, path, km and ETA for a chosen plan (pos_path = vehicle positioning to the supplier)."""
    legs = _hops(pos_path, "positioning to supplier") if pos_path else []
    tpath = plan["truck"][0]
    legs += _hops(tpath)
    truck_km = sum(leg["km"] for leg in legs)
    drone_h = 0.0
    if plan["mode"] in ("hybrid", "drone"):
        s = plan["sortie"]
        legs.append({"mode": "drone", "from": plan["perimeter"], "to": dest, "km": s["km"], "eta_h": s["eta_h"],
                     "note": f"drone, wind {s['wind_kmh']:.0f} km/h, headwind {s['headwind_kmh']:+.0f} km/h, "
                             f"battery {s['battery_after_pct'] + s['used_pct']:.0f}% to {s['battery_after_pct']:.0f}%"})
        drone_h = s["eta_h"]
    path = tpath + [dest] if plan["mode"] in ("hybrid", "drone") else list(tpath)
    km = round(truck_km + sum(leg["km"] for leg in legs if leg["mode"] == "drone"), 1)
    return {"path": path, "legs": legs, "km": km if km != int(km) else int(km),
            "eta_hours": round(truck_km / SPEED_KMH + drone_h, 1), "truck_h": truck_km / SPEED_KMH}


def _name(n: str) -> str:
    return NODES[n][0]


def _why_blocked(path: list[str]) -> str | None:
    """Why a path is unusable right now (closed road or severe node), or None if it is open."""
    for a, b in zip(path, path[1:], strict=False):
        if frozenset((a, b)) in STATE.closed:
            return f"closed road {a}-{b}"
    for n in path[1:-1]:
        if _risk(n) == "severe":
            return f"severe flood risk at {_name(n)}"
    return None


def _explain(plan: dict, sup: str, dest: str, item: str, sup_id: str) -> dict:
    """Chosen route plus up to two rejected alternatives with plain reasons."""
    mode, tpath = plan["mode"], plan["truck"][0]
    if mode == "truck":
        chosen = f"Truck {' > '.join(tpath)}, {plan['truck'][1]} km"
    elif mode == "drone":
        chosen = f"Drone {sup} > {dest}, {plan['sortie']['km']:.0f} km"
    else:
        chosen = (f"Truck {' > '.join(tpath)} then drone {plan['perimeter']} > {dest}, "
                  f"{plan['sortie']['km']:.0f} km by air")
    rejected = []
    plain = shortest_path(EDGES, sup, dest)
    if plain and (mode != "truck" or plain[0] != tpath):
        why = _why_blocked(plain[0])
        if why or mode == "truck":
            rejected.append({"route": f"Truck {' > '.join(plain[0])}", "reason": why or "costlier once flood-risk penalties are applied"})
    if mode == "truck" and plan.get("drone_note"):
        rejected.append({"route": f"Drone {sup} > {dest}", "reason": plan["drone_note"]})
    elif mode == "drone" and not rejected:
        rejected.append({"route": f"Truck {sup} > {dest}", "reason": "slower than flying for a small urgent load"})
    # nearest supplier by plain distance that was not used
    others = sorted((shortest_path(EDGES, v[1], dest)[1], k) for k, v in SUPPLIERS.items()
                    if k != sup_id and shortest_path(EDGES, v[1], dest))
    mine = shortest_path(EDGES, sup, dest)
    if others and mine and others[0][0] < mine[1]:
        sid = others[0][1]
        reason = "no supplier stock" if STATE.stock[sid].get(item, 0) <= 0 else "costlier once hazards are applied"
        rejected.append({"route": f"Supplier {SUPPLIERS[sid][0]}", "reason": reason})
    return {"chosen": chosen, "rejected": rejected[:2]}


# ---------------------------------------------------------------- alerts and needs

def _alert(severity: str, title: str, detail: str, order_id: str | None = None) -> None:
    STATE.alert_seq += 1
    a = {"id": f"ALT-{STATE.alert_seq:03d}", "severity": severity, "title": title, "detail": detail, "at": _iso()}
    if order_id:
        a["order_id"] = order_id
    STATE.alerts.insert(0, a)
    del STATE.alerts[MAX_ALERTS:]


def set_need(node: str, item: str, short_units: int, reason: str | None = None) -> None:
    """Record (or clear, when 0) the unmet demand for an item at a node, with the reason when known."""
    with LOCK:
        if short_units > 0:
            STATE.needs[(node, item)] = short_units
            STATE.need_reasons[(node, item)] = reason or "capacity or stock limited right now"
        else:
            STATE.needs.pop((node, item), None)
            STATE.need_reasons.pop((node, item), None)


# ---------------------------------------------------------------- lazy clock, snapshot

def _settle() -> None:
    """Advance the lazy simulation clock: vehicles, drones and orders (call under LOCK)."""
    t = now()
    for v in STATE.vehicles.values():
        if v["status"] == "en_route" and v["_arrives_at"] <= t:
            v["status"] = "idle"
            del v["_arrives_at"]
    for d in STATE.drones.values():
        if d["status"] == "flying" and d["_arrives_at"] <= t:
            d["status"] = "charging"
        if d["status"] == "charging" and d["_charged_at"] <= t:
            d.update(status="idle", battery_pct=100.0)
            d.pop("_arrives_at", None)
            d.pop("_charged_at", None)
            d.pop("_mission", None)
    for o in STATE.orders:
        if o["status"] == "en_route" and o["_arrives_at"] <= t:
            o["status"] = "delivered"


def _public(d: dict) -> dict:
    """Copy of a vehicle/order/drone without internals, plus remaining trip seconds when in transit."""
    out = {k: v for k, v in d.items() if not k.startswith("_")}
    if "_arrives_at" in d and d.get("status") in ("en_route", "delivered", "flying"):
        out["eta_remaining_s"] = max(round(d["_arrives_at"] - now(), 1), 0.0)
    return out


TRACE_HISTORY_MAX = 10


def record_run(source: str, mode: str, summary: str, trace: list[dict], events: list[dict] | None = None,
               fallback_reason: str | None = None) -> None:
    """Keep the most recent run traces server side so the Swarm trace survives a page refresh."""
    with LOCK:
        entry: dict[str, Any] = {"run_id": f"RUN-{secrets.token_hex(4)}", "source": source,
                                 "at": datetime.now(UTC).isoformat(timespec="seconds"), "mode": mode,
                                 "summary": summary, "trace": list(trace), "events": list(events or [])}
        if fallback_reason:
            entry["fallback_reason"] = fallback_reason
        STATE.trace_history.insert(0, entry)
        del STATE.trace_history[TRACE_HISTORY_MAX:]


def snapshot() -> dict:
    """Cheap consistent view for /api/state (no recomputation beyond the lazy clock)."""
    with LOCK:
        _settle()
        s = STATE
        return {
            "nodes": {k: {**s.weather.get(k, {}), "id": k, "name": v[0], "lat": v[1], "lon": v[2], "risk": _risk(k),
                          "rain_mm": s.weather.get(k, {}).get("precip_mm", 0.0), "wind_kmh": round(_wind_at(k)[0], 1),
                          "overridden": k in s.overrides, "cut_off": _cut_off(k)} for k, v in NODES.items()},
            "edges": [{"a": a, "b": b, "km": km, "closed": frozenset((a, b)) in s.closed} for a, b, km in EDGES],
            "suppliers": {k: {"name": v[0], "node": v[1], "stock": dict(s.stock[k])} for k, v in SUPPLIERS.items()},
            "vehicles": {k: _public(v) for k, v in s.vehicles.items()},
            "orders": [_public(o) for o in s.orders[-20:]],
            "weather_source": s.weather_source,
            "weather_stale": s.weather_stale,
            "wind": wind_summary(),
            "scenario": {"name": s.scenario, "title": SCENARIOS[s.scenario]["title"]},
            "drones": [{"id": k, **_public(d)} for k, d in s.drones.items()],
            "alerts": list(s.alerts),
            "needs": [{"node": n, "item": i, "short_units": q, "reason": s.need_reasons.get((n, i), "")}
                      for (n, i), q in sorted(s.needs.items())],
            "trace_history": [dict(t) for t in s.trace_history[:TRACE_HISTORY_MAX]],
            "sim_speed": {"sim_seconds_per_hour": SIM_SECONDS_PER_HOUR, "note": "1 simulated hour = this many real seconds"},
        }


def order_seq() -> int:
    """Number of orders ever created; pair with delivered_since()."""
    with LOCK:
        return STATE.order_seq


def delivered_since(seq: int, item: str, destination: str) -> int:
    """Units of `item` ordered to `destination` by orders created after `seq` (held orders move nothing)."""
    with LOCK:
        return sum(o["quantity"] for o in STATE.orders
                   if o["_seq"] > seq and o["item"] == item and o["destination"] == destination and o["status"] != "held")


def orders_since(seq: int) -> list[dict]:
    """Public copies of orders created after `seq`."""
    with LOCK:
        _settle()
        return [_public(o) for o in STATE.orders if o["_seq"] > seq]


def get_order(order_id: str) -> dict | None:
    with LOCK:
        _settle()
        return next((_public(o) for o in STATE.orders if o["id"] == order_id), None)


def _bad(item: str | None = None, node: str | None = None):
    if item is not None and item not in ITEMS:
        return {"error": f"unknown item '{item}'; valid: {list(ITEMS)}"}
    if node is not None and node not in NODES:
        return {"error": f"unknown location '{node}'; valid: {list(NODES)}"}
    return None


# ---------------------------------------------------------------- agent-facing tools

def get_hazard_report() -> dict:
    """Current weather risk per location, closed roads and wind. Call first to see affected areas."""
    source = refresh_weather()
    with LOCK:
        return {
            "weather_source": source,
            "locations": {n: {**STATE.weather.get(n, {}), "name": NODES[n][0], "risk": _risk(n),
                              "wind_kmh": round(_wind_at(n)[0], 1)} for n in NODES},
            "closed_roads": sorted("-".join(sorted(c)) for c in STATE.closed),
            "wind": wind_summary(),
        }


def find_supply(item: str, quantity: int, destination: str) -> dict:
    """Find regional suppliers holding `item`, nearest (by safe route) to `destination`, covering `quantity`.
    Each allocation has a mode: truck, hybrid (truck to a dry node then drone) or drone; drone modes are
    capped by the 5 kg payload."""
    with LOCK:
        if (e := _bad(item, destination)) or quantity <= 0:
            return e or {"error": "quantity must be positive"}
        _settle()
        options = []
        for sid, (name, node, _) in SUPPLIERS.items():
            have = STATE.stock[sid].get(item, 0)
            if have <= 0:
                continue
            plan = _plan(node, destination, item, quantity, prefer_drone=False)
            if plan["mode"] == "truck":
                options.append((plan["truck"][2], sid, name, node, have, plan["truck"][1], "truck", None))
            elif plan["mode"]:
                cost = plan["truck"][2] + plan["sortie"]["km"] * 3
                options.append((cost, sid, name, node, have, plan["truck"][1] + plan["sortie"]["km"], plan["mode"], plan["cap"]))
        left, allocations = quantity, []
        for _, sid, name, node, have, km, mode, cap in sorted(options):
            take = min(left, have, cap or left)
            if take > 0:
                allocations.append({"supplier_id": sid, "supplier": name, "node": node, "quantity": take,
                                    "route_km": round(km, 1), "mode": mode})
                left -= take
        return {"item": item, "destination": destination, "allocations": allocations, "unfulfilled": left}


def plan_route(origin: str, destination: str) -> dict:
    """Safest route between two locations avoiding severe-weather areas and closed roads. If the destination
    is cut off by road, returns a hybrid plan (truck to a dry node, drone for the rest) when one is feasible."""
    with LOCK:
        if e := _bad(node=origin) or _bad(node=destination):
            return e
        _settle()
        route = _route(origin, destination)
        if route:
            path, km, _ = route
            return {"path": path, "km": km, "eta_hours": round(km / SPEED_KMH, 1), "mode": "truck",
                    "risk_on_path": {n: _risk(n) for n in path}}
        h = _hybrid(origin, destination)
        if "reason" in h:
            return {"error": f"no safe route available ({h['reason']})"}
        b = _build(h, destination)
        return {"path": b["path"], "km": b["km"], "eta_hours": b["eta_hours"], "mode": h["mode"], "legs": b["legs"],
                "risk_on_path": {n: _risk(n) for n in b["path"]}}


def plan_drone_leg(origin: str, destination: str) -> dict:
    """Check whether an idle drone can fly straight from origin to destination right now (range, 20% battery
    reserve, headwind and the 45 km/h wind ceiling)."""
    with LOCK:
        if e := _bad(node=origin) or _bad(node=destination):
            return e
        _settle()
        did, s = _best_drone(origin, destination)
        return {"feasible": did is not None, "drone_id": did, "km": s["km"], "eta_hours": s.get("eta_h", 0.0),
                "battery_used_pct": s.get("used_pct", 0.0), "headwind_kmh": s.get("headwind_kmh", 0.0),
                "wind_kmh": s.get("wind_kmh", 0.0), "reason": None if did else s["reason"]}


def diagnose_unmet(item: str, destination: str, urgency: int = 3) -> str:
    """Plain-language reason a request cannot be (fully) served right now."""
    with LOCK:
        _settle()
        stocked = [(sid, v[1]) for sid, v in SUPPLIERS.items() if STATE.stock[sid].get(item, 0) > 0]
        if not stocked:
            return "no supplier stock"
        plans = [_plan(node, destination, item, 1, urgency, prefer_drone=False) for _, node in stocked]
        ok = [p for p in plans if p["mode"]]
        if not ok:
            why = plans[0].get("reason") or "no route"
            return f"destination cut off for trucks and the drone cannot cover it: {why}"
        if not any(v["status"] == "idle" for v in STATE.vehicles.values()):
            return "no idle vehicle left after higher-urgency requests"
        return "stock used up by higher-urgency requests"


def _pick_vehicle(sup_node: str):
    cands = []
    for vid, v in STATE.vehicles.items():
        leg1 = _route(v["node"], sup_node) if v["status"] == "idle" else None
        if leg1:
            cands.append((leg1[2], vid, leg1))
    return min(cands) if cands else None


def _use_drone(did: str, sortie_: dict, arrives_at: float, mission: str | None) -> None:
    d = STATE.drones[did]
    d.update(status="flying", battery_pct=round(max(sortie_["battery_after_pct"], 0.0), 1),
             _arrives_at=max(arrives_at, d.get("_arrives_at", 0.0)),
             _charged_at=max(arrives_at, d.get("_arrives_at", 0.0)) + DRONE_CHARGE_HOURS * SIM_SECONDS_PER_HOUR)
    if mission:
        d["_mission"] = mission


def _release_drone(did: str | None) -> None:
    if did and did in STATE.drones:
        d = STATE.drones[did]
        d.update(status="idle", battery_pct=100.0)
        for k in ("_arrives_at", "_charged_at", "_mission"):
            d.pop(k, None)


def dispatch_delivery(supplier_id: str, item: str, quantity: int, destination: str, urgency: int = 3,
                      prefer_drone: bool = True, mission: str | None = None, drone_id: str | None = None) -> dict:
    """Create a delivery order. Trucks carry up to their capacity; small urgent loads (urgency 4+, within 5 kg)
    may fly; a cut-off destination gets a truck to a dry perimeter node plus a drone for the rest."""
    with LOCK:
        if (e := _bad(item, destination)) or supplier_id not in SUPPLIERS or quantity <= 0:
            return e or {"error": "invalid supplier or quantity"}
        urgency = min(max(int(urgency), 1), 5)
        _settle()
        sup_node = SUPPLIERS[supplier_id][1]
        qty = min(quantity, STATE.stock[supplier_id].get(item, 0))
        if qty <= 0:
            return {"error": "supplier out of stock"}
        plan = _plan(sup_node, destination, item, qty, urgency, prefer_drone)
        if drone_id:  # triage assigned this drop to a specific drone sortie
            d = STATE.drones[drone_id]
            s = _leg_sortie(sup_node, destination, d["battery_pct"])
            same_mission = d["status"] == "flying" and mission is not None and d.get("_mission") == mission
            if not s["ok"] or not (d["status"] == "idle" or same_mission):
                return {"error": "assigned drone cannot take this drop"}
            plan = {"mode": "drone", "perimeter": sup_node, "truck": _route(sup_node, sup_node), "drone_id": drone_id,
                    "sortie": s, "cap": _units_cap(item), "drone_note": None}
        if not plan["mode"]:
            return {"error": f"no idle vehicle or safe route available ({plan['reason']})"}
        shipped = min(qty, plan["cap"] or qty)
        vid, km1_path, v = None, None, None
        if plan["mode"] != "drone":
            pick = _pick_vehicle(sup_node)
            if not pick:
                return {"error": "no idle vehicle or safe route available"}
            _, vid, leg1 = pick
            v = STATE.vehicles[vid]
            shipped = min(shipped, v["cap"])
            km1_path = leg1[0]
        built = _build(plan, destination, km1_path)
        arrives_at = now() + built["eta_hours"] * SIM_SECONDS_PER_HOUR
        STATE.stock[supplier_id][item] -= shipped
        if v is not None:
            v.update(status="en_route", node=plan["perimeter"] if plan["mode"] == "hybrid" else destination,
                     _arrives_at=now() + built["truck_h"] * SIM_SECONDS_PER_HOUR)
        if plan["mode"] in ("drone", "hybrid"):
            _use_drone(plan["drone_id"], plan["sortie"], arrives_at, mission)
        STATE.order_seq += 1
        order = {
            "id": f"ORD-{STATE.order_seq:03d}", "_seq": STATE.order_seq, "_arrives_at": arrives_at, "item": item,
            "quantity": shipped, "supplier": supplier_id, "vehicle": vid or plan["drone_id"],
            "destination": destination, "path": built["path"], "km": built["km"], "eta_hours": built["eta_hours"],
            "remaining": quantity - shipped, "urgency": urgency, "mode": plan["mode"], "legs": built["legs"],
            "status": "en_route", "explain": _explain(plan, sup_node, destination, item, supplier_id),
            "_sup_node": sup_node, "_path": plan["truck"][0], "_perimeter": plan["perimeter"] if plan["mode"] != "truck" else None,
            "_drone": plan["drone_id"] if plan["mode"] != "truck" else None,
            "_batt0": 100.0 if plan["mode"] == "truck" else plan["sortie"]["battery_after_pct"] + plan["sortie"]["used_pct"],
        }
        STATE.orders.append(order)
        del STATE.orders[:-MAX_ORDERS]
        return _public(order)


def record_held(item: str, quantity: int, destination: str, urgency: int, reason: str) -> dict:
    """Record a request that nothing can serve as a `held` order carrying the reason."""
    with LOCK:
        STATE.order_seq += 1
        order = {
            "id": f"ORD-{STATE.order_seq:03d}", "_seq": STATE.order_seq, "item": item, "quantity": quantity,
            "supplier": None, "vehicle": None, "destination": destination, "path": [], "km": 0, "eta_hours": 0,
            "remaining": quantity, "urgency": urgency, "mode": "held", "legs": [], "status": "held",
            "hold_reason": reason, "explain": {"chosen": f"Held: {reason}", "rejected": []},
        }
        STATE.orders.append(order)
        del STATE.orders[:-MAX_ORDERS]
        _alert("critical", f"{order['id']} held", f"{quantity} {item} for {_name(destination)}: {reason}", str(order["id"]))
        return _public(order)


# ---------------------------------------------------------------- autonomous re-plan

def _order_threat(o: dict) -> str | None:
    """Why an in-transit order is no longer safe, or None."""
    path = o["_path"]
    for a, b in zip(path, path[1:], strict=False):
        if frozenset((a, b)) in STATE.closed:
            return f"closed road {a}-{b}"
    for n in path[1:-1]:
        if _risk(n) == "severe":
            return f"severe flood risk at {_name(n)}"
    if o["_drone"]:
        s = _leg_sortie(o["_perimeter"], o["destination"], o["_batt0"])
        if not s["ok"]:
            return s["reason"]
    return None


def _halt(o: dict, threat: str, why: str) -> None:
    """Stop an order with no safe alternative. Alerts once per distinct threat, not on every retry."""
    reason = f"{threat}; {why}"
    first = o.get("_halt_key") != threat
    o["_halt_key"] = threat
    _release_drone(o.get("_drone"))
    v = STATE.vehicles.get(o["vehicle"])
    if v is not None and v["status"] == "en_route":
        v.update(status="idle", node=o["_sup_node"])
        v.pop("_arrives_at", None)
    o.update(status="at_risk", hold_reason=reason, _drone=None, explain={
        "chosen": f"Halted: {reason}", "rejected": o["explain"]["rejected"]})
    o.pop("_arrives_at", None)
    if first:
        _alert("critical", f"{o['id']} halted", f"{reason}. No safe alternative right now; will retry when conditions change.", o["id"])


def _reroute(o: dict, threat: str) -> None:
    resumed = o["status"] == "at_risk"
    o["_threat"] = threat
    if o["status"] == "en_route":
        o["status"] = "at_risk"  # visible while we search for an alternative
    old_drone, old_mode = o.get("_drone"), o["mode"]
    _release_drone(old_drone)
    prefer = o["mode"] == "drone"
    plan = _plan(o["_sup_node"], o["destination"], o["item"], o["quantity"], o["urgency"], prefer)
    if not plan["mode"]:
        return _halt(o, threat, plan["reason"])
    if plan["mode"] != "truck" and o["quantity"] > plan["cap"]:
        return _halt(o, threat, f"load of {o['quantity']} units exceeds the drone payload ({plan['cap']} units)")
    vid = o["vehicle"] if o["vehicle"] in STATE.vehicles else None
    if vid and resumed and STATE.vehicles[vid]["status"] != "idle":
        vid = None  # the halted truck was reassigned meanwhile
    if plan["mode"] != "drone" and vid is None:
        pick = _pick_vehicle(o["_sup_node"])
        if not pick:
            return _halt(o, threat, "no idle truck for the new plan")
        vid = pick[1]
    built = _build(plan, o["destination"])
    arrives_at = now() + built["eta_hours"] * SIM_SECONDS_PER_HOUR
    if plan["mode"] == "drone":
        if vid and o["vehicle"] in STATE.vehicles:
            STATE.vehicles[vid].update(status="idle", node=o["_sup_node"])
            STATE.vehicles[vid].pop("_arrives_at", None)
        vid = plan["drone_id"]
    elif vid is not None:
        STATE.vehicles[vid].update(status="en_route", node=plan["perimeter"] if plan["mode"] == "hybrid" else o["destination"],
                                   _arrives_at=now() + built["truck_h"] * SIM_SECONDS_PER_HOUR)
    if plan["mode"] in ("drone", "hybrid"):
        _use_drone(plan["drone_id"], plan["sortie"], arrives_at, None)
    explain = _explain(plan, o["_sup_node"], o["destination"], o["item"], o["supplier"])
    explain["rejected"].insert(0, {"route": f"Previous plan ({old_mode})", "reason": threat})
    o.update(status="en_route", mode=plan["mode"], vehicle=vid, path=built["path"], legs=built["legs"], km=built["km"],
             eta_hours=built["eta_hours"], _arrives_at=arrives_at, _path=plan["truck"][0], explain={**explain, "rejected": explain["rejected"][:2]},
             _perimeter=plan["perimeter"] if plan["mode"] != "truck" else None,
             _drone=plan["drone_id"] if plan["mode"] != "truck" else None,
             _batt0=100.0 if plan["mode"] == "truck" else plan["sortie"]["battery_after_pct"] + plan["sortie"]["used_pct"],
             replans=o.get("replans", 0) + 1)
    o.pop("hold_reason", None)
    o.pop("_halt_key", None)
    o.pop("_threat", None)
    swapped = plan["mode"] != old_mode and "drone" in (plan["mode"], old_mode)
    title = f"{o['id']} {'resumed' if resumed else 'drone swap' if swapped else 'rerouted'}"
    _alert("warn", title, f"{threat}. Now: {o['explain']['chosen']}, ETA {built['eta_hours']} h.", o["id"])


def _replan(trigger: str) -> None:
    """Re-check every in-transit order against current hazards, closures and wind (call under LOCK)."""
    _settle()
    for o in STATE.orders:
        if o["status"] == "at_risk":
            _reroute(o, o.get("_threat") or trigger)
        elif o["status"] == "en_route" and (threat := _order_threat(o)):
            _reroute(o, threat)


# ---------------------------------------------------------------- operator controls

def set_override(node: str, level: str) -> dict:
    """Demo control: force a risk level at a location (simulates a flood)."""
    with LOCK:
        if (e := _bad(node=node)) or level not in RISK_LEVELS:
            return e or {"error": f"level must be one of {list(RISK_LEVELS)}"}
        STATE.overrides[node] = level
        _route_cache.clear()
        _replan(f"{level} risk at {_name(node)}")
        return {"ok": True}


def toggle_closure(a: str, b: str) -> dict:
    """Demo control: close or reopen the road between two adjacent locations."""
    with LOCK:
        edge = frozenset((a, b))
        if not any(frozenset((x, y)) == edge for x, y, _ in EDGES):
            return {"error": "no direct road between those locations"}
        STATE.closed ^= {edge}
        _route_cache.clear()
        _replan(f"road {a}-{b} {'closed' if edge in STATE.closed else 'reopened'}")
        return {"ok": True, "closed": edge in STATE.closed}


def clear_hazards() -> dict:
    """Demo control: remove simulated hazards and reopen all roads (orders and stock are kept)."""
    with LOCK:
        STATE.overrides.clear()
        STATE.closed.clear()
        _route_cache.clear()
        _replan("hazards cleared")
        return {"ok": True}


def set_wind(kmh: float | None, dir_deg: float | None = None) -> dict:
    """Demo control: override wind everywhere (kmh=None clears the override)."""
    with LOCK:
        if kmh is None:
            STATE.wind_override = None
        else:
            cur_dir = (STATE.wind_override or STATE.scenario_wind or (0.0, wind_summary()["dir_deg"]))[1]
            STATE.wind_override = (float(kmh), float(cur_dir if dir_deg is None else dir_deg) % 360)
        _replan("wind change")
        return {"ok": True, "wind": wind_summary()}


def apply_scenario(name: str) -> dict:
    """Install a drill scenario: hazards, closures, wind and stock level. Orders in transit are re-planned."""
    sc = SCENARIOS[name]
    with LOCK:
        STATE.overrides = dict(sc["overrides"])
        STATE.closed = {frozenset(c) for c in sc["closures"]}
        STATE.scenario, STATE.scenario_wind, STATE.wind_override = name, sc["wind"], None
        STATE.stock = _seed_stock(sc["stock_scale"])
        _route_cache.clear()
        _alert("info", f"Scenario: {sc['title']}", sc["description"])
        _replan(f"scenario {sc['title']}")
        out = {"ok": True, "scenario": {"name": name, "title": sc["title"]}}
        if "requests" in sc:
            out["requests"] = [dict(r) for r in sc["requests"]]
        return out
