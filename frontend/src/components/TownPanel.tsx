import { useEffect, useRef } from "react";
import { Icon } from "./Icon";
import { ITEMS, RISKS, RISK_COLOR, cap, cutOffSet, fmt } from "../lib";
import type { ReliefState } from "../types";

interface Props {
  state: ReliefState;
  id: string;
  onClose: () => void;
  setRisk: (node: string, level: (typeof RISKS)[number]) => void;
  toggleRoad: (a: string, b: string) => void;
  onSend: () => void;
}

/** Small closable details panel for one town: risk, roads, depot stock. */
export function TownPanel({ state, id, onClose, setRisk, toggleRoad, onSend }: Props) {
  const n = state.nodes[id];
  const ref = useRef<HTMLElement>(null);
  const depot = Object.values(state.suppliers).find((s) => s.node === id);
  const roads = state.edges.filter((e) => e.a === id || e.b === id).map((e) => ({ ...e, other: e.a === id ? e.b : e.a }));

  useEffect(() => { ref.current?.focus({ preventScroll: true }); }, [id]);

  return (
    <section className="town" ref={ref} tabIndex={-1} aria-label={`${n.name} details`}
      onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
      <header role="group">
        <div>
          <h2>{n.name}</h2>
          <p className="risk-line"><i className="dot" style={{ background: RISK_COLOR[n.risk] }} />Flood risk <b style={{ color: RISK_COLOR[n.risk] }}>{cap(n.risk)}</b>
            <span className="mono"> · {n.rain_mm ?? n.precip_mm ?? 0} mm rain · {n.wind_kmh ?? 0} km/h</span></p>
        </div>
        <button type="button" className="icon-btn" aria-label={`Close ${n.name} details`} onClick={onClose}><Icon name="x" /></button>
      </header>

      {cutOffSet(state).has(id) && <p className="note warn"><Icon name="critical" size={16} />Cut off by road. Trucks cannot reach this town, a drone may cover the last leg.</p>}

      <button type="button" className="btn solid" onClick={onSend}><Icon name="truck" />Send relief here</button>

      <div className="t-sec">
        <h3>Roads</h3>
        <ul className="roads">
          {roads.map((e) => (
            <li key={e.other}>
              <span>{state.nodes[e.other].name}<span className="km mono">{e.km} km</span></span>
              <button type="button" className="sw" role="switch" aria-checked={e.closed}
                aria-label={`Road to ${state.nodes[e.other].name}: ${e.closed ? "closed" : "open"}`} onClick={() => toggleRoad(id, e.other)}>
                <span className="sw-t">{e.closed ? "Closed" : "Open"}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>

      {depot && (
        <div className="t-sec">
          <h3>{depot.name} stock</h3>
          <ul className="stock">
            {ITEMS.map((it) => (
              <li key={it}><span>{cap(it)}</span><div className="bar"><i style={{ width: `${Math.min(100, (depot.stock[it] / 5000) * 100)}%` }} /></div><span className="mono">{fmt(depot.stock[it])}</span></li>
            ))}
          </ul>
        </div>
      )}

      <details className="t-sim">
        <summary><Icon name="chevron" size={14} />Simulate flood risk here</summary>
        <div className="risk-seg" role="radiogroup" aria-label="Flood risk level">
          {RISKS.map((r) => (
            <button key={r} type="button" role="radio" aria-checked={n.risk === r} onClick={() => setRisk(id, r)}>
              <i className="dot" style={{ background: RISK_COLOR[r] }} />{r}
            </button>
          ))}
        </div>
        <p className="hint">Simulation only. Stacks on top of live weather.</p>
      </details>
    </section>
  );
}
