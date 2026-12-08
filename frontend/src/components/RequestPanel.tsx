import { useId } from "react";
import BlurText from "./reactbits/BlurText";
import ShinyText from "./reactbits/ShinyText";
import { Icon } from "./Icon";
import { ITEMS, cap } from "../lib";
import { STAGES, type RunView } from "../hooks/useRelief";
import type { Item, ReliefState } from "../types";

interface Props {
  state: ReliefState;
  item: Item; setItem: (i: Item) => void;
  destination: string | null; setDestination: (id: string | null) => void;
  qty: number; setQty: (n: number) => void;
  run: RunView;
  onDispatch: () => void;
  onTrace: () => void;
  onOrder: (id: string) => void;
}

function Step({ n, title, done, children }: { n: number; title: string; done: boolean; children: React.ReactNode }) {
  return (
    <section className="step" aria-labelledby={`s${n}`}>
      <h3 id={`s${n}`}><span className={`num${done ? " done" : ""}`} aria-hidden="true">{done ? <Icon name="check" size={12} /> : n}</span>{title}</h3>
      {children}
    </section>
  );
}

export function RequestPanel({ state, item, setItem, destination, setDestination, qty, setQty, run, onDispatch, onTrace, onOrder }: Props) {
  const qid = useId();
  const towns = Object.entries(state.nodes).sort((a, b) => a[1].name.localeCompare(b[1].name));
  const ready = !!destination && qty >= 1 && qty <= 5000;
  const clamp = (v: number) => setQty(Math.min(5000, Math.max(1, Math.round(v) || 1)));
  const s = run.summary;

  return (
    <aside className="req" aria-label="Send relief">
      <header role="group">
        <h2>Send relief</h2>
        <p className="hint">Pick supplies, click where they are needed, press Dispatch.</p>
      </header>

      <form onSubmit={(e) => { e.preventDefault(); if (ready && !run.busy) onDispatch(); }}>
        <Step n={1} title="What is needed" done>
          <div className="chips" role="radiogroup" aria-labelledby="s1">
            {ITEMS.map((it) => (
              <button key={it} type="button" role="radio" aria-checked={item === it} onClick={() => setItem(it)}>
                <Icon name={it} size={16} /><span>{cap(it)}</span>
              </button>
            ))}
          </div>
        </Step>

        <Step n={2} title="Where" done={!!destination}>
          <label className="select">
            <Icon name="pin" />
            <span className="sr">Destination town</span>
            <select value={destination ?? ""} onChange={(e) => setDestination(e.target.value || null)}>
              <option value="">Choose a destination</option>
              {towns.map(([id, n]) => <option key={id} value={id}>{n.name}</option>)}
            </select>
            <Icon name="chevron" />
          </label>
        </Step>

        <Step n={3} title="How much" done={qty > 0}>
          <div className="qty qty-row">
            <input id={qid} type="number" inputMode="numeric" min={1} max={5000} value={qty} aria-label="Quantity in units" onChange={(e) => clamp(Number(e.target.value))} />
            <span className="unit">units</span>
            <input type="range" min={50} max={5000} step={50} value={Math.max(qty, 50)} aria-label="Quantity slider" onChange={(e) => clamp(Number(e.target.value))} />
          </div>
        </Step>

        <button type="submit" className="primary" disabled={!ready || run.busy}>
          {run.busy ? <ShinyText text="Dispatching" color="var(--on-accent)" shineColor="var(--accent-deep)" speed={1.6} /> : "Dispatch relief"}
        </button>
        {!destination && !run.busy && <p className="hint need">Choose a destination to continue.</p>}
      </form>

      {(run.busy || run.events.length > 0) && (
        <div className="run">
          <ol className="pipe" aria-label="Agent progress">
            {STAGES.map((st, i) => <li key={st.key} data-s={run.stages[i]}>{st.label}</li>)}
          </ol>
        </div>
      )}

      <div aria-live="polite" className="sr">{s ? `${s.headline}. ${s.detail}` : ""}</div>
      {s && (
        <div className={`result${s.ok ? "" : " warn"}`}>
          <div aria-hidden="true"><BlurText key={s.headline + run.events.length} text={s.headline} className="r-head" animateBy="words" delay={60} stepDuration={0.3} blur={6} distance={8} direction="bottom" trigger="view" /></div>
          <p>{s.detail}</p>
          <div className="row">
            {run.fresh.slice(0, 3).map((o) => <button key={o.id} type="button" className="btn sm" onClick={() => onOrder(o.id)}>Why {o.id}</button>)}
            <button type="button" className="btn sm" onClick={onTrace}><Icon name="trace" size={14} />Swarm trace</button>
          </div>
          <p className="meta">{run.mode === "adk-swarm" || run.mode === "gemini" ? "Planned by a Gemini agent swarm" : "Planned by the built-in planner"}</p>
        </div>
      )}
      {run.error && <p className="error" role="alert">{run.error}</p>}
    </aside>
  );
}
