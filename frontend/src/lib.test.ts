import { describe, expect, it } from "vitest";
import { cutOffSet, fmtEta, legsOf, situation, summarize, traceLine } from "./lib";
import { makeState } from "./mocks/state";
import type { ReliefState } from "./types";

const base = (): ReliefState => ({
  nodes: {
    IDK: { name: "Idukki", lat: 9.8, lon: 76.9, risk: "low" },
    EKM: { name: "Aluva", lat: 10.1, lon: 76.3, risk: "severe" },
  },
  edges: [], suppliers: {}, vehicles: {}, weather_source: "test", llm: false,
  orders: [{ id: "O1", item: "water", quantity: 1200, supplier: "S", vehicle: "V", destination: "IDK", path: ["KOC", "IDK"], km: 90, eta_hours: 3.6 }],
});

describe("summarize", () => {
  it("writes a plain sentence and names avoided risky towns", () => {
    const s = summarize(base(), new Set(), "water", 1200, "IDK", { mode: "deterministic", events: [], unmet: 0 });
    expect(s.headline).toBe("Sent 1,200 water to Idukki");
    expect(s.detail).toContain("First arrives in 3.6 h");
    expect(s.detail).toContain("Routes avoid Aluva (severe flood risk)");
    expect(s.ok).toBe(true);
  });
  it("reports unmet units and empty dispatches", () => {
    expect(summarize(base(), new Set(["O1"]), "water", 50, "IDK", { mode: "deterministic", events: [], unmet: 50 }).headline).toContain("Nothing could be sent");
    expect(summarize(base(), new Set(), "water", 1500, "IDK", { mode: "deterministic", events: [], unmet: 300 }).detail).toContain("300 units could not be covered");
  });
  it("mentions a drone leg", () => {
    expect(summarize(makeState(), new Set(["O2"]), "medicine", 80, "IDK", { mode: "gemini", events: [], unmet: 0 }).detail).toContain("A drone covers the last leg");
  });
});

describe("situation", () => {
  it("states what is cut off, airborne and short in one sentence", () => {
    const s = situation(makeState());
    expect(s.level).toBe("critical");
    expect(s.sentence).toContain("1 town cut off");
    expect(s.sentence).toContain("1 drone airborne");
    expect(s.sentence).toContain("300 units short");
    expect(s.sentence).toContain("Wind above drone ceiling");
  });
  it("is stable on an empty, calm network", () => {
    const s = situation({ ...base(), nodes: { IDK: { ...base().nodes.IDK, cut_off: false } }, orders: [] });
    expect(s.level).toBe("ok");
    expect(s.sentence).toBe("Network clear. Nothing moving.");
  });
});

describe("tolerating an older backend", () => {
  it("derives cut-off towns from closed roads when cut_off is missing", () => {
    const st = makeState();
    for (const n of Object.values(st.nodes)) delete n.cut_off;
    expect([...cutOffSet(st)]).toEqual(["IDK"]);
  });
  it("rebuilds truck legs from the path", () => {
    expect(legsOf(base().orders[0])).toEqual([{ mode: "truck", from: "KOC", to: "IDK", km: 0, eta_h: 3.6 }]);
  });
  it("formats short ETAs in minutes", () => { expect(fmtEta(0.5)).toBe("30 min"); expect(fmtEta(2.04)).toBe("2 h"); });
  it("writes a plain trace line", () => {
    expect(traceLine({ agent: "route_agent", tool: "plan_route", latency_ms: 1234, status: "fallback", mode: "gemini" })).toBe("Route agent ran plan route with Gemini, fell back to rules in 1,234 ms");
  });
});
