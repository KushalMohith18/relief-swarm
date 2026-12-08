import { useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "./Icon";
import { reportUrl } from "../api";
import { THEMES, type ThemePref } from "../theme";

const ICON: Record<ThemePref, IconName> = { system: "monitor", light: "sun", dark: "moon" };

/** System, light or dark. A radio group so each state is announced. */
export function ThemeToggle({ pref, onChange }: { pref: ThemePref; onChange: (p: ThemePref) => void }) {
  return (
    <div className="theme" role="radiogroup" aria-label="Theme">
      {THEMES.map((t) => (
        <button key={t} type="button" role="radio" aria-checked={pref === t} aria-label={t === "system" ? "System theme" : `${t === "light" ? "Light" : "Dark"} theme`} title={`${t[0].toUpperCase()}${t.slice(1)}`} onClick={() => onChange(t)}>
          <Icon name={ICON[t]} />
        </button>
      ))}
    </div>
  );
}

/** Report download straight from the API through plain anchors. */
export function ExportMenu() {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  return (
    <div className="sim" ref={wrap} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>
      <button type="button" className="btn" aria-expanded={open} aria-haspopup="true" aria-label="Report" onClick={() => setOpen(!open)}>
        <Icon name="download" /><span className="long">Report</span>
      </button>
      {open && (
        <div className="pop" role="group" aria-label="Export incident report">
          <p className="pop-note">Incident record: scenario, hazards, wind, orders with legs, alerts and unmet needs. Public data only.</p>
          <ul>
            <li><a className="pop-link" href={reportUrl("md")} download="relief-report.md" onClick={() => setOpen(false)}><Icon name="file" size={18} /><span><b>Markdown</b><small>Readable record for the log</small></span></a></li>
            <li><a className="pop-link" href={reportUrl("json")} download="relief-report.json" onClick={() => setOpen(false)}><Icon name="file" size={18} /><span><b>JSON</b><small>Full structured record</small></span></a></li>
          </ul>
        </div>
      )}
    </div>
  );
}
