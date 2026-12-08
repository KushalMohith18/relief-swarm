import { useId, useState } from "react";
import { Icon } from "./Icon";
import ShinyText from "./reactbits/ShinyText";
import { ITEMS, cap, fmt, nodeName } from "../lib";
import type { TriageView } from "../hooks/useRelief";
import type { Item, ReliefState, TriageRequest } from "../types";

const MAX = 12;
const URGENCY_WORD = ["", "Routine", "Low", "Medium", "High", "Life-threatening"];

interface Props {
  state: ReliefState;
  view: TriageView;
  prefill: TriageRequest[];
  onRun: (reqs: TriageRequest[]) => void;
  onOrder: (id: string) => void;
  onTrace: () => void;
}

/** Add up to 12 requests, run triage, read who is served and who waits, with the reason. */
export function TriagePanel({ state, view, prefill, onRun, onOrder, onTrace }: Props) {
  const [list, setList] = useState<TriageRequest[]>([]);
  const [dest, setDest] = useState("");
  const [item, setItem] = useState<Item>("water");
  const [qty, setQty] = useState(200);
  const [urg, setUrg] = useState(3);
  const id = useId();
  const towns = Object.entries(state.nodes).sort((a, b) => a[1].name.localeCompare(b[1].name));
  const full = list.length >= MAX;
  const add = () => {
    if (!dest || full) return;
    setList([...list, { destination: dest, item, quantity: Math.min(5000, Math.max(1, qty || 1)), urgency: urg }]);
  };
  const decisions = view.result?.decisions ?? [];
  const served = decisions.filter((d) => d.served).length;

  return (
    <div className="panel">
      <header role="group"><h2>Triage</h2><p className="hint">When stock or vehicles run short, the swarm serves the most urgent first and says why the rest wait.</p></header>

      {prefill.length > 0 && (
        <p className="note"><Icon name="info" size={16} /><span>The drill brought {prefill.length} requests.</span>
          <button type="button" className="btn sm" onClick={() => setList(prefill.slice(0, MAX))}>Load them</button></p>
      )}

      <form className="tri-form" onSubmit={(e) => { e.preventDefault(); add(); }} aria-label="Add a request">
        <label htmlFor={`${id}d`}>Town</label>
        <select id={`${id}d`} value={dest} onChange={(e) => setDest(e.target.value)}>
          <option value="">Choose a town</option>
          {towns.map(([k, n]) => <option key={k} value={k}>{n.name}</option>)}
        </select>
        <label htmlFor={`${id}i`}>Item</label>
        <select id={`${id}i`} value={item} onChange={(e) => setItem(e.target.value as Item)}>{ITEMS.map((it) => <option key={it} value={it}>{cap(it)}</option>)}</select>
        <label htmlFor={`${id}q`}>Units</label>
        <input id={`${id}q`} type="number" inputMode="numeric" min={1} max={5000} value={qty} onChange={(e) => setQty(Number(e.target.value))} className="mono" />
        <span className="lab" id={`${id}u`}>Urgency</span>
        <div className="seg sm urg" role="radiogroup" aria-labelledby={`${id}u`}>
          {[1, 2, 3, 4, 5].map((n) => <button key={n} type="button" role="radio" aria-checked={urg === n} aria-label={`${n}, ${URGENCY_WORD[n]}`} onClick={() => setUrg(n)}>{n}</button>)}
        </div>
        <button type="submit" className="btn solid wide" disabled={!dest || full}><Icon name="plus" />Add request</button>
        {full && <p className="hint wide">Triage takes up to {MAX} requests.</p>}
      </form>

      {list.length > 0 && (
        <section aria-labelledby={`${id}l`}>
          <h3 id={`${id}l`} className="sec-t">Queue, {list.length} of {MAX}</h3>
          <ul className="rows queue">
            {list.map((r, i) => (
              <li key={i}>
                <span className="urg-pill mono" title={URGENCY_WORD[r.urgency]}>U{r.urgency}</span>
                <span className="what"><Icon name={r.item} />{fmt(r.quantity)} {r.item} to <b>{nodeName(state, r.destination)}</b></span>
                <button type="button" className="icon-btn" aria-label={`Remove request ${i + 1}`} onClick={() => setList(list.filter((_, k) => k !== i))}><Icon name="trash" /></button>
              </li>
            ))}
          </ul>
          <button type="button" className="primary" disabled={view.busy} onClick={() => onRun(list)}>
            {view.busy ? <ShinyText text="Ranking" color="var(--on-accent)" shineColor="var(--accent-deep)" speed={1.6} /> : `Run triage on ${list.length}`}
          </button>
        </section>
      )}
      {view.error && <p className="error" role="alert">{view.error}</p>}

      {decisions.length > 0 && (
        <section aria-labelledby={`${id}r`}>
          <h3 id={`${id}r`} className="sec-t">Ranked decisions, {served} served and {decisions.length - served} deferred</h3>
          <ol className="decisions">
            {decisions.map((d, i) => (
              <li key={i} data-served={d.served}>
                <span className="rank mono">{i + 1}</span>
                <div>
                  <p className="d-line"><span className="sev-tag" data-level={d.served ? "ok" : "warn"}><Icon name={d.served ? "ok" : "deferred"} size={14} />{d.served ? "Served" : "Deferred"}</span>
                    <b>{fmt(d.quantity)} {d.item}</b> to {nodeName(state, d.destination)} <span className="mono hint">U{d.urgency}</span></p>
                  <p className="al-detail">{d.reason}</p>
                  {d.order_id && <button type="button" className="btn sm" onClick={() => onOrder(d.order_id!)}>Open order {d.order_id}</button>}
                </div>
              </li>
            ))}
          </ol>
          <button type="button" className="btn" onClick={onTrace}><Icon name="trace" />View swarm trace</button>
        </section>
      )}
    </div>
  );
}
