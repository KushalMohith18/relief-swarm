import { useEffect, useState } from "react";
import { Drawer } from "./Drawer";
import { Icon } from "./Icon";
import { StatusBadge } from "./Badges";
import { api } from "../api";
import { cap, fmt, fmtEta, legsOf, nodeName, statusOf } from "../lib";
import type { Order, ReliefState } from "../types";

const TAGS: Record<string, string> = { en: "en-IN", ml: "ml-IN", hi: "hi-IN" };
const canSpeak = () => typeof window !== "undefined" && "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";

export function mapsUrl(state: ReliefState, from: string, to: string): string | null {
  const a = state.nodes[from], b = state.nodes[to];
  if (!a || !b) return null;
  return `https://www.google.com/maps/dir/?api=1&origin=${a.lat},${a.lon}&destination=${b.lat},${b.lon}&travelmode=driving`;
}

const LANGS = [["en", "English"], ["ml", "Malayalam"], ["hi", "Hindi"]] as const;

function Brief({ id }: { id: string }) {
  const [lang, setLang] = useState<string>("en");
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState(false);
  useEffect(() => {
    let live = true;
    setText(""); setNote(""); setErr(false);
    api.brief(id, lang).then((r) => {
      if (!live) return;
      const b = typeof r === "string" ? { text: r } : r;
      setText(b.text ?? "");
      if (b.lang_used && b.lang_used !== lang) setNote(`Shown in ${b.lang_used === "en" ? "English" : b.lang_used}, translation was unavailable`);
    }).catch(() => { if (live) setErr(true); });
    return () => { live = false; };
  }, [id, lang]);
  return (
    <section className="d-sec" aria-labelledby="brief-h">
      <h3 id="brief-h">Driver brief</h3>
      <div className="seg sm" role="radiogroup" aria-label="Brief language">
        {LANGS.map(([k, l]) => <button key={k} type="button" role="radio" aria-checked={lang === k} onClick={() => setLang(k)}>{l}</button>)}
      </div>
      {err ? <p className="hint">Driver brief is not available from this server.</p> : <p className="brief" lang={lang}>{text || "Loading"}</p>}
      {note && <p className="hint">{note}</p>}
      {text && canSpeak() && (
        <button type="button" className="btn sm" onClick={() => {
          const u = new SpeechSynthesisUtterance(text);
          u.lang = TAGS[lang] ?? "en-IN";
          window.speechSynthesis.cancel(); window.speechSynthesis.speak(u);
        }}><Icon name="trace" size={14} />Listen</button>
      )}
    </section>
  );
}

export function OrderDrawer({ state, order, onClose, onShow }: { state: ReliefState; order: Order; onClose: () => void; onShow: () => void }) {
  const legs = legsOf(order);
  const name = (r: string) => nodeName(state, r);
  return (
    <Drawer title={`Order ${order.id}`} onClose={onClose}>
      <p className="d-lead">{fmt(order.quantity)} {order.item} to <b>{name(order.destination)}</b></p>
      <p className="d-meta"><StatusBadge status={statusOf(order)} /><span className="mono">{fmtEta(order.eta_hours)}</span>{order.urgency ? <span>Urgency {order.urgency} of 5</span> : null}</p>
      {order.hold_reason && <p className="note warn"><Icon name="alert" size={16} />{order.hold_reason}</p>}
      <button type="button" className="btn" onClick={onShow}><Icon name="map" />Show on map</button>

      <section className="d-sec" aria-labelledby="legs-h">
        <h3 id="legs-h">Legs</h3>
        <ol className="legs">
          {legs.map((l, i) => (
            <li key={i}>
              <span className="leg-mode"><Icon name={l.mode === "drone" ? "drone" : "truck"} />{cap(l.mode)}</span>
              <span>{name(l.from)} to {name(l.to)}</span>
              <span className="mono">{l.km ? `${l.km} km` : ""}{l.km && l.eta_h ? " · " : ""}{l.eta_h ? fmtEta(l.eta_h) : ""}</span>
              {l.note && <span className="hint leg-note">{l.note}</span>}
              {l.mode === "truck" && mapsUrl(state, l.from, l.to) && (
                <a className="btn sm leg-map" href={mapsUrl(state, l.from, l.to)!} target="_blank" rel="noopener noreferrer" aria-label={`Open ${name(l.from)} to ${name(l.to)} in Google Maps`}>Open in Google Maps</a>
              )}
            </li>
          ))}
        </ol>
      </section>

      <section className="d-sec" aria-labelledby="why-h">
        <h3 id="why-h">Why this route</h3>
        {order.explain ? (
          <>
            <p className="why"><Icon name="ok" size={16} />{order.explain.chosen}</p>
            {order.explain.rejected.length > 0 && (
              <ul className="rej" aria-label="Rejected alternatives">
                {order.explain.rejected.map((r, i) => <li key={i}><Icon name="deferred" size={16} /><span><b>{r.route}</b><br />{r.reason}</span></li>)}
              </ul>
            )}
          </>
        ) : <p className="hint">This server did not record a reason for the route. Path: {order.path.map(name).join(", ")}.</p>}
      </section>

      <Brief id={order.id} />
    </Drawer>
  );
}
