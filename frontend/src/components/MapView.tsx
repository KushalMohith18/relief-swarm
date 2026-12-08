import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { RISK_COLOR, WIND_CEILING, cap, cutOffSet, legsOf, nodeId, statusOf } from "../lib";
import { Icon } from "./Icon";
import type { Order, ReliefState } from "../types";

const project = (lon: number, lat: number): [number, number] => [40 + (lon - 75.9) * 270, 20 + (11 - lat) * 270];
const COAST = ([[76.98, 8.0], [76.98, 8.3], [76.93, 8.45], [76.75, 8.7], [76.58, 8.88], [76.4, 9.2], [76.32, 9.5], [76.24, 9.9], [76.17, 10.2], [76.03, 10.55], [75.92, 10.78], [75.9, 11.0], [75.8, 11.6]] as [number, number][]).map(([lo, la]) => project(lo, la));
const pts = (a: [number, number][]) => a.map((p) => p.join(",")).join(" ");
const SEA = pts([[-1400, COAST[0][1]], ...COAST, [-1400, COAST[COAST.length - 1][1]]]);
const VIEW = "50 30 480 720";
const prefersReduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

interface Props {
  state: ReliefState;
  selected: string | null;
  destination: string | null;
  onSelect: (id: string) => void;
  focusOrder: string | null;
  onOrder: (id: string) => void;
}

interface Run { order: Order; pts: { p: [number, number]; mode: "truck" | "drone" }[]; len: number[]; total: number }

/** Vehicles glide along each live order's legs. Static at mid-route under reduced motion. */
function Movers({ runs }: { runs: Run[] }) {
  const refs = useRef<(SVGGElement | null)[]>([]);
  useEffect(() => {
    const place = (t: number) => runs.forEach((r, i) => {
      const g = refs.current[i];
      if (!g || r.total === 0) return;
      let d = ((t + i * 0.23) % 1) * r.total, k = 0;
      while (k < r.len.length - 1 && d > r.len[k]) { d -= r.len[k]; k++; }
      const a = r.pts[k].p, b = r.pts[k + 1].p, f = r.len[k] ? d / r.len[k] : 1;
      g.setAttribute("transform", `translate(${a[0] + (b[0] - a[0]) * f} ${a[1] + (b[1] - a[1]) * f})`);
      g.dataset.mode = r.pts[k + 1].mode;
    });
    if (prefersReduced()) { place(0.5); return; }
    let raf = 0;
    const loop = (now: number) => { place((now / 9000) % 1); raf = requestAnimationFrame(loop); };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [runs]);
  return (
    <g aria-hidden="true">{runs.map((r, i) => (
      <g key={r.order.id} ref={(el) => { refs.current[i] = el; }} className="mover" data-mode="truck">
        <circle r={6} className="mv-truck" />
        <path d="M0 -8 L8 0 L0 8 L-8 0Z" className="mv-drone" />
      </g>
    ))}</g>
  );
}

export function WindChip({ state }: { state: ReliefState }) {
  const w = state.wind;
  if (!w) return null;
  const over = w.kmh >= WIND_CEILING;
  return (
    <p className="wind-chip" data-over={over || undefined}>
      <span className="wind-arrow" style={{ transform: `rotate(${(w.dir_deg + 180) % 360}deg)` }}><Icon name="arrow" size={18} /></span>
      <b className="mono">{Math.round(w.kmh)} km/h</b>
      <span>{over ? "over drone ceiling" : "drones can fly"}</span>
    </p>
  );
}

function TownTable({ state, selected, onSelect }: { state: ReliefState; selected: string | null; onSelect: (id: string) => void }) {
  const cut = cutOffSet(state);
  const rows = Object.entries(state.nodes).sort((a, b) => a[1].name.localeCompare(b[1].name));
  return (
    <div className="town-table">
      <table>
        <caption className="sr">Towns with flood risk, truck access, rain, wind and closed roads</caption>
        <thead><tr><th scope="col">Town</th><th scope="col">Flood risk</th><th scope="col">Truck access</th><th scope="col">Rain</th><th scope="col">Wind</th><th scope="col">Closed roads</th></tr></thead>
        <tbody>
          {rows.map(([id, n]) => {
            const closed = state.edges.filter((e) => e.closed && (e.a === id || e.b === id)).length;
            return (
              <tr key={id} data-sel={selected === id || undefined}>
                <th scope="row"><button type="button" className="link" onClick={() => onSelect(id)}>{n.name}</button></th>
                <td><i className="dot" style={{ background: RISK_COLOR[n.risk] }} />{cap(n.risk)}</td>
                <td>{cut.has(id) ? "Cut off" : "Open"}</td>
                <td className="mono">{n.rain_mm ?? n.precip_mm ?? 0} mm</td>
                <td className="mono">{n.wind_kmh ?? 0} km/h</td>
                <td className="mono">{closed}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function MapView({ state, selected, destination, onSelect, focusOrder, onOrder }: Props) {
  const [tip, setTip] = useState<{ id: string; x: number; y: number } | null>(null);
  const [mode, setMode] = useState<"map" | "table">("map");
  const stageRef = useRef<HTMLDivElement>(null);
  const xy = (ref: string): [number, number] => {
    const id = nodeId(state, ref);
    return id ? project(state.nodes[id].lon, state.nodes[id].lat) : [0, 0];
  };
  const depots = new Set(Object.values(state.suppliers).map((s) => s.node));
  const cut = useMemo(() => cutOffSet(state), [state]);
  const live = useMemo(() => state.orders.filter((o) => !["delivered", "held"].includes(statusOf(o))).slice(-8), [state.orders]);

  const runs = useMemo<Run[]>(() => live.map((o) => {
    const legs = legsOf(o);
    const list: Run["pts"] = legs.length ? [{ p: xy(legs[0].from), mode: legs[0].mode }, ...legs.map((l) => ({ p: xy(l.to), mode: l.mode }))] : [];
    const len = list.slice(1).map((q, i) => Math.hypot(q.p[0] - list[i].p[0], q.p[1] - list[i].p[1]));
    return { order: o, pts: list, len, total: len.reduce((a, b) => a + b, 0) };
  }).filter((r) => r.pts.length > 1), [live, state.nodes]); // eslint-disable-line

  const showTip = (id: string, el: Element) => {
    const sr = stageRef.current?.getBoundingClientRect(), r = el.getBoundingClientRect();
    if (!sr) return;
    setTip({ id, x: Math.min(Math.max(r.left + r.width / 2 - sr.left, 90), sr.width - 90), y: Math.max(r.top - sr.top - 8, 24) });
  };
  const onKey = (e: KeyboardEvent, id: string) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(id); }
  };
  const tipNode = tip ? state.nodes[tip.id] : null;

  return (
    <div className="stage" ref={stageRef}>
      <div className="map-tools" role="group" aria-label="Map view">
        <button type="button" aria-pressed={mode === "map"} onClick={() => setMode("map")}>Map</button>
        <button type="button" aria-pressed={mode === "table"} onClick={() => setMode("table")}>Table</button>
      </div>

      {mode === "table" ? <TownTable state={state} selected={selected} onSelect={onSelect} /> : (
        <>
          <svg className="map" viewBox={VIEW} role="group" aria-label="Map of Kerala relief network. Towns are buttons: select one to set it as the destination. The Table view lists the same towns as text.">
            <rect x={-1400} y={-600} width={3000} height={2400} className="land" />
            <polygon points={SEA} className="sea" />
            {[9, 10, 11].map((la) => { const y = project(76, la)[1]; return <g key={la}><line x1={-1400} x2={1600} y1={y} y2={y} className="grat" /><text x={58} y={y - 4} className="grat-l">{la}°N</text></g>; })}
            <polyline points={pts(COAST)} className="coast" />

            <g>{Object.entries(state.nodes).filter(([, n]) => n.risk === "high" || n.risk === "severe").map(([id, n]) => {
              const [x, y] = xy(id);
              return <circle key={id} cx={x} cy={y} r={n.risk === "severe" ? 64 : 44} className="halo" style={{ fill: RISK_COLOR[n.risk], stroke: RISK_COLOR[n.risk] }} />;
            })}</g>

            <g>{state.edges.map((e) => {
              const [x1, y1] = xy(e.a), [x2, y2] = xy(e.b), mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
              return (
                <g key={`${e.a}-${e.b}`} className={e.closed ? "road closed" : "road"}>
                  <title>{`${state.nodes[e.a].name} to ${state.nodes[e.b].name}, ${e.km} km, ${e.closed ? "closed" : "open"}`}</title>
                  <line x1={x1} y1={y1} x2={x2} y2={y2} />
                  {e.closed && <path d={`M${mx - 5} ${my - 5}l10 10M${mx + 5} ${my - 5}l-10 10`} className="cross" />}
                </g>
              );
            })}</g>

            <g>{live.map((o) => {
              const cls = focusOrder ? (focusOrder === o.id ? "sel" : "dim") : "";
              return (
                <g key={o.id} className={`order ${cls}${statusOf(o) === "at_risk" ? " risk" : ""}`} onClick={() => onOrder(o.id)}>
                  <title>{`${o.id}: ${o.item} to ${state.nodes[o.destination]?.name ?? o.destination}`}</title>
                  {legsOf(o).map((l, i) => {
                    const [x1, y1] = xy(l.from), [x2, y2] = xy(l.to);
                    return (
                      <g key={i}>
                        <line x1={x1} y1={y1} x2={x2} y2={y2} className="leg-hit" />
                        <line x1={x1} y1={y1} x2={x2} y2={y2} className={`leg ${l.mode}`} />
                        {l.mode === "drone" && <g transform={`translate(${(x1 + x2) / 2 - 9} ${(y1 + y2) / 2 - 9})`} className="drone-glyph"><circle cx={9} cy={9} r={11} /><Icon name="drone" size={18} /></g>}
                      </g>
                    );
                  })}
                </g>
              );
            })}</g>

            <g>{Object.entries(state.nodes).map(([id, n]) => {
              const [x, y] = xy(id);
              const isCut = cut.has(id);
              return (
                <g key={id} className={`node${selected === id ? " sel" : ""}`} tabIndex={0} role="button" aria-pressed={destination === id}
                  aria-label={`${n.name}, ${n.risk} flood risk${isCut ? ", cut off by road" : ""}${depots.has(id) ? ", supply depot" : ""}${destination === id ? ", destination" : ""}`}
                  onClick={() => onSelect(id)} onKeyDown={(e) => onKey(e, id)}
                  onPointerEnter={(e) => showTip(id, e.currentTarget.querySelector(".n-dot")!)} onPointerLeave={() => setTip(null)}
                  onFocus={(e) => showTip(id, e.currentTarget.querySelector(".n-dot")!)} onBlur={() => setTip(null)}>
                  <circle cx={x} cy={y} r={20} className="n-hit" />
                  <circle cx={x} cy={y} r={15} className="n-ring" />
                  {destination === id && <circle cx={x} cy={y} r={19} className="n-dest" />}
                  {isCut && <circle cx={x} cy={y} r={14} className="n-cut" />}
                  <circle cx={x} cy={y} r={8} fill={RISK_COLOR[n.risk]} className="n-dot" />
                  {depots.has(id) && <rect x={x - 3} y={y - 20} width={6} height={6} rx={1} className="n-depot" />}
                  <text x={x + 16} y={y + 4} className="n-name">{n.name}</text>
                  {(n.risk !== "low" || isCut) && <text x={x + 16} y={y + 18} className="n-sub" fill={RISK_COLOR[n.risk]}>{isCut ? `${n.risk === "low" ? "" : `${n.risk}, `}cut off` : n.risk}</text>}
                </g>
              );
            })}</g>

            <Movers runs={runs} />
          </svg>

          <WindChip state={state} />
          <ul className="legend" aria-label="Map legend">
            <li className="lg-risk"><span className="lg-t">Flood risk</span>
              {(["low", "moderate", "high", "severe"] as const).map((r) => <span key={r} className="lg-i"><i className="dot" style={{ background: RISK_COLOR[r] }} />{r}</span>)}
            </li>
            <li className="lg-i"><i className="lg-line truck" />Truck leg</li>
            <li className="lg-i"><i className="lg-line drone" />Drone leg</li>
            <li className="lg-i"><i className="lg-line closed" />Road closed</li>
            <li className="lg-i"><i className="lg-cut" />Cut off</li>
          </ul>
        </>
      )}

      {tip && tipNode && mode === "map" && (
        <div className="tip" role="presentation" style={{ left: tip.x, top: tip.y }}>
          <b>{tipNode.name}</b>
          <span style={{ color: RISK_COLOR[tipNode.risk] }}>{tipNode.risk} flood risk</span>
          <span className="mono">{tipNode.rain_mm ?? tipNode.precip_mm ?? 0} mm rain · {tipNode.wind_kmh ?? 0} km/h wind</span>
        </div>
      )}
    </div>
  );
}
