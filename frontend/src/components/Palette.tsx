import { useEffect, useMemo, useRef, useState } from "react";
import { Icon, type IconName } from "./Icon";
import { ITEMS, cap } from "../lib";
import type { ThemePref } from "../theme";
import type { Item, ReliefState, ScenarioInfo } from "../types";
import { downloadReport } from "../api";

export interface Command { label: string; hint: string; icon: IconName; run: () => void }

interface Props {
  open: boolean; onClose: () => void;
  state: ReliefState;
  go: (view: "map" | "send" | "triage" | "alerts" | "orders" | "briefing") => void;
  chooseItem: (i: Item) => void; chooseTown: (id: string) => void;
  scenarios: ScenarioInfo[]; scenario: (key: string) => void; reset: () => void;
  openTrace: () => void; setTheme: (t: ThemePref) => void;
}

/** Small Ctrl+K palette: go to a tab, pick supplies or a town, run a simulation. */
export function Palette({ open, onClose, state, go, chooseItem, chooseTown, scenarios, scenario, reset, openTrace, setTheme }: Props) {
  const dlg = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);

  const all = useMemo<Command[]>(() => [
    { label: "Go to Map", hint: "View", icon: "map", run: () => go("map") },
    { label: "Go to Send relief", hint: "View", icon: "truck", run: () => go("send") },
    { label: "Go to Triage", hint: "View", icon: "scale", run: () => go("triage") },
    { label: "Go to Alerts", hint: "View", icon: "bell", run: () => go("alerts") },
    { label: "Go to Orders", hint: "View", icon: "list", run: () => go("orders") },
    { label: "Open briefing", hint: "View", icon: "file", run: () => go("briefing") },
    { label: "Open swarm trace", hint: "View", icon: "trace", run: openTrace },
    ...ITEMS.map((it) => ({ label: `Send ${it}`, hint: "Supplies", icon: it as IconName, run: () => chooseItem(it) })),
    ...Object.entries(state.nodes).map(([id, n]) => ({ label: `Send to ${n.name}`, hint: "Where", icon: "pin" as IconName, run: () => chooseTown(id) })),
    ...scenarios.map((s) => ({ label: `Drill: ${s.title}`, hint: "Scenario", icon: "flask" as IconName, run: () => scenario(s.name) })),
    { label: "Drill: Reset everything", hint: "Scenario", icon: "undo", run: reset },
    { label: "Download report as Markdown", hint: "Export", icon: "download", run: () => { downloadReport("md"); } },
    { label: "Download report as JSON", hint: "Export", icon: "download", run: () => { downloadReport("json"); } },
    { label: "Theme: System", hint: "Display", icon: "monitor", run: () => setTheme("system") },
    { label: "Theme: Light", hint: "Display", icon: "sun", run: () => setTheme("light") },
    { label: "Theme: Dark", hint: "Display", icon: "moon", run: () => setTheme("dark") },
  ], [state, go, chooseItem, chooseTown, scenarios, scenario, reset, openTrace, setTheme]);
  const list = all.filter((c) => c.label.toLowerCase().includes(q.trim().toLowerCase()));

  useEffect(() => {
    const d = dlg.current;
    if (!d) return;
    if (open && !d.open) { setQ(""); setIdx(0); d.showModal(); input.current?.focus(); }
    if (!open && d.open) d.close();
  }, [open]);

  const run = (i: number) => { const c = list[i]; if (!c) return; onClose(); c.run(); };
  const cur = Math.min(idx, Math.max(list.length - 1, 0));

  return (
    <dialog ref={dlg} className="pal" aria-label="Command palette" onClose={onClose} onClick={(e) => { if (e.target === dlg.current) onClose(); }}>
      <div className="pal-in"><Icon name="search" />
        <input ref={input} value={q} role="combobox" aria-expanded="true" aria-controls="pal-list" aria-activedescendant={list.length ? `po${cur}` : undefined}
          aria-label="Search commands" placeholder="Search towns, supplies, drills" autoComplete="off"
          onChange={(e) => { setQ(e.target.value); setIdx(0); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setIdx((cur + 1) % Math.max(list.length, 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setIdx((cur - 1 + list.length) % Math.max(list.length, 1)); }
            else if (e.key === "Enter") { e.preventDefault(); run(cur); }
          }} />
      </div>
      <ul id="pal-list" role="listbox" aria-label="Commands">
        {list.length === 0 && <li className="none">No matching commands</li>}
        {list.map((c, i) => (
          <li key={c.label} id={`po${i}`} role="option" aria-selected={i === cur} onClick={() => run(i)} onPointerMove={() => setIdx(i)}
            ref={(el) => { if (el && i === cur) el.scrollIntoView({ block: "nearest" }); }}>
            <Icon name={c.icon} />{cap(c.label)}<small>{c.hint}</small>
          </li>
        ))}
      </ul>
    </dialog>
  );
}
