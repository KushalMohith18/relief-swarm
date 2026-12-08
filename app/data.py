"""Seeded demo data: a simplified Kerala road network, suppliers and fleet (simulated)."""

NODES = {
    "TVM": ("Thiruvananthapuram", 8.5241, 76.9366),
    "KLM": ("Kollam", 8.8932, 76.6141),
    "PTA": ("Pathanamthitta", 9.2648, 76.7870),
    "ALP": ("Alappuzha", 9.4981, 76.3388),
    "KTM": ("Kottayam", 9.5916, 76.5222),
    "IDK": ("Idukki", 9.8494, 76.9710),
    "KOC": ("Kochi", 9.9312, 76.2673),
    "EKM": ("Aluva", 10.1004, 76.3570),
    "TCR": ("Thrissur", 10.5276, 76.2144),
    "PLK": ("Palakkad", 10.7867, 76.6548),
}

# (a, b, km)
EDGES = [
    ("TVM", "KLM", 65), ("KLM", "PTA", 60), ("KLM", "ALP", 85), ("PTA", "KTM", 55),
    ("PTA", "IDK", 90), ("ALP", "KTM", 40), ("ALP", "KOC", 55), ("KTM", "KOC", 60),
    ("KTM", "IDK", 75), ("KTM", "EKM", 65), ("KOC", "EKM", 20), ("EKM", "IDK", 85),
    ("EKM", "TCR", 60), ("KOC", "TCR", 80), ("TCR", "PLK", 80),
]

ITEMS = ("water", "food", "medicine", "blankets", "fuel")

# supplier_id: (name, node, stock)
SUPPLIERS = {
    "S1": ("Kochi Central Depot", "KOC", {"water": 4000, "food": 2500, "medicine": 600, "blankets": 800, "fuel": 3000}),
    "S2": ("Thrissur Relief Warehouse", "TCR", {"water": 2500, "food": 3000, "medicine": 200, "blankets": 1500, "fuel": 500}),
    "S3": ("Kollam Regional Store", "KLM", {"water": 1500, "food": 1200, "medicine": 900, "blankets": 300, "fuel": 1000}),
    "S4": ("Palakkad Grain Hub", "PLK", {"water": 800, "food": 5000, "medicine": 100, "blankets": 600, "fuel": 200}),
    "S5": ("Kottayam Medical Supply", "KTM", {"water": 500, "food": 300, "medicine": 1800, "blankets": 400, "fuel": 100}),
}

# vehicle_id: (type, node, capacity_units)
VEHICLES = {
    "V1": ("Truck", "KOC", 1500), "V2": ("Truck", "TCR", 1500), "V3": ("Truck", "KLM", 1200),
    "V4": ("Van", "KTM", 400), "V5": ("Van", "EKM", 400), "V6": ("Truck", "PLK", 1500),
    "V7": ("Boat", "ALP", 300), "V8": ("Van", "PTA", 400),
}

SPEED_KMH = 40.0
RISK_LEVELS = ("low", "moderate", "high", "severe")
RISK_PENALTY = {"low": 1.0, "moderate": 1.2, "high": 1.6, "severe": 2.5}

# Per-unit mass (kg), used to decide what a drone can lift.
KG_PER_UNIT = {"water": 1.0, "food": 0.5, "medicine": 0.1, "blankets": 0.8, "fuel": 0.8}

# Drone physics (simulated fleet). One-way sortie; the truck convoy recovers the drone afterwards.
DRONE_PAYLOAD_KG = 5.0
DRONE_RANGE_KM = 35.0  # at 0 wind, full battery
DRONE_SPEED_KMH = 60.0  # airspeed
DRONE_RESERVE_PCT = 20.0  # hard battery reserve, never planned into
DRONE_WIND_CEILING_KMH = 45.0  # above this a drone does not fly
DRONE_CHARGE_HOURS = 1.0  # simulated hours to recharge after a sortie

# drone_id: (name, base depot node)
DRONES = {
    "D1": ("Kochi Falcon", "KOC"), "D2": ("Thrissur Kite", "TCR"),
    "D3": ("Kollam Swift", "KLM"), "D4": ("Kottayam Osprey", "KTM"),
}
