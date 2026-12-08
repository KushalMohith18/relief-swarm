import type { Brief, Sitrep, ReliefRequest, ReliefState, RequestResult, Risk, ScenarioInfo, ScenarioResult, TriageRequest, TriageResult } from "./types";

/** Turns FastAPI's string, list-of-issues or object detail into one readable reason. */
export function reason(d: unknown): string {
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => (x && typeof x === "object" && "msg" in x ? String((x as { msg: unknown }).msg) : String(x))).join("; ");
  if (d && typeof d === "object") { const o = d as Record<string, unknown>; return String(o.message ?? o.reason ?? o.error ?? ""); }
  return "";
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let detail = "";
    try { detail = reason((await r.json() as { detail?: unknown }).detail); } catch { /* no body */ }
    const e = new Error(detail || `Request failed (${r.status})`) as Error & { status: number };
    e.status = r.status;
    throw e;
  }
  return r.json() as Promise<T>;
}

export const api = {
  state: () => call<ReliefState>("/api/state"),
  request: (req: ReliefRequest) => call<RequestResult>("/api/request", req),
  hazard: (node: string, level: Risk) => call<unknown>("/api/hazard", { node, level }),
  closure: (a: string, b: string) => call<{ ok: boolean; closed: boolean }>("/api/closure", { a, b }),
  clear: () => call<unknown>("/api/clear", {}),
  reset: () => call<unknown>("/api/reset", {}),
  scenarios: () => call<ScenarioInfo[] | { scenarios: ScenarioInfo[] }>("/api/scenarios"),
  scenario: (name: string) => call<ScenarioResult>("/api/scenario", { name }),
  wind: (kmh: number | null) => call<unknown>("/api/wind", { kmh }),
  triage: (requests: TriageRequest[]) => call<TriageResult>("/api/triage", { requests }),
  sitrep: () => call<Sitrep>("/api/sitrep"),
  brief: (id: string, lang: string) => call<Brief | string>(`/api/orders/${encodeURIComponent(id)}/brief?lang=${lang}`),
};

export const reportUrl = (format: "json" | "md") => `/api/report?format=${format}`;

/** Triggers a download through a temporary anchor so the page itself never navigates. */
export function downloadReport(format: "json" | "md"): void {
  const link = document.createElement("a");
  link.href = reportUrl(format);
  link.download = `relief-report.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
}
