import AxeBuilder from "@axe-core/playwright";
import { test, expect, openApp } from "./fixtures";

async function scan(page: import("@playwright/test").Page, label: string) {
  await page.waitForTimeout(500); // let the 200 ms drawer/panel entrance animation finish so axe sees final colours
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  const lines = r.violations.map((v) => `${v.id} [${v.impact}] ${v.help}\n` + v.nodes.slice(0, 6).map((n) => `   ${n.target.join(" ")} :: ${(n.any[0]?.message ?? n.failureSummary ?? "").split("\n")[0]}`).join("\n"));
  expect(r.violations, `${label}\n${lines.join("\n")}`).toEqual([]);
}

for (const theme of ["light", "dark"] as const) {
  const radio = `${theme === "dark" ? "Dark" : "Light"} theme`;
  test(`axe: main view, ${theme} theme`, async ({ page, api }) => {
    await page.emulateMedia({ colorScheme: theme });
    await openApp(page, api);
    await page.getByRole("radio", { name: radio }).click();
    await scan(page, `send view ${theme}`);
  });
  test(`axe: triage, alerts, orders and drawers, ${theme} theme`, async ({ page, api }) => {
    await openApp(page, api);
    await page.getByRole("radio", { name: radio }).click();
    await page.getByRole("radio", { name: "Monsoon surge", exact: true }).click();
    await page.getByLabel("Destination town").selectOption({ label: "Kottayam" });
    await page.getByRole("button", { name: "Dispatch relief" }).click();
    await expect(page.locator(".result")).toBeVisible({ timeout: 20_000 });
    await scan(page, `after dispatch ${theme}`);
    for (const v of ["Triage", "Alerts", "Orders"]) {
      await page.getByRole("button", { name: new RegExp(`^${v}`) }).click();
      await scan(page, `${v} ${theme}`);
    }
    await page.getByRole("button", { name: /Open order ORD-/ }).first().click();
    await expect(page.getByRole("dialog", { name: /Order/ })).toBeVisible();
    await scan(page, `order drawer ${theme}`);
  });
}
