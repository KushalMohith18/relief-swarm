"""Incident record for auditors: JSON or Markdown. Public simulation data only, no personal data."""
from datetime import UTC, datetime

from . import sitrep, tools
from .data import NODES


def build() -> dict:
    """Snapshot of the incident: scenario, hazards, wind, orders with legs and explain, alerts, unmet needs."""
    with tools.LOCK:
        snap = tools.snapshot()
        orders = [tools._public(o) for o in tools.STATE.orders]
        closed = sorted("-".join(sorted(c)) for c in tools.STATE.closed)
    hazards = [{"node": k, "name": v["name"], "risk": v["risk"], "overridden": v["overridden"], "cut_off": v["cut_off"]}
               for k, v in snap["nodes"].items() if v["risk"] != "low" or v["cut_off"]]
    by_status: dict[str, int] = {}
    for o in orders:
        by_status[o["status"]] = by_status.get(o["status"], 0) + 1
    return {
        "generated_at": datetime.fromtimestamp(tools.now(), UTC).isoformat(timespec="seconds"),
        "scenario": snap["scenario"], "wind": snap["wind"], "weather_source": snap["weather_source"],
        "hazards": {"locations": hazards, "closed_roads": closed},
        "orders": orders, "alerts": snap["alerts"], "unmet_needs": snap["needs"],
        "drones": snap["drones"],
        "summary": {"orders": len(orders), "by_status": by_status,
                    "units_shipped": sum(o["quantity"] for o in orders if o["status"] != "held")},
    }


def _leg(leg: dict) -> str:
    return f"{leg['mode']} {leg['from']}>{leg['to']} {leg['km']} km, {leg['eta_h']} h"


def to_markdown(rep: dict) -> str:
    """Human-readable version of build()."""
    w = rep["wind"]
    out = ["# Relief Swarm incident record", "",
           f"- Generated: {rep['generated_at']}",
           f"- Scenario: {rep['scenario']['title']} (`{rep['scenario']['name']}`)",
           f"- Wind: {w['kmh']} km/h from {w['dir_deg']} degrees ({w['source']})",
           f"- Weather source: {rep['weather_source']}",
           f"- Orders: {rep['summary']['orders']} ({', '.join(f'{k} {v}' for k, v in rep['summary']['by_status'].items()) or 'none'})",
           "", "## Hazards", ""]
    out += [f"- {h['name']}: {h['risk']}{' (simulated)' if h['overridden'] else ''}{', cut off by road' if h['cut_off'] else ''}"
            for h in rep["hazards"]["locations"]] or ["- None"]
    out.append(f"- Closed roads: {', '.join(rep['hazards']['closed_roads']) or 'none'}")
    out += ["", "## Orders", ""]
    for o in rep["orders"]:
        out.append(f"### {o['id']}: {o['quantity']} {o['item']} to {NODES[o['destination']][0]} ({o['status']})")
        out.append(f"- Urgency {o.get('urgency', 3)}, vehicle {o['vehicle'] or 'none'}, {o['km']} km, ETA {o['eta_hours']} h")
        if o.get("hold_reason"):
            out.append(f"- Reason held: {o['hold_reason']}")
        out += [f"- Leg: {_leg(leg)}" for leg in o["legs"]]
        out.append(f"- Why: {o['explain']['chosen']}")
        out += [f"- Rejected: {r['route']} ({r['reason']})" for r in o["explain"]["rejected"]]
        out.append("")
    out += ["## Alerts", ""]
    out += [f"- [{a['severity']}] {a['at']} {a['title']}: {a['detail']}" for a in rep["alerts"]] or ["- None"]
    out += ["", "## Unmet needs", ""]
    out += [f"- {NODES[n['node']][0]}: {n['short_units']} units of {n['item']}" for n in rep["unmet_needs"]] or ["- None"]
    out += ["", "## Situation summary", "", sitrep.to_markdown(sitrep.deterministic(sitrep.build_facts())).rstrip()]
    return "\n".join(out) + "\n"


def brief_text(order: dict) -> str:
    """Short deterministic driver brief (English), about SMS length."""
    dest = NODES[order["destination"]][0]
    if order["status"] == "held":
        return f"{order['id']}: HOLD. {order['quantity']} {order['item']} for {dest} not dispatched. {order.get('hold_reason', '')}"[:320]
    steps = "; ".join(f"{'Fly' if leg['mode'] == 'drone' else 'Drive'} {NODES[leg['from']][0]} to {NODES[leg['to']][0]} "
                      f"{leg['km']:g} km" for leg in order["legs"] if "positioning" not in leg.get("note", ""))
    return (f"{order['id']}: deliver {order['quantity']} {order['item']} to {dest} with {order['vehicle']}. "
            f"{steps or 'Already on site'}. ETA {order['eta_hours']} h. Status: {order['status'].replace('_', ' ')}.")[:320]
