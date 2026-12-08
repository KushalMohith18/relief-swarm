import { Icon } from "./Icon";
import type { ScenarioInfo } from "../types";

interface Props { scenarios: ScenarioInfo[]; active: string; onPick: (name: string) => void; onReset: () => void }

/** Scenario drills as a first-class control: pick one, read what it does and what to watch. */
export function Drill({ scenarios, active, onPick, onReset }: Props) {
  const cur = scenarios.find((s) => s.name === active) ?? scenarios[0];
  return (
    <section className="drill" aria-label="Scenario drill">
      <div className="drill-row">
        <span className="drill-t" aria-hidden="true">Drill</span>
        <div className="seg" role="radiogroup" aria-label="Scenario drills">
          {scenarios.map((s) => (
            <button key={s.name} type="button" role="radio" aria-checked={s.name === cur?.name} onClick={() => onPick(s.name)}>{s.title}</button>
          ))}
        </div>
        <button type="button" className="btn ghost" onClick={onReset}><Icon name="undo" />Reset</button>
      </div>
      {cur && (
        <p className="drill-note" aria-live="polite"><span>{cur.description}</span><span className="watch"><b>Watch</b> {cur.watch}</span></p>
      )}
    </section>
  );
}
