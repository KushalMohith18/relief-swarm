import { test as base, expect, type APIRequestContext } from "@playwright/test";

let n = 0;
const uniqueIp = () => `10.${Math.floor(++n / 250) % 250}.${n % 250}.${Math.floor(Math.random() * 250) + 1}`;

/** Every test gets its own client IP (via X-Forwarded-For, trusted by the test server) and a reset world. */
export const test = base.extend<{ ip: string; api: APIRequestContext }>({
  ip: async ({}, use) => { await use(uniqueIp()); },
  extraHTTPHeaders: async ({ ip }, use) => { await use({ "x-forwarded-for": ip }); },
  api: async ({ playwright, baseURL, ip }, use) => {
    const ctx = await playwright.request.newContext({ baseURL, extraHTTPHeaders: { "x-forwarded-for": ip } });
    expect((await ctx.post("/api/reset")).ok()).toBeTruthy();
    await use(ctx);
    await ctx.dispose();
  },
});
export { expect };

/** Open the app after a reset. */
export async function openApp(page: import("@playwright/test").Page, api: APIRequestContext) {
  await api.post("/api/reset");
  await page.goto("/");
  await expect(page.getByRole("region", { name: "Situation" })).toBeVisible();
}
