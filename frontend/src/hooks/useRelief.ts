import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { FALLBACK_SCENARIOS, summarize, type Summary } from "../lib";
import type { AgentEvent, Item, Order, ReliefState, Risk, ScenarioInfo, TraceStep, TriageRequest, TriageResult } from "../types";

export const STAGES = [
  { key: "hazard", label: "Check hazards" },
  { key: "supplier", label: "Find stock" },
  { key: "route", label: "Plan routes" },
  { key: "dispatch", label: "Dispatch" },
] as const;
export type StageState = "idle" | "active" | "done";
const stageOf = (agent: string) => Math.max(0, STAGES.findIndex((s) => agent.toLowerCase().includes(s.key)));
const reduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, reduced() ? 0 : ms));

export interface RunView {
  busy: boolean;
  stages: StageState[];
  events: AgentEvent[];
  summary: Summary | null;
  mode: string | null;
  error: string | null;
  fresh: Order[]; // orders created by the latest dispatch, used for the route animation
}
const IDLE: RunView = { busy: false, stages: ["idle", "idle", "idle", "idle"], events: [], summary: null, mode: null, error: null, fresh: [] };

export interface TraceView { source: "dispatch" | "triage" | "sitrep"; steps: TraceStep[]; mode: string | null; events: AgentEvent[] }
export interface TriageView { busy: boolean; result: TriageResult | null; error: string | null }
const TRIAGE_IDLE: TriageView = { busy: false, result: null, error: null };

/** Server state, drills, dispatch and triage runs. */
export function useRelief() {
  const [state, setState] = useState<ReliefState | null>(null);
  const [offline, setOffline] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [run, setRun] = useState<RunView>(IDLE);
  const [triage, setTriage] = useState<TriageView>(TRIAGE_IDLE);
  const [trace, setTrace] = useState<TraceView | null>(null);
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>(FALLBACK_SCENARIOS);
  const [prefill, setPrefill] = useState<TriageRequest[]>([]);
  const [toast, setToast] = useState("");
  const stateRef = useRef<ReliefState | null>(null);
  const busyRef = useRef(false);
  const offlineRef = useRef(false);
  offlineRef.current = offline;

  const refresh = useCallback(async () => {
    const s = await api.state();
    stateRef.current = s;
    setState(s);
    setLoadError(null);
    setOffline(false);
    return s;
  }, []);

  useEffect(() => {
    refresh().catch((e: Error) => setLoadError(e.message));
    api.scenarios().then((r) => {
      const list = Array.isArray(r) ? r : r.scenarios;
      if (Array.isArray(list) && list.length) setScenarios(list);
    }).catch(() => {});
    // Alerts come from autonomous re-plans, so poll often while the tab is visible.
    const t = setInterval(() => { if (!busyRef.current && !document.hidden) refresh().catch(() => setOffline(true)); }, stateRef.current && offlineRef.current ? 5000 : 15000);
    return () => clearInterval(t);
  }, [refresh]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(""), 4200);
    return () => clearTimeout(t);
  }, [toast]);

  const guard = useCallback(async (fn: () => Promise<void>) => {
    try { await fn(); } catch (e) { setToast((e as Error).message); }
  }, []);

  const name = (id: string) => stateRef.current?.nodes[id]?.name ?? id;

  const setRisk = (node: string, level: Risk) => guard(async () => {
    await api.hazard(node, level); await refresh(); setToast(`${name(node)} set to ${level} flood risk`);
  });
  const toggleRoad = (a: string, b: string) => guard(async () => {
    const r = await api.closure(a, b); await refresh(); setToast(`Road ${name(a)} to ${name(b)} ${r.closed ? "closed" : "reopened"}`);
  });
  /** Loads a drill. Resolves true when it brought a prefilled triage list. */
  const runScenario = (key: string) => guard(async () => {
    const res = await api.scenario(key);
    setPrefill(res.requests ?? []);
    setRun(IDLE); setTriage(TRIAGE_IDLE);
    await refresh();
    setToast(`${res.scenario?.title ?? scenarios.find((s) => s.name === key)?.title ?? key} loaded`);
  });
  const setWind = (kmh: number | null) => guard(async () => {
    await api.wind(kmh); await refresh(); setToast(kmh === null ? "Wind back to live data" : `Wind set to ${kmh} km/h`);
  });
  const resetAll = () => guard(async () => { await api.reset(); setRun(IDLE); setTriage(TRIAGE_IDLE); setPrefill([]); setTrace(null); await refresh(); setToast("Simulation reset"); });

  const dispatch = useCallback(async (item: Item, quantity: number, destination: string, urgency?: number) => {
    if (busyRef.current || !stateRef.current) return;
    busyRef.current = true;
    const before = new Set(stateRef.current.orders.map((o) => o.id));
    setRun({ ...IDLE, busy: true, stages: ["active", "idle", "idle", "idle"] });
    try {
      const res = await api.request({ item, quantity, destination, ...(urgency ? { urgency } : {}) });
      const events: AgentEvent[] = [];
      const stages: StageState[] = ["idle", "idle", "idle", "idle"];
      for (const ev of res.events ?? []) {
        const i = stageOf(ev.agent);
        for (let k = 0; k < stages.length; k++) stages[k] = k < i ? "done" : k === i ? "active" : "idle";
        events.push(ev);
        setRun((r) => ({ ...r, stages: [...stages], events: [...events] }));
        await sleep(320);
      }
      const after = await refresh();
      const summary = summarize(after, before, item, quantity, destination, { ...res, events });
      const fresh = after.orders.filter((o) => !before.has(o.id));
      setRun({ busy: false, stages: ["done", "done", "done", "done"], events, summary, mode: res.mode, error: null, fresh });
      setTrace({ source: "dispatch", steps: res.trace ?? [], mode: res.mode, events });
    } catch (e) {
      setRun({ ...IDLE, error: (e as Error).message });
      setToast(`Dispatch failed: ${(e as Error).message}`);
    } finally {
      busyRef.current = false;
    }
  }, [refresh]);

  const runTriage = useCallback(async (requests: TriageRequest[]) => {
    setTriage({ busy: true, result: null, error: null });
    try {
      const result = await api.triage(requests);
      setTriage({ busy: false, result, error: null });
      setTrace({ source: "triage", steps: result.trace ?? [], mode: result.mode ?? null, events: [] });
      await refresh();
    } catch (e) {
      setTriage({ busy: false, result: null, error: (e as Error).message });
    }
  }, [refresh]);

  return { state, loadError, offline, retry: () => { refresh().catch((e: Error) => { setOffline(true); setLoadError(e.message); }); }, run, triage, trace, scenarios, prefill, toast, setToast, setRisk, toggleRoad, runScenario, setWind, resetAll, dispatch, runTriage };
}
