import { useState } from "react";
import { Drawer } from "./Drawer";
import { Icon } from "./Icon";
import type { TraceView } from "../hooks/useRelief";
import type { TraceHistoryEntry } from "../types";
import { cap, fmt, traceLine, traceTotal } from "../lib";

interface RunOption { key: string; label: string; view: TraceView }
const fromEntry = (h: TraceHistoryEntry): TraceView => ({ source: h.source, steps: h.trace, mode: h.mode, events: h.events });
const clock = (iso: string) => { const d = new Date(iso); return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); };

export function TraceDrawer({ trace, history = [], busy = false, onSample, onClose }: {
  trace: TraceView | null; history?: TraceHistoryEntry[]; busy?: boolean; onSample?: () => void; onClose: () => void;
}) {
  const [pick, setPick] = useState<string | null>(null);
  // Live session run first; its server copy (newest entry of the same kind) is not listed twice.
  const rest = trace && history[0]?.source === trace.source ? history.slice(1) : history;
  const options: RunOption[] = [
    ...(trace ? [{ key: "live", label: `This session, ${cap(trace.source)}`, view: trace }] : []),
    ...rest.map((h) => ({ key: h.run_id, label: `${clock(h.at)} ${cap(h.source)}: ${h.summary} (${h.mode})`.trim(), view: fromEntry(h) })),
  ];
  const current = options.find((o) => o.key === pick) ?? options[0] ?? null;
  const view = current?.view ?? null;
  const steps = view?.steps ?? [];
  const fallbacks = steps.filter((s) => s.status !== "ok" || s.mode === "fallback").length;
  const tokens = steps.reduce((a, s) => a + (s.tokens_in ?? 0) + (s.tokens_out ?? 0), 0);
  return (
    <Drawer title="Swarm trace" onClose={onClose}>
      {!view ? (
        <>
          <p className="hint">No runs yet. Run a sample dispatch to see how the agents handle a request.</p>
          {onSample && <button type="button" className="btn" disabled={busy} onClick={onSample}>{busy ? "Dispatching..." : "Run a sample dispatch"}</button>}
        </>
      ) : (
        <>
          {options.length > 1 && (
            <label className="select">
              <span className="sr">Recent runs</span>
              <select value={current?.key} onChange={(e) => setPick(e.target.value)}>
                {options.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
              </select>
            </label>
          )}
          <p className="d-lead">{cap(view.source)} run</p>
          {steps.length > 0 ? (
            <p className="d-meta">
              <span>{steps.length} steps, {fmt(Math.round(traceTotal(steps)))} ms</span>
              <span>{fallbacks ? `${fallbacks} on built-in rules` : "All on Gemini"}</span>
              {tokens > 0 && <span>{fmt(tokens)} tokens</span>}
            </p>
          ) : <p className="hint">This server returned no trace for the run. The agent log is shown instead.</p>}
          {steps.length > 0 && (
            <div className="scroll-x">
              <table className="trace">
                <caption className="sr">Agent steps</caption>
                <thead><tr><th scope="col">Agent</th><th scope="col">Tool</th><th scope="col">Mode</th><th scope="col">Status</th><th scope="col" className="num-c">Latency</th><th scope="col" className="num-c">Tokens</th></tr></thead>
                <tbody>
                  {steps.map((s, i) => (
                    <tr key={i}>
                      <th scope="row">{cap(s.agent.replace(/_/g, " "))}</th>
                      <td className="mono">{s.tool}</td>
                      <td>{s.mode === "gemini" ? "Gemini" : "Rules"}</td>
                      <td><span className="sev-tag" data-level={s.status === "ok" ? "ok" : s.status === "fallback" ? "warn" : "critical"}><Icon name={s.status === "ok" ? "ok" : s.status === "fallback" ? "alert" : "critical"} size={14} />{cap(s.status)}</span></td>
                      <td className="mono num-c">{fmt(Math.round(s.latency_ms))} ms</td>
                      <td className="mono num-c">{s.tokens_in != null || s.tokens_out != null ? `${s.tokens_in ?? 0} / ${s.tokens_out ?? 0}` : "n/a"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {steps.length > 0 && (
            <ol className="plain" aria-label="In plain words">
              {steps.map((s, i) => <li key={i}>{traceLine(s)}</li>)}
            </ol>
          )}
          {steps.length === 0 && view.events.length > 0 && (
            <ol className="plain">{view.events.map((e, i) => <li key={i}><b>{cap(e.agent.replace(/_/g, " "))}</b> {e.message}</li>)}</ol>
          )}
        </>
      )}
    </Drawer>
  );
}
