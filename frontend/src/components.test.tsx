import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import { AlertsPanel, OrdersPanel } from "./components/Panels";
import { Drill } from "./components/Drill";
import { ThemeToggle } from "./components/HeaderControls";
import { MapView } from "./components/MapView";
import { OrderDrawer } from "./components/OrderDrawer";
import { SituationBar } from "./components/SituationBar";
import { TraceDrawer } from "./components/TraceDrawer";
import { TriagePanel } from "./components/TriagePanel";
import { FALLBACK_SCENARIOS } from "./lib";
import { makeState, triageResult } from "./mocks/state";
import { applyPref, readPref } from "./theme";

const check = async (el: Element) => {
  // jsdom has no layout, so colour contrast is covered by the token pairs in styles.css, not here.
  const res = await axe(el as HTMLElement, { rules: { "color-contrast": { enabled: false } } });
  expect(res.violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
};
const themes = ["light", "dark"] as const;
const inTheme = (t: (typeof themes)[number]) => document.documentElement.setAttribute("data-theme", t);
const noop = () => {};
const fetchCalls = () => (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.map((c) => String(c[0]));

function mockApi(extra: Record<string, unknown> = {}) {
  const state = makeState();
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    const path = String(url).split("?")[0];
    const body = extra[path] ?? (path === "/api/state" ? state : path === "/api/scenarios" ? FALLBACK_SCENARIOS : path.endsWith("/brief") ? { text: "Take NH85 to Kottayam, then hand over to drone D1.", lang_used: "en" } : {});
    return { ok: true, status: 200, json: async () => body } as Response;
  }));
}

describe("SituationBar", () => {
  it("shows the status sentence with severity as icon, word and text", () => {
    render(<SituationBar state={makeState()} onWind={noop} />);
    const region = screen.getByRole("region", { name: "Situation" });
    expect(within(region).getByText("Critical")).toBeTruthy();
    expect(region.textContent).toContain("1 town cut off.");
    expect(region.querySelector("svg")).toBeTruthy();
  });
  it("clears the wind override back to live data", async () => {
    const onWind = vi.fn();
    render(<SituationBar state={makeState()} onWind={onWind} />);
    await userEvent.click(screen.getByRole("button", { name: /52 km\/h/ }));
    await userEvent.click(screen.getByRole("button", { name: "Use live data" }));
    expect(onWind).toHaveBeenCalledWith(null);
  });
  for (const t of themes) it(`has no axe violations in ${t}`, async () => {
    inTheme(t);
    const { container } = render(<SituationBar state={makeState()} onWind={noop} />);
    await check(container);
  });
});

describe("Drill", () => {
  it("offers the scenarios, shows what to watch and reports the pick", async () => {
    const onPick = vi.fn();
    const { container } = render(<Drill scenarios={FALLBACK_SCENARIOS} active="live" onPick={onPick} onReset={noop} />);
    expect(screen.getAllByRole("radio")).toHaveLength(5);
    expect(container.textContent).toContain("Watch");
    await userEvent.click(screen.getByRole("radio", { name: "Triage crunch" }));
    expect(onPick).toHaveBeenCalledWith("triage_crunch");
    await check(container);
  });
});

describe("MapView", () => {
  it("draws truck and drone legs, marks cut-off towns and lets a keyboard select a town", () => {
    const onSelect = vi.fn();
    const { container } = render(<MapView state={makeState()} selected={null} destination={null} onSelect={onSelect} focusOrder={null} onOrder={noop} />);
    expect(container.querySelectorAll(".leg.truck").length).toBeGreaterThan(0);
    expect(container.querySelectorAll(".leg.drone").length).toBe(1);
    expect(container.querySelector(".n-cut")).toBeTruthy();
    const town = screen.getByRole("button", { name: /Idukki, high flood risk, cut off by road/ });
    town.focus();
    fireEvent.keyDown(town, { key: "Enter" });
    expect(onSelect).toHaveBeenCalledWith("IDK");
  });
  it("offers the same towns as a text table", async () => {
    const { container } = render(<MapView state={makeState()} selected={null} destination={null} onSelect={noop} focusOrder={null} onOrder={noop} />);
    await userEvent.click(screen.getByRole("button", { name: "Table" }));
    const table = screen.getByRole("table");
    expect(within(table).getByText("Cut off")).toBeTruthy();
    expect(within(table).getAllByRole("row")).toHaveLength(5);
    await check(container);
  });
  for (const t of themes) it(`map view has no axe violations in ${t}`, async () => {
    inTheme(t);
    const { container } = render(<MapView state={makeState()} selected="IDK" destination="IDK" onSelect={noop} focusOrder="O1" onOrder={noop} />);
    await check(container);
  });
  it("still renders for an older backend without legs, wind or cut_off", () => {
    const st = makeState();
    delete st.wind; delete st.drones; delete st.alerts; delete st.needs;
    st.orders = st.orders.map((o) => ({ ...o, legs: undefined, status: undefined, explain: undefined }));
    for (const n of Object.values(st.nodes)) delete n.cut_off;
    const { container } = render(<MapView state={st} selected={null} destination={null} onSelect={noop} focusOrder={null} onOrder={noop} />);
    expect(container.querySelectorAll(".leg").length).toBe(2);
  });
});

describe("Alerts and orders", () => {
  it("lists alerts with severity words and focuses the order", async () => {
    const onOrder = vi.fn();
    const { container } = render(<AlertsPanel state={makeState()} onOrder={onOrder} />);
    expect(screen.getByRole("log", { name: "Alert feed" })).toBeTruthy();
    expect(screen.getByText("Critical")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Focus order O1" }));
    expect(onOrder).toHaveBeenCalledWith("O1");
    expect(container.textContent).toContain("300 short");
    for (const t of themes) { inTheme(t); await check(container); }
  });
  it("shows status words and drone legs in the order list", async () => {
    const onOpen = vi.fn();
    const { container } = render(<OrdersPanel state={makeState()} onOpen={onOpen} onTown={noop} onTrace={noop} />);
    expect(screen.getByText("At risk")).toBeTruthy();
    expect(screen.getByText(/drone leg/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Open order O1/ }));
    expect(onOpen).toHaveBeenCalledWith("O1");
    await check(container);
  });
});

describe("TriagePanel", () => {
  it("builds a queue, runs triage and ranks decisions with reasons", async () => {
    const onRun = vi.fn();
    const idle = { busy: false, result: null, error: null };
    const { container, rerender } = render(<TriagePanel state={makeState()} view={idle} prefill={[]} onRun={onRun} onOrder={noop} onTrace={noop} />);
    await userEvent.selectOptions(screen.getByLabelText("Town"), "IDK");
    await userEvent.click(screen.getByRole("radio", { name: /5, Life-threatening/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add request" }));
    await userEvent.click(screen.getByRole("button", { name: "Run triage on 1" }));
    expect(onRun).toHaveBeenCalledWith([{ destination: "IDK", item: "water", quantity: 200, urgency: 5 }]);
    rerender(<TriagePanel state={makeState()} view={{ busy: false, result: triageResult, error: null }} prefill={[]} onRun={onRun} onOrder={noop} onTrace={noop} />);
    expect(screen.getByText("Served")).toBeTruthy();
    expect(screen.getByText("Deferred")).toBeTruthy();
    expect(screen.getByText("Depot water is committed to higher urgency")).toBeTruthy();
    for (const t of themes) { inTheme(t); await check(container); }
  });
  it("loads prefilled drill requests", async () => {
    const prefill = [{ destination: "EKM", item: "food" as const, quantity: 500, urgency: 4 }];
    render(<TriagePanel state={makeState()} view={{ busy: false, result: null, error: null }} prefill={prefill} onRun={noop} onOrder={noop} onTrace={noop} />);
    await userEvent.click(screen.getByRole("button", { name: "Load them" }));
    expect(screen.getByRole("button", { name: "Run triage on 1" })).toBeTruthy();
  });
});

describe("Drawers", () => {
  it("explains the route, rejected alternatives and switches brief language", async () => {
    mockApi();
    const state = makeState();
    const { container } = render(<OrderDrawer state={state} order={state.orders[0]} onClose={noop} onShow={noop} />);
    expect(screen.getByText("Truck to Kottayam then drone to Idukki")).toBeTruthy();
    expect(screen.getByText("closed road KTM-IDK")).toBeTruthy();
    await waitFor(() => expect(screen.getByText(/Take NH85/)).toBeTruthy());
    await userEvent.click(screen.getByRole("radio", { name: "Malayalam" }));
    await waitFor(() => expect(fetchCalls().some((u) => u.includes("lang=ml"))).toBe(true));
    for (const t of themes) { inTheme(t); await check(container); }
  });
  it("tells the user when the brief endpoint is missing", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 404, json: async () => ({ detail: "Not Found" }) }) as Response));
    const state = makeState();
    render(<OrderDrawer state={state} order={state.orders[1]} onClose={noop} onShow={noop} />);
    await waitFor(() => expect(screen.getByText(/not available from this server/)).toBeTruthy());
    expect(screen.getByText(/did not record a reason/)).toBeTruthy();
  });
  it("closes on Escape", () => {
    mockApi();
    const onClose = vi.fn();
    const state = makeState();
    render(<OrderDrawer state={state} order={state.orders[0]} onClose={onClose} onShow={noop} />);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });
  it("shows per-agent trace rows, tokens and plain lines", async () => {
    const { container } = render(<TraceDrawer trace={{ source: "triage", steps: triageResult.trace!, mode: "fallback", events: [] }} onClose={noop} />);
    expect(screen.getByRole("table")).toBeTruthy();
    expect(screen.getByText("310 / 42")).toBeTruthy();
    expect(screen.getByText(/Triage agent ran rank requests with built-in rules, done in 12 ms/)).toBeTruthy();
    for (const t of themes) { inTheme(t); await check(container); }
  });
  it("offers a sample dispatch instead of a dead end when there is no history", async () => {
    const onSample = vi.fn();
    const { container } = render(<TraceDrawer trace={null} history={[]} onSample={onSample} onClose={noop} />);
    expect(screen.getByText(/No runs yet/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Run a sample dispatch" }));
    expect(onSample).toHaveBeenCalled();
    await check(container);
  });
  it("shows the newest server history on a fresh load and lets the user pick another run", async () => {
    const mk = (id: string, source: "dispatch" | "triage", summary: string, tool: string) => ({
      run_id: id, source, at: "2026-12-08T09:30:00+00:00", mode: "deterministic", summary,
      trace: [{ agent: "dispatch_agent", tool, latency_ms: 5, status: "ok" as const, mode: "fallback" as const }], events: [],
    });
    const history = [mk("RUN-2", "triage", "3 requests ranked", "rank_requests"), mk("RUN-1", "dispatch", "100 water to IDK", "plan_route")];
    const { container } = render(<TraceDrawer trace={null} history={history} onClose={noop} />);
    expect(screen.getAllByText("rank_requests").length).toBeGreaterThan(0);
    const sel = screen.getByRole("combobox", { name: /Recent runs/ });
    expect(within(sel).getAllByRole("option")).toHaveLength(2);
    await userEvent.selectOptions(sel, "RUN-1");
    expect(screen.getAllByText("plan_route").length).toBeGreaterThan(0);
    await check(container);
  });
  it("prefers the live session run over history", () => {
    const live = { source: "dispatch" as const, steps: triageResult.trace!, mode: "fallback", events: [] };
    render(<TraceDrawer trace={live} history={[]} onClose={noop} />);
    expect(screen.getByRole("table")).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull();
  });
});

describe("Theme", () => {
  it("offers system, light and dark and persists the choice", async () => {
    const onChange = vi.fn((p) => applyPref(p));
    render(<ThemeToggle pref="system" onChange={onChange} />);
    expect(screen.getAllByRole("radio").map((r) => r.getAttribute("aria-label"))).toEqual(["System theme", "Light theme", "Dark theme"]);
    await userEvent.click(screen.getByRole("radio", { name: "Dark theme" }));
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(readPref()).toBe("dark");
    applyPref("system");
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    expect(readPref()).toBe("system");
  });
});

describe("App", () => {
  for (const t of themes) it(`renders the console with no axe violations in ${t}`, async () => {
    mockApi();
    inTheme(t);
    const { container } = render(<App />);
    await screen.findByRole("region", { name: "Situation" });
    expect(screen.getByRole("main")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Skip to main content" })).toBeTruthy();
    await check(container);
  });
  it("keeps the 3-step flow and reaches triage, alerts and trace in one click", async () => {
    mockApi();
    render(<App />);
    await screen.findByRole("region", { name: "Situation" });
    expect(screen.getByRole("heading", { name: /What is needed/ })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^Alerts/ }));
    expect(screen.getByRole("log", { name: "Alert feed" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Triage" }));
    expect(screen.getByRole("heading", { name: "Triage" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /Swarm trace/ }));
    expect(screen.getByRole("dialog", { name: "Swarm trace" })).toBeTruthy();
  });
  it("loads a drill through the API", async () => {
    mockApi({ "/api/scenario": { ok: true, scenario: { name: "monsoon_surge", title: "Monsoon surge" } } });
    render(<App />);
    await screen.findByRole("region", { name: "Situation" });
    await userEvent.click(screen.getByRole("radio", { name: "Monsoon surge" }));
    await waitFor(() => expect(fetchCalls().includes("/api/scenario")).toBe(true));
  });
});
