export type Item = "water" | "food" | "medicine" | "blankets" | "fuel";
export type Risk = "low" | "moderate" | "high" | "severe";
export type OrderStatus = "en_route" | "delivered" | "held" | "at_risk";
export type Severity = "info" | "warn" | "critical";

// Every field added by the upgraded API is optional so an older backend still renders.
export interface NodeInfo {
  name: string; lat: number; lon: number; risk: Risk;
  precip_mm?: number; rain_mm?: number; wind_kmh?: number; overridden?: boolean; cut_off?: boolean;
}
export interface Edge { a: string; b: string; km: number; closed: boolean }
export interface Supplier { name: string; node: string; stock: Record<Item, number> }
export interface Vehicle { type: string; node: string; cap: number; status: "idle" | "en_route" }
export interface Leg { mode: "truck" | "drone"; from: string; to: string; km: number; eta_h: number; note?: string }
export interface Explain { chosen: string; rejected: { route: string; reason: string }[] }
export interface Order {
  id: string; item: Item; quantity: number; supplier: string; vehicle: string; destination: string;
  path: string[]; km: number; eta_hours: number; remaining?: number;
  urgency?: number; legs?: Leg[]; status?: OrderStatus; explain?: Explain; hold_reason?: string;
}
export interface Wind { kmh: number; dir_deg: number; source: "live" | "scenario" | "override" }
export interface Drone {
  id: string; name: string; base: string; status: "idle" | "flying" | "charging";
  battery_pct: number; payload_kg: number; range_km: number; eta_remaining_s?: number;
}
export interface Alert { id: string; severity: Severity; title: string; detail: string; order_id?: string; at: string }
export interface Need { node: string; item: Item; short_units: number }
export interface ReliefState {
  nodes: Record<string, NodeInfo>;
  edges: Edge[];
  suppliers: Record<string, Supplier>;
  vehicles: Record<string, Vehicle>;
  orders: Order[];
  weather_source: string;
  llm: boolean;
  wind?: Wind;
  scenario?: { name: string; title: string };
  drones?: Drone[];
  alerts?: Alert[];
  needs?: Need[];
  trace_history?: TraceHistoryEntry[];
}
export interface AgentEvent { agent: string; message: string }
export interface TraceStep {
  agent: string; tool: string; latency_ms: number; status: "ok" | "fallback" | "error";
  mode: "gemini" | "fallback"; tokens_in?: number; tokens_out?: number;
}
export interface TraceHistoryEntry {
  run_id: string; source: "dispatch" | "triage" | "sitrep"; at: string; mode: string; fallback_reason?: string;
  summary: string; trace: TraceStep[]; events: AgentEvent[];
}
export interface RequestResult {
  mode: string; events: AgentEvent[]; unmet: number; trace?: TraceStep[]; orders?: Order[];
}
export interface ReliefRequest { item: Item; quantity: number; destination: string; urgency?: number }
export interface TriageRequest { destination: string; item: Item; quantity: number; urgency: number }
export interface TriageDecision extends TriageRequest { served: boolean; deferred: boolean; reason: string; order_id?: string }
export interface TriageResult { decisions: TriageDecision[]; trace?: TraceStep[]; mode?: string }
export interface ScenarioInfo { name: string; title: string; description: string; watch: string }
export interface ScenarioResult { ok: boolean; scenario?: { name: string; title: string }; requests?: TriageRequest[] }
export interface Brief { text: string; lang_used?: string }

export interface Sitrep { headline: string; sections: { title: string; bullets: string[] }[]; mode: "gemini" | "fallback"; fallback_reason?: string; generated_at: string }
