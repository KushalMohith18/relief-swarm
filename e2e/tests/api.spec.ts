import { request } from "@playwright/test";
import { test, expect } from "./fixtures";

test("security headers and CSP on page and API", async ({ api }) => {
  for (const path of ["/", "/api/state", "/api/health"]) {
    const r = await api.get(path);
    expect(r.status()).toBe(200);
    const h = r.headers();
    expect(h["content-security-policy"]).toContain("default-src 'self'");
    expect(h["content-security-policy"]).toContain("frame-ancestors 'none'");
    expect(h["x-content-type-options"]).toBe("nosniff");
    expect(h["x-frame-options"]).toBe("DENY");
    expect(h["referrer-policy"]).toBe("no-referrer");
    expect(h["x-request-id"]).toMatch(/^[0-9a-f]{16}$/);
  }
});

test("422 on bad input", async ({ api }) => {
  const bad: [string, unknown][] = [
    ["/api/request", { item: "water", quantity: 0, destination: "KTM" }],
    ["/api/request", { item: "gold", quantity: 5, destination: "KTM" }],
    ["/api/request", { item: "water", quantity: 5, destination: "XXX" }],
    ["/api/request", { item: "water", quantity: 5000000, destination: "KTM" }],
    ["/api/triage", { requests: [] }],
    ["/api/scenario", { name: "nope" }],
    ["/api/wind", { kmh: 999 }],
    ["/api/hazard", { node: "KTM", level: "apocalyptic" }],
  ];
  for (const [p, body] of bad) expect((await api.post(p, { data: body })).status(), p + JSON.stringify(body)).toBe(422);
  expect((await api.get("/api/orders/NOPE/brief")).status()).toBe(422);
  expect((await api.get("/api/orders/ORD-999999/brief")).status()).toBe(404);
  expect((await api.get("/api/report?format=xml")).status()).toBe(422);
});

test("413 on oversize body", async ({ api }) => {
  const r = await api.post("/api/request", { data: { item: "water", quantity: 5, destination: "KTM", pad: "x".repeat(5000) } });
  expect(r.status()).toBe(413);
});

test("request lifecycle: dispatch is deterministic, report and brief work", async ({ api }) => {
  const r = await api.post("/api/request", { data: { item: "water", quantity: 100, destination: "KTM", urgency: 3 } });
  expect(r.status()).toBe(200);
  const j = await r.json();
  expect(j.mode).toBe("deterministic");
  expect(j.orders.length).toBeGreaterThan(0);
  const id = j.orders[0].id;
  const b = await (await api.get(`/api/orders/${id}/brief`)).json();
  expect(b.text.length).toBeGreaterThan(10);
  const md = await api.get("/api/report?format=md");
  expect(md.headers()["content-type"]).toContain("text/markdown");
  expect(await md.text()).toContain(id);
  expect(JSON.stringify(await (await api.get("/api/report")).json())).toContain(id);
});

test("idempotency: same Idempotency-Key does not double-dispatch (if supported)", async ({ api }) => {
  const body = { item: "water", quantity: 50, destination: "KTM", urgency: 3 };
  const h = { "Idempotency-Key": "e2e-key-1" };
  const a = await (await api.post("/api/request", { data: body, headers: h })).json();
  const b = await (await api.post("/api/request", { data: body, headers: h })).json();
  expect(a.orders?.[0]?.id).toBe(b.orders?.[0]?.id);
});

test("/api/sitrep if present", async ({ api }) => {
  const r = await api.get("/api/sitrep");
  test.skip(r.status() === 404, "no /api/sitrep endpoint");
  expect(r.status()).toBe(200);
});

// Keep last: exhausts only this test's own client budget (unique X-Forwarded-For per test).
test("429 with Retry-After after hammering mutating endpoints", async ({ api }) => {
  let hit: Awaited<ReturnType<typeof api.post>> | undefined;
  for (let i = 0; i < 60 && !hit; i++) {
    const r = await api.post("/api/clear");
    if (r.status() === 429) hit = r;
  }
  expect(hit, "expected a 429 within 60 calls").toBeTruthy();
  expect(hit!.headers()["retry-after"]).toMatch(/^\d+$/);
  const other = await request.newContext({ baseURL: "http://127.0.0.1:8766", extraHTTPHeaders: { "x-forwarded-for": "10.250.250.250" } });
  expect((await other.post("/api/clear")).status()).toBe(200);
  await other.dispose();
});
