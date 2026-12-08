import { useState } from "react";
import { Icon } from "./Icon";
import { SevBadge, StatusBadge } from "./Badges";
import { ITEMS, cap, fmt, fmtEta, fmtTime, legsOf, nodeName, statusOf } from "../lib";
import type { Item, ReliefState } from "../types";

/** Autonomous re-plan events, newest first. Choosing one focuses its order on the map. */
export function AlertsPanel({ state, onOrder }: { state: ReliefState; onOrder: (id: string) => void }) {
  const alerts = state.alerts ?? [];
  const needs = state.needs ?? [];
  return (
    <div className="panel">
      <header role="group"><h2>Alerts</h2><p className="hint">The swarm re-plans on its own when a road, risk or wind change hits an order in transit.</p></header>
      {alerts.length === 0 ? <p className="empty">No alerts. Orders in transit are on their planned routes.</p> : (
        <div role="log" aria-live="polite" aria-relevant="additions" aria-label="Alert feed"><ol className="alerts">
          {alerts.map((a) => (
            <li key={a.id} data-level={a.severity}>
              <div className="al-head"><SevBadge severity={a.severity} /><time className="mono hint" dateTime={a.at}>{fmtTime(a.at)}</time></div>
              <p className="al-title">{a.title}</p>
              <p className="al-detail">{a.detail}</p>
              {a.order_id && state.orders.some((o) => o.id === a.order_id) && (
                <button type="button" className="btn sm" onClick={() => onOrder(a.order_id!)}>Focus order {a.order_id}</button>
              )}
            </li>
          ))}
        </ol></div>
      )}
      <section aria-labelledby="needs-h">
        <h3 id="needs-h" className="sec-t">Unmet needs</h3>
        {needs.length === 0 ? <p className="empty">Every request so far is covered.</p> : (
          <ul className="rows needs">
            {needs.map((n, i) => (
              <li key={i}><span className="what"><Icon name={n.item} />{cap(n.item)}</span><span>{nodeName(state, n.node)}</span><span className="mono">{fmt(n.short_units)} short</span></li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

/** What is moving: orders, drones and depot stock. */
export function OrdersPanel({ state, onOpen, onTown, onTrace }: { state: ReliefState; onOpen: (id: string) => void; onTown: (id: string) => void; onTrace: () => void }) {
  const [item, setItem] = useState<Item>("water");
  const list = [...state.orders].reverse();
  const drones = state.drones ?? [];
  const rows = Object.values(state.suppliers).map((s) => [s, s.stock[item]] as const).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...rows.map((r) => r[1]), 1);
  return (
    <div className="panel">
      <header role="group"><h2>Orders</h2><p className="hint">{list.length ? `${list.length} dispatched, newest first` : "Nothing dispatched yet"}</p>
        <button type="button" className="btn sm trace-link" onClick={onTrace}><Icon name="trace" size={14} />Swarm trace</button></header>
      {list.length === 0 ? <p className="empty">Send relief and it will appear here.</p> : (
        <ul className="orders">
          {list.map((o) => {
            const drone = legsOf(o).some((l) => l.mode === "drone");
            return (
              <li key={o.id}>
                <button type="button" className="order-row" onClick={() => onOpen(o.id)} aria-label={`Open order ${o.id}, ${o.quantity} ${o.item} to ${nodeName(state, o.destination)}`}>
                  <span className="mono id">{o.id}</span>
                  <span className="what"><Icon name={o.item} />{fmt(o.quantity)} {o.item} to <b>{nodeName(state, o.destination)}</b></span>
                  <span className="o-meta"><StatusBadge status={statusOf(o)} />{drone && <span className="hint"><Icon name="drone" size={14} /> drone leg</span>}<span className="mono hint">{fmtEta(o.eta_hours)}</span></span>
                </button>
              </li>
            );
          })}
        </ul>
      )}

      <section aria-labelledby="dr-h">
        <h3 id="dr-h" className="sec-t">Drones</h3>
        {drones.length === 0 ? <p className="empty">No drone data from this server.</p> : (
          <ul className="rows drones">
            {drones.map((d) => (
              <li key={d.id}>
                <span className="what"><Icon name="drone" />{d.name}</span>
                <span className="hint">{nodeName(state, d.base)}</span>
                <span className="drone-st" data-s={d.status}>{cap(d.status)}</span>
                <span className="mono">{Math.round(d.battery_pct)}%<span className="sr"> battery</span></span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <details className="stock-d">
        <summary><Icon name="chevron" size={14} />Depot stock</summary>
        <div className="chips" role="radiogroup" aria-label="Item">
          {ITEMS.map((it) => <button key={it} type="button" role="radio" aria-checked={item === it} onClick={() => setItem(it)}><Icon name={it} /><span>{cap(it)}</span></button>)}
        </div>
        <ul className="rows bars">
          {rows.map(([s, q]) => (
            <li key={s.name}>
              <button type="button" className="link" onClick={() => onTown(s.node)}>{s.name}</button>
              <div className="bar"><i style={{ width: `${(q / max) * 100}%` }} /></div>
              <span className="mono">{fmt(q)}</span>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
