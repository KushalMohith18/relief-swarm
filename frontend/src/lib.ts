import type { Item, Leg, Order, OrderStatus, ReliefState, Risk, RequestResult, ScenarioInfo, Severity, TraceStep } from "./types";

export const ITEMS: Item[] = ["water", "food", "medicine", "blankets", "fuel"];
export const RISKS: Risk[] = ["low", "moderate", "high", "severe"];
// Colours live in CSS variables so each theme tunes its own contrast.
export const RISK_COLOR: Record<Risk, string> = { low: "var(--r-low)", moderate: "var(--r-mod)", high: "var(--r-high)", severe: "var(--r-severe)" };
export const fmt = new Intl.NumberFormat("en-US").format;
export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const plural = (n: number, one: string, many = `${one}s`) => `${fmt(n)} ${n === 1 ? one : many}`;
export const WIND_CEILING = 45;

/** Used only when /api/scenarios is unavailable. */
export const FALLBACK_SCENARIOS: ScenarioInfo[] = [
  { name: "live", title: "Live", description: "Real weather from Open-Meteo, no drill applied", watch: "Which towns turn amber or red as rain builds" },
  { name: "monsoon_surge", title: "Monsoon surge", description: "Heavy rain lifts flood risk across the central districts", watch: "Which routes the swarm abandons first" },
  { name: "cyclone_winds", title: "Cyclone winds", description: "Wind passes the drone ceiling along the coast", watch: "Drone legs handed back to trucks" },
  { name: "landslide_cutoff", title: "Landslide cut-off", description: "Closed roads isolate hill towns from the trucks", watch: "Truck to drone handoff at a dry perimeter town" },
  { name: "triage_crunch", title: "Triage crunch", description: "More requests than stock or vehicles can serve", watch: "Who is deferred, and the stated reason" },
];

export const unitsLabel = (n: number, item: Item) => `${fmt(n)} ${item}`;
export const fmtEta = (h: number) => (h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : `${Math.round(h * 10) / 10} h`);
export const fmtTime = (iso: string) => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }); };

export const statusOf = (o: Order): OrderStatus => o.status ?? "en_route";
export const STATUS_LABEL: Record<OrderStatus, string> = { en_route: "En route", delivered: "Delivered", held: "Held", at_risk: "At risk" };
export const SEV_LABEL: Record<Severity, string> = { info: "Info", warn: "Warning", critical: "Critical" };

/** Resolve a node id or display name to an id. */
export function nodeId(state: ReliefState, ref: string): string | null {
  if (state.nodes[ref]) return ref;
  const lower = ref.toLowerCase();
  return Object.entries(state.nodes).find(([, n]) => n.name.toLowerCase() === lower)?.[0] ?? null;
}
export const nodeName = (state: ReliefState, ref: string) => state.nodes[ref]?.name ?? ref;

/** Legs from the API, or truck legs rebuilt from the plain path for an older backend. */
export function legsOf(o: Order): Leg[] {
  if (o.legs?.length) return o.legs;
  return o.path.slice(1).map((to, i) => ({ mode: "truck" as const, from: o.path[i], to, km: 0, eta_h: i === 0 ? o.eta_hours : 0 }));
}

/** Towns a truck cannot reach. Uses the API flag, else a walk over open roads from the depots. */
export function cutOffSet(state: ReliefState): Set<string> {
  const ids = Object.keys(state.nodes);
  if (ids.some((id) => state.nodes[id].cut_off !== undefined)) return new Set(ids.filter((id) => state.nodes[id].cut_off));
  const seen = new Set(Object.values(state.suppliers).map((s) => s.node));
  const queue = [...seen];
  while (queue.length) {
    const cur = queue.pop()!;
    for (const e of state.edges) {
      if (e.closed) continue;
      const next = e.a === cur ? e.b : e.b === cur ? e.a : null;
      if (next && !seen.has(next)) { seen.add(next); queue.push(next); }
    }
  }
  return new Set(ids.filter((id) => !seen.has(id)));
}

export interface Situation {
  level: "ok" | "warn" | "critical";
  sentence: string;
  cutOff: number; atRiskTowns: number; moving: number; airborne: number; held: number; atRiskOrders: number; unmet: number;
}

export function situation(state: ReliefState): Situation {
  const cutOff = cutOffSet(state).size;
  const atRiskTowns = Object.values(state.nodes).filter((n) => n.risk === "high" || n.risk === "severe").length;
  const active = state.orders.filter((o) => statusOf(o) !== "delivered");
  const held = active.filter((o) => statusOf(o) === "held").length;
  const atRiskOrders = active.filter((o) => statusOf(o) === "at_risk").length;
  const moving = active.length - held;
  const airborne = (state.drones ?? []).filter((d) => d.status === "flying").length;
  const unmet = (state.needs ?? []).reduce((a, n) => a + n.short_units, 0);
  const windy = (state.wind?.kmh ?? 0) >= WIND_CEILING;
  const parts: string[] = [];
  const riskNames = Object.values(state.nodes).filter((n) => n.risk === "high" || n.risk === "severe").map((n) => n.name);
  if (cutOff) parts.push(`${plural(cutOff, "town")} cut off`);
  else if (riskNames.length) parts.push(`${plural(riskNames.length, "town")} at risk (${riskNames.slice(0, 3).join(", ")}${riskNames.length > 3 ? ", more" : ""})`);
  if (windy) parts.push("Wind above drone ceiling");
  if (held) parts.push(`${plural(held, "order")} held`);
  if (atRiskOrders) parts.push(`${plural(atRiskOrders, "order")} at risk`);
  if (airborne) parts.push(`${plural(airborne, "drone")} airborne`);
  if (moving) parts.push(`${plural(moving, "order")} moving`);
  if (unmet) parts.push(`${fmt(unmet)} units short`);
  if (!moving && (cutOff || riskNames.length)) parts.push("No orders moving. Send relief or run Triage");
  const level = cutOff || held ? "critical" : atRiskOrders || unmet || atRiskTowns || windy ? "warn" : "ok";
  const sentence = parts.length ? `${parts.join(". ")}.` : "Network clear. Nothing moving.";
  return { level, sentence, cutOff, atRiskTowns, moving, airborne, held, atRiskOrders, unmet };
}

export const traceTotal = (t: TraceStep[]) => t.reduce((a, s) => a + s.latency_ms, 0);

/** One plain line per trace step. */
export function traceLine(s: TraceStep): string {
  const who = cap(s.agent.replace(/_/g, " "));
  const how = s.mode === "gemini" ? "with Gemini" : "with built-in rules";
  const out = s.status === "ok" ? "done" : s.status === "fallback" ? "fell back to rules" : "failed";
  return `${who} ran ${s.tool.replace(/_/g, " ")} ${how}, ${out} in ${fmt(Math.round(s.latency_ms))} ms`;
}

export interface Summary { headline: string; detail: string; ok: boolean }

/** Towns with high or severe risk that none of the new routes pass through. */
export function avoidedTowns(state: ReliefState, orders: Order[], destination: string): string[] {
  const used = new Set(orders.flatMap((o) => o.path));
  return Object.entries(state.nodes)
    .filter(([id, n]) => (n.risk === "high" || n.risk === "severe") && id !== destination && !used.has(id))
    .sort((a, b) => RISKS.indexOf(b[1].risk) - RISKS.indexOf(a[1].risk))
    .map(([, n]) => `${n.name} (${n.risk} flood risk)`);
}

/** Plain-language result of a dispatch. */
export function summarize(state: ReliefState, before: Set<string>, item: Item, quantity: number, destination: string, res: RequestResult): Summary {
  const orders = state.orders.filter((o) => !before.has(o.id));
  const dest = state.nodes[destination]?.name ?? destination;
  const sent = Math.max(quantity - res.unmet, 0);
  if (!orders.length) return { ok: false, headline: `Nothing could be sent to ${dest}`, detail: "No vehicle or safe route was available right now. Try a smaller amount, another item, or reset the simulation." };
  const first = Math.min(...orders.map((o) => o.eta_hours));
  const drones = orders.some((o) => legsOf(o).some((l) => l.mode === "drone"));
  const parts = [`${orders.length === 1 ? "1 delivery" : `${orders.length} deliveries`}. First arrives in ${fmtEta(first)}.`];
  if (drones) parts.push("A drone covers the last leg.");
  const avoid = avoidedTowns(state, orders, destination);
  if (avoid.length) parts.push(`Routes avoid ${avoid.join(" and ")}.`);
  if (res.unmet > 0) parts.push(`${fmt(res.unmet)} units could not be covered because depots ran short.`);
  return { ok: res.unmet === 0, headline: `Sent ${unitsLabel(sent, item)} to ${dest}`, detail: parts.join(" ") };
}
