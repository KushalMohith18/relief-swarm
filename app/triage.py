"""Triage under scarcity.

Two resources, two algorithms (both deterministic):
* Drone sortie: exact 0/1 knapsack (dynamic programming) per idle drone over two limits, payload (5 kg) and
  battery above the 20% reserve. Value = urgency, so the sortie carries the most urgent set that physically fits.
  Drones are solved one after another; each sortie is exact, the split across drones is greedy.
* Trucks: greedy by urgency (highest first, input order breaks ties). Exact optimisation is unnecessary because a
  truck carries 400 to 1500 units, so vehicle capacity is rarely binding; stock is, and serving in urgency order is
  the policy an incident commander expects and can audit.
"""
from . import planner, tools
from .data import DRONE_PAYLOAD_KG, DRONE_RESERVE_PCT, KG_PER_UNIT, SUPPLIERS
from .trace import Trace

MAX_REQUESTS = 12


def knapsack(items: list[tuple[int, int, int]], cap_w: int, cap_e: int) -> list[int]:
    """Exact 0/1 knapsack with two capacities. items = [(value, weight, energy)]; returns chosen indices.
    Every item adds +1 to its value so that, at equal urgency, carrying more items wins."""
    n = len(items)
    best = [[[0] * (cap_e + 1) for _ in range(cap_w + 1)] for _ in range(n + 1)]
    for i, (val, w, e) in enumerate(items, 1):
        prev, cur = best[i - 1], best[i]
        for cw in range(cap_w + 1):
            for ce in range(cap_e + 1):
                cur[cw][ce] = prev[cw][ce]
                if w <= cw and e <= ce:
                    cand = prev[cw - w][ce - e] + val + 1
                    if cand > cur[cw][ce]:
                        cur[cw][ce] = cand
    chosen, cw, ce = [], cap_w, cap_e
    for i in range(n, 0, -1):
        if best[i][cw][ce] != best[i - 1][cw][ce]:
            chosen.append(i - 1)
            cw -= items[i - 1][1]
            ce -= items[i - 1][2]
    return sorted(chosen)


def _drone_candidate(r: dict) -> dict | None:
    """Supplier whose drone plan (direct or via a perimeter node) can carry the whole request, else None."""
    kg = r["quantity"] * KG_PER_UNIT[r["item"]]
    if kg > DRONE_PAYLOAD_KG:
        return None
    best = None
    for sid, (_, node, _) in SUPPLIERS.items():
        if tools.STATE.stock[sid].get(r["item"], 0) < r["quantity"]:
            continue
        plan = tools._plan(node, r["destination"], r["item"], r["quantity"], r["urgency"])
        if plan["mode"] in ("drone", "hybrid") and (best is None or plan["sortie"]["used_pct"] < best["energy"]):
            best = {"supplier_id": sid, "energy": plan["sortie"]["used_pct"], "kg": kg}
    return best


def _assign_drones(requests: list[dict], ranked: list[int], cands: dict) -> dict[int, tuple[str, str]]:
    """Solve one exact knapsack per idle drone; returns request index -> (drone_id, mission token)."""
    pool = [i for i in ranked if cands[i]]
    chosen: dict[int, tuple[str, str]] = {}
    for did, d in tools._idle_drones():
        if not pool:
            break
        items = [(requests[i]["urgency"] * 100, round(cands[i]["kg"] * 10), round(cands[i]["energy"] * 10)) for i in pool]
        usable = max(int((d["battery_pct"] - DRONE_RESERVE_PCT) * 10), 0)
        picked = knapsack(items, round(DRONE_PAYLOAD_KG * 10), usable)
        for k in picked:
            chosen[pool[k]] = (did, f"sortie-{did}")
        pool = [i for k, i in enumerate(pool) if k not in picked]
    return chosen


def _reason(r: dict, orders: list[dict], unmet: int) -> str:
    if not orders:
        return tools.diagnose_unmet(r["item"], r["destination"], r["urgency"])
    first = orders[0]
    how = {"truck": f"truck {first['vehicle']}", "hybrid": f"truck {first['vehicle']} plus drone",
           "drone": f"drone {first['vehicle']}"}.get(first["mode"], first["mode"])
    got = sum(o["quantity"] for o in orders)
    if unmet:
        return f"partial: {got} of {r['quantity']} units by {how}; {tools.diagnose_unmet(r['item'], r['destination'], r['urgency'])}"
    return f"served by {how}, ETA {max(o['eta_hours'] for o in orders)} h"


def run(requests: list[dict], trace: Trace | None = None) -> list[dict]:
    """Rank, allocate and dispatch up to 12 requests. Returns decisions in rank order."""
    trace = trace or Trace()
    with tools.LOCK:
        tools._settle()
        ranked = sorted(range(len(requests)), key=lambda i: (-requests[i]["urgency"], i))
        cands = trace.timed("Triage Agent", "drone_candidates", lambda: {i: _drone_candidate(requests[i]) for i in ranked})
        chosen = trace.timed("Triage Agent", "knapsack_drone_sortie", _assign_drones, requests, ranked, cands)
        outcome: dict[int, tuple[list[dict], int]] = {}
        for i in ranked:  # drone sorties first so trucks cannot grab the reserved drones
            if i in chosen:
                did, mission = chosen[i]
                r = requests[i]
                o = tools.dispatch_delivery(cands[i]["supplier_id"], r["item"], r["quantity"], r["destination"],
                                            r["urgency"], True, mission, did)
                if "error" not in o:
                    outcome[i] = ([o], max(r["quantity"] - o["quantity"], 0))
        for i in ranked:
            if i in outcome:
                continue
            r = requests[i]
            seq = tools.order_seq()
            unmet = trace.timed("Triage Agent", "greedy_trucks", planner.fulfill, r["item"], r["quantity"],
                                r["destination"], [], "Triage Agent", None, r["urgency"], False)
            outcome[i] = (tools.orders_since(seq), unmet)
        decisions = []
        for i in ranked:
            r, (orders, unmet) = requests[i], outcome[i]
            served = bool(orders)
            tools.set_need(r["destination"], r["item"], unmet)
            decisions.append({**r, "served": served, "deferred": unmet > 0, "reason": _reason(r, orders, unmet),
                              "served_units": sum(o["quantity"] for o in orders),
                              **({"order_id": orders[0]["id"], "order_ids": [o["id"] for o in orders]} if served else {})})
        return decisions
