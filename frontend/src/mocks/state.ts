// Typed fixtures for tests only. Never imported by production code.
import type { ReliefState, TriageResult } from "../types";

export function makeState(over: Partial<ReliefState> = {}): ReliefState {
  return {
    nodes: {
      KOC: { name: "Kochi", lat: 9.9312, lon: 76.2673, risk: "low", rain_mm: 2, wind_kmh: 12, cut_off: false },
      EKM: { name: "Aluva", lat: 10.1004, lon: 76.357, risk: "severe", rain_mm: 40, wind_kmh: 52, cut_off: false },
      IDK: { name: "Idukki", lat: 9.8494, lon: 76.971, risk: "high", rain_mm: 25, wind_kmh: 18, cut_off: true },
      KTM: { name: "Kottayam", lat: 9.5916, lon: 76.5222, risk: "moderate", rain_mm: 8, wind_kmh: 10, cut_off: false },
    },
    edges: [
      { a: "KOC", b: "EKM", km: 20, closed: false },
      { a: "KOC", b: "KTM", km: 60, closed: false },
      { a: "KTM", b: "IDK", km: 75, closed: true },
    ],
    suppliers: { S1: { name: "Kochi Central Depot", node: "KOC", stock: { water: 4000, food: 2500, medicine: 600, blankets: 800, fuel: 3000 } } },
    vehicles: { V1: { type: "Truck", node: "KOC", cap: 1500, status: "idle" } },
    orders: [
      {
        id: "O1", item: "medicine", quantity: 80, supplier: "S1", vehicle: "V1", destination: "IDK", path: ["KOC", "KTM"], km: 60, eta_hours: 1.8, urgency: 5, status: "at_risk",
        legs: [
          { mode: "truck", from: "KOC", to: "KTM", km: 60, eta_h: 1.5, note: "Dry perimeter" },
          { mode: "drone", from: "KTM", to: "IDK", km: 31, eta_h: 0.3, note: "Wind 18 km/h, battery 41% left" },
        ],
        explain: { chosen: "Truck to Kottayam then drone to Idukki", rejected: [{ route: "Truck via KTM-IDK", reason: "closed road KTM-IDK" }, { route: "Drone from Kochi", reason: "wind 52 km/h over drone ceiling" }] },
      },
      { id: "O2", item: "water", quantity: 1200, supplier: "S1", vehicle: "V1", destination: "EKM", path: ["KOC", "EKM"], km: 20, eta_hours: 0.5, status: "en_route" },
    ],
    weather_source: "test", llm: false,
    wind: { kmh: 52, dir_deg: 240, source: "scenario" },
    scenario: { name: "cyclone_winds", title: "Cyclone winds" },
    drones: [{ id: "D1", name: "Drone 1", base: "KOC", status: "flying", battery_pct: 64, payload_kg: 4, range_km: 35, eta_remaining_s: 300 }],
    alerts: [
      { id: "A1", severity: "critical", title: "Idukki cut off", detail: "Road KTM-IDK closed. Order O1 replanned with a drone leg.", order_id: "O1", at: "2026-12-08T09:30:00Z" },
      { id: "A2", severity: "info", title: "Wind eased", detail: "Wind below the drone ceiling.", at: "2026-12-08T09:10:00Z" },
    ],
    needs: [{ node: "IDK", item: "water", short_units: 300 }],
    ...over,
  };
}

export const triageResult: TriageResult = {
  mode: "fallback",
  decisions: [
    { destination: "IDK", item: "medicine", quantity: 80, urgency: 5, served: true, deferred: false, reason: "Highest urgency, fits the drone payload", order_id: "O1" },
    { destination: "EKM", item: "water", quantity: 4000, urgency: 2, served: false, deferred: true, reason: "Depot water is committed to higher urgency" },
  ],
  trace: [
    { agent: "triage_agent", tool: "rank_requests", latency_ms: 12, status: "ok", mode: "fallback" },
    { agent: "dispatch_agent", tool: "plan_leg", latency_ms: 240, status: "fallback", mode: "gemini", tokens_in: 310, tokens_out: 42 },
  ],
};
