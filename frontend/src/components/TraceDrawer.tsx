import { Drawer } from "./Drawer";
import { Icon } from "./Icon";
import type { TraceView } from "../hooks/useRelief";
import { cap, fmt, traceLine, traceTotal } from "../lib";

export function TraceDrawer({ trace, onClose }: { trace: TraceView | null; onClose: () => void }) {
  const steps = trace?.steps ?? [];
  const fallbacks = steps.filter((s) => s.status !== "ok" || s.mode === "fallback").length;
  const tokens = steps.reduce((a, s) => a + (s.tokens_in ?? 0) + (s.tokens_out ?? 0), 0);
  return (
    <Drawer title="Swarm trace" onClose={onClose}>
      {!trace ? <p className="hint">Dispatch relief or run triage and the agent trace for that run appears here.</p> : (
        <>
          <p className="d-lead">{cap(trace.source)} run</p>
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
          {steps.length === 0 && trace.events.length > 0 && (
            <ol className="plain">{trace.events.map((e, i) => <li key={i}><b>{cap(e.agent.replace(/_/g, " "))}</b> {e.message}</li>)}</ol>
          )}
        </>
      )}
    </Drawer>
  );
}
