"""Deterministic relief planner: the offline fallback and the safety net behind the LLM swarm."""
from . import tools
from .trace import Trace


def _t(trace: Trace | None, agent: str, tool: str, fn, *args, **kwargs):
    return trace.timed(agent, tool, fn, *args, **kwargs) if trace else fn(*args, **kwargs)


def fulfill(item: str, quantity: int, destination: str, events: list[dict], agent: str = "Dispatch Agent",
            trace: Trace | None = None, urgency: int = 3, prefer_drone: bool = True) -> int:
    """Dispatch until `quantity` is covered or no supply/vehicle/route remains. Returns units still unmet."""
    left = quantity
    for _ in range(20):  # hard bound: one order per vehicle at most
        if left <= 0:
            break
        found = _t(trace, "Supplier Agent", "find_supply", tools.find_supply, item, left, destination)
        if found.get("error") or not found.get("allocations"):
            events.append({"agent": "Supplier Agent", "message": found.get("error", "No supplier can reach the destination.")})
            break
        events.append({"agent": "Supplier Agent", "message": f"Found {len(found['allocations'])} supplier(s) for {left} {item}."})
        progressed = False
        for a in found["allocations"]:
            leg = _t(trace, "Route Agent", "plan_route", tools.plan_route, a["node"], destination)
            if "path" in leg:
                events.append({"agent": "Route Agent", "message": f"{' > '.join(leg['path'])}, {leg['km']} km ({leg['mode']})"})
            order = _t(trace, agent, "dispatch_delivery", tools.dispatch_delivery, a["supplier_id"], item,
                       a["quantity"], destination, urgency, prefer_drone)
            if "error" in order:
                events.append({"agent": agent, "message": f"{a['supplier']}: {order['error']}"})
                continue
            progressed = True
            left -= order["quantity"]
            events.append({"agent": agent, "message": f"{order['id']}: {order['quantity']} {item} via {order['vehicle']} "
                           f"along {' > '.join(order['path'])} ({order['km']} km, ETA {order['eta_hours']} h, {order['mode']})."})
            if left <= 0:
                break
        if not progressed:
            break
    return max(left, 0)


def plan_relief(item: str, quantity: int, destination: str, trace: Trace | None = None, urgency: int = 3) -> dict:
    """Hazard summary plus fulfillment; returns {mode, events, unmet}."""
    events: list[dict] = []
    report = _t(trace, "Hazard Monitor", "get_hazard_report", tools.get_hazard_report)
    hot = [f"{v['name']} ({v['risk']})" for v in report["locations"].values() if v["risk"] in ("high", "severe")]
    events.append({"agent": "Hazard Monitor", "message": "Affected areas: " + (", ".join(hot) or "none") +
                   f"; closed roads: {', '.join(report['closed_roads']) or 'none'}; wind {report['wind']['kmh']} km/h."})
    unmet = fulfill(item, quantity, destination, events, trace=trace, urgency=urgency)
    return {"mode": "deterministic", "events": events, "unmet": unmet}
