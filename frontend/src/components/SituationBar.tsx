import { useEffect, useRef, useState } from "react";
import { Num } from "./Num";
import { Icon, type IconName } from "./Icon";
import { WIND_CEILING, fmt, situation } from "../lib";
import type { ReliefState } from "../types";

const LEVEL: Record<"ok" | "warn" | "critical", { label: string; icon: IconName }> = {
  ok: { label: "Stable", icon: "ok" },
  warn: { label: "Watch", icon: "alert" },
  critical: { label: "Critical", icon: "critical" },
};

function WindControl({ state, onWind }: { state: ReliefState; onWind: (kmh: number | null) => void }) {
  const w = state.wind;
  const [open, setOpen] = useState(false);
  const [v, setV] = useState(Math.round(w?.kmh ?? 20));
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  if (!w) return <div className="metric"><dt>Wind</dt><dd className="mono">n/a</dd></div>;
  const over = w.kmh >= WIND_CEILING;
  return (
    <div className="metric wind" ref={wrap} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>
      <dt>Wind, {w.source}</dt>
      <dd>
        <button type="button" className="metric-btn" aria-expanded={open} aria-haspopup="true" onClick={() => { setV(Math.round(w.kmh)); setOpen(!open); }}>
          <span className="wind-arrow" style={{ transform: `rotate(${(w.dir_deg + 180) % 360}deg)` }}><Icon name="arrow" size={16} /></span>
          <span className="mono">{Math.round(w.kmh)} km/h</span>
          {over && <span className="sev-tag warn"><Icon name="alert" size={14} />Drones grounded</span>}
        </button>
      </dd>
      {open && (
        <div className="pop wind-pop" role="group" aria-label="Wind override">
          <label className="field" htmlFor="wind-range">Set wind <b className="mono">{v} km/h</b></label>
          <input id="wind-range" type="range" min={0} max={120} step={5} value={v} onChange={(e) => setV(Number(e.target.value))} />
          <p className="hint">Drones abort above {WIND_CEILING} km/h. Trucks take over.</p>
          <div className="row">
            <button type="button" className="btn solid" onClick={() => { setOpen(false); onWind(v); }}>Apply</button>
            <button type="button" className="btn" onClick={() => { setOpen(false); onWind(null); }}>Use live data</button>
          </div>
        </div>
      )}
    </div>
  );
}

/** One sentence the coordinator can read in a second, then the numbers behind it. */
export function SituationBar({ state, onWind }: { state: ReliefState; onWind: (kmh: number | null) => void }) {
  const s = situation(state);
  const L = LEVEL[s.level];
  return (
    <section className="sit" aria-label="Situation" data-level={s.level}>
      <p className="sit-line">
        <span className="sev-tag" data-level={s.level}><Icon name={L.icon} size={16} />{L.label}</span>
        <span className="sit-text">{s.sentence}</span>
      </p>
      <dl className="metrics">
        <div className="metric"><dt>Scenario</dt><dd>{state.scenario?.title ?? "Live"}</dd></div>
        <WindControl state={state} onWind={onWind} />
        <div className="metric"><dt>Towns cut off</dt><dd className="mono"><Num value={s.cutOff} /></dd></div>
        <div className="metric"><dt>Towns at risk</dt><dd className="mono"><Num value={s.atRiskTowns} /></dd></div>
        <div className="metric"><dt>Orders moving</dt><dd className="mono"><Num value={s.moving} /></dd></div>
        <div className="metric"><dt>Units short</dt><dd className="mono">{s.unmet ? fmt(s.unmet) : "0"}</dd></div>
      </dl>
    </section>
  );
}
