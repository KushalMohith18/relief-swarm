import { useCallback, useEffect, useState } from "react";
import { Briefing } from "./components/Briefing";
import { Drill } from "./components/Drill";
import { ExportMenu, ThemeToggle } from "./components/HeaderControls";
import { Icon, type IconName } from "./components/Icon";
import { MapView } from "./components/MapView";
import { OrderDrawer } from "./components/OrderDrawer";
import { Palette } from "./components/Palette";
import { AlertsPanel, OrdersPanel } from "./components/Panels";
import { RequestPanel } from "./components/RequestPanel";
import { SituationBar } from "./components/SituationBar";
import { TownPanel } from "./components/TownPanel";
import { TraceDrawer } from "./components/TraceDrawer";
import { TriagePanel } from "./components/TriagePanel";
import { useRelief } from "./hooks/useRelief";
import { applyPref, readPref, type ThemePref } from "./theme";
import type { Item } from "./types";

export type View = "map" | "send" | "triage" | "alerts" | "orders" | "briefing";
const VIEWS: { key: View; label: string; icon: IconName }[] = [
  { key: "map", label: "Map", icon: "map" },
  { key: "send", label: "Send", icon: "truck" },
  { key: "triage", label: "Triage", icon: "scale" },
  { key: "alerts", label: "Alerts", icon: "bell" },
  { key: "orders", label: "Orders", icon: "list" },
  { key: "briefing", label: "Briefing", icon: "file" },
];
const phone = () => window.matchMedia?.("(max-width: 640px)").matches ?? false;

export default function App() {
  const r = useRelief();
  const { state } = r;
  const [view, setView] = useState<View>("send");
  const [item, setItem] = useState<Item>("water");
  const [qty, setQty] = useState(1200);
  const [dest, setDest] = useState<string | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [focusOrder, setFocusOrder] = useState<string | null>(null);
  const [drawer, setDrawer] = useState<{ kind: "order"; id: string } | { kind: "trace" } | null>(null);
  const [pal, setPal] = useState(false);
  const [pref, setPref] = useState<ThemePref>(readPref);

  const changeTheme = useCallback((p: ThemePref) => { applyPref(p); setPref(p); }, []);
  const pickTown = useCallback((id: string) => { setDest(id); setSel(id); setFocusOrder(null); }, []);
  const go = useCallback((v: View) => { setView(v); if (v !== "map") setSel(null); }, []);
  const openOrder = useCallback((id: string) => { setFocusOrder(id); setDrawer({ kind: "order", id }); if (phone()) setView("map"); }, []);
  const openTrace = useCallback(() => setDrawer({ kind: "trace" }), []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = /INPUT|SELECT|TEXTAREA/.test((document.activeElement as HTMLElement | null)?.tagName ?? "");
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPal(true); }
      else if (e.key === "/" && !typing && !pal) { e.preventDefault(); setPal(true); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [pal]);

  if (!state) {
    return (
      <div className="app">
        <header className="top"><div className="brand"><span className="mark" aria-hidden="true" /><h1>Relief Swarm</h1></div></header>
        <main id="main" className="skeleton" aria-busy={!r.loadError}>
          {r.loadError ? (
            <div role="alert" className="boot"><div><p>Could not reach the relief service: {r.loadError}</p><button type="button" className="btn solid" onClick={r.retry}>Try again</button></div></div>
          ) : (
            <>
              <p role="status" className="sk-note">Loading relief network. Fetching live weather, this can take a few seconds.</p>
              <div className="sk sk-bar" aria-hidden="true" /><div className="sk sk-map" aria-hidden="true" /><div className="sk sk-panel" aria-hidden="true" />
            </>
          )}
        </main>
      </div>
    );
  }

  const alertCount = state.alerts?.length ?? 0;
  const order = drawer?.kind === "order" ? state.orders.find((o) => o.id === drawer.id) : undefined;
  const scenario = (name: string) => {
    setFocusOrder(null); setDrawer(null);
    void r.runScenario(name).then(() => { if (name === "triage_crunch") setView("triage"); });
  };

  return (
    <div className="app" data-drawer={drawer ? "open" : undefined}>
      <a className="skip" href="#main">Skip to main content</a>
      <header className="top">
        <div className="brand"><span className="mark" aria-hidden="true" /><h1>Relief Swarm</h1><span className="sr"> operations</span><small className="long">Kerala flood operations</small></div>
        <div className="top-r">
          <button type="button" className="btn trace-btn" onClick={openTrace}><Icon name="trace" /><span className="lbl">Swarm trace</span></button>
          <button type="button" className="btn brief-btn" onClick={() => go("briefing")}><Icon name="file" /><span className="lbl">Briefing</span></button>
          <ExportMenu />
          <button type="button" className="btn cmd" onClick={() => setPal(true)} aria-label="Open command palette (Ctrl+K)"><Icon name="search" /><kbd>Ctrl K</kbd></button>
          <ThemeToggle pref={pref} onChange={changeTheme} />
        </div>
      </header>

      {r.offline && (
        <div className="offline" role="alert"><Icon name="alert" size={16} /><span>Connection lost, retrying. Figures below may be out of date.</span>
          <button type="button" className="btn sm" onClick={r.retry}>Retry now</button></div>
      )}
      <main id="main" tabIndex={-1}>
        <SituationBar state={state} onWind={(k) => void r.setWind(k)} />
        <Drill scenarios={r.scenarios} active={state.scenario?.name ?? "live"} onPick={scenario} onReset={() => { setFocusOrder(null); setDrawer(null); setSel(null); setDest(null); void r.resetAll(); }} />

        <div className="home" data-view={view}>
          <div className="map-col">
            <MapView state={state} selected={sel} destination={dest} onSelect={pickTown} focusOrder={focusOrder} onOrder={openOrder} />
            {sel && <TownPanel state={state} id={sel} onClose={() => setSel(null)} setRisk={r.setRisk} toggleRoad={r.toggleRoad} onSend={() => go("send")} />}
          </div>

          <nav className="views" aria-label="Sections">
            {VIEWS.map((v) => (
              <button key={v.key} type="button" data-v={v.key} aria-current={view === v.key ? "page" : undefined} onClick={() => go(v.key)}>
                <Icon name={v.icon} size={20} /><span>{v.label}</span>
                {v.key === "alerts" && alertCount > 0 && <span className="count mono">{alertCount}<span className="sr"> alerts</span></span>}
              </button>
            ))}
          </nav>

          <div className="rail">
            {(view === "send" || view === "map") && (
              <RequestPanel state={state} item={item} setItem={setItem} destination={dest} setDestination={(id) => { setDest(id); setSel(id); }} qty={qty} setQty={setQty} run={r.run}
                onDispatch={() => { if (dest) { setFocusOrder(null); void r.dispatch(item, qty, dest); } }} onTrace={openTrace} onOrder={openOrder} />
            )}
            {view === "triage" && <TriagePanel state={state} view={r.triage} prefill={r.prefill} onRun={(q) => void r.runTriage(q)} onOrder={openOrder} onTrace={openTrace} />}
            {view === "alerts" && <AlertsPanel state={state} onOrder={openOrder} />}
            {view === "briefing" && <Briefing />}
            {view === "orders" && <OrdersPanel state={state} onOpen={openOrder} onTown={(id) => { pickTown(id); if (phone()) setView("map"); }} onTrace={openTrace} />}
          </div>
        </div>
      </main>

      {drawer?.kind === "order" && order && (
        <OrderDrawer key={order.id} state={state} order={order} onClose={() => setDrawer(null)} onShow={() => { setFocusOrder(order.id); if (phone()) { setDrawer(null); setView("map"); } }} />
      )}
      {drawer?.kind === "trace" && <TraceDrawer trace={r.trace} history={state.trace_history ?? []} busy={r.run.busy} onSample={() => {
        const towns = Object.entries(state.nodes);
        const pick = towns.find(([, n]) => n.risk === "severe" || n.risk === "high") ?? towns[0];
        if (pick) void r.dispatch("water", 100, pick[0]);
      }} onClose={() => setDrawer(null)} />}

      <div className="toast" role="status" aria-live="polite">{r.toast}</div>
      <Palette open={pal} onClose={() => setPal(false)} state={state} go={go} chooseItem={setItem} chooseTown={pickTown} scenarios={r.scenarios} scenario={scenario}
        reset={() => void r.resetAll()} openTrace={openTrace} setTheme={changeTheme} />
    </div>
  );
}
