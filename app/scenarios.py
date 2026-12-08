"""Drill scenarios: pure data. tools.apply_scenario() installs one into the world state."""

# wind is (km/h, direction the wind blows FROM in degrees); None means "use live weather".
SCENARIOS: dict[str, dict] = {
    "live": {
        "title": "Live conditions",
        "description": "Real Open-Meteo weather, no simulated hazards.",
        "watch": "Risk colours follow the actual forecast; drones fly while wind stays under 45 km/h.",
        "overrides": {}, "closures": [], "wind": None, "stock_scale": 1.0,
    },
    "monsoon_surge": {
        "title": "Monsoon surge",
        "description": "Heavy rain floods Alappuzha and Kottayam and closes the roads between them.",
        "watch": "In-transit trucks reroute around Kottayam; the alert feed lists each reroute.",
        "overrides": {"ALP": "severe", "KTM": "high", "KOC": "moderate", "PTA": "moderate"},
        "closures": [("ALP", "KTM"), ("KTM", "KOC")], "wind": (24.0, 225.0), "stock_scale": 1.0,
    },
    "cyclone_winds": {
        "title": "Cyclone winds",
        "description": "A coastal gale of 58 km/h pushes wind past the 45 km/h drone ceiling.",
        "watch": "Drone legs are refused and handed back to trucks; the wind arrow turns critical.",
        "overrides": {"KOC": "high", "ALP": "high", "EKM": "high", "TCR": "moderate"},
        "closures": [("TCR", "PLK")], "wind": (58.0, 270.0), "stock_scale": 1.0,
    },
    "landslide_cutoff": {
        "title": "Landslide cut-off",
        "description": "Landslides close every road into Alappuzha; trucks stop at Kottayam and drones cover the last stretch.",
        "watch": "Alappuzha shows as cut off; orders there become hybrid truck plus drone legs.",
        "overrides": {"KTM": "moderate"},
        "closures": [("ALP", "KLM"), ("ALP", "KTM"), ("ALP", "KOC")], "wind": (14.0, 100.0), "stock_scale": 1.0,
    },
    "triage_crunch": {
        "title": "Triage crunch",
        "description": "Stock is down to 15 percent and ten urgent requests arrive at once.",
        "watch": "Run triage: high-urgency requests are served first, the rest are deferred with reasons.",
        "overrides": {"IDK": "high", "KTM": "moderate"},
        "closures": [("PTA", "IDK")], "wind": (16.0, 200.0), "stock_scale": 0.15,
        "requests": [
            {"destination": "IDK", "item": "medicine", "quantity": 40, "urgency": 5},
            {"destination": "ALP", "item": "medicine", "quantity": 45, "urgency": 5},
            {"destination": "IDK", "item": "water", "quantity": 600, "urgency": 4},
            {"destination": "EKM", "item": "medicine", "quantity": 30, "urgency": 4},
            {"destination": "TVM", "item": "water", "quantity": 400, "urgency": 4},
            {"destination": "KTM", "item": "water", "quantity": 500, "urgency": 3},
            {"destination": "PLK", "item": "fuel", "quantity": 80, "urgency": 3},
            {"destination": "PTA", "item": "food", "quantity": 300, "urgency": 2},
            {"destination": "TCR", "item": "blankets", "quantity": 200, "urgency": 2},
            {"destination": "KLM", "item": "food", "quantity": 900, "urgency": 1},
        ],
    },
}


def listing() -> list[dict]:
    """Public description of every scenario for GET /api/scenarios."""
    return [{"name": k, "title": v["title"], "description": v["description"], "watch": v["watch"],
             "what_to_watch": v["watch"]} for k, v in SCENARIOS.items()]
