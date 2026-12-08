import { test, expect, openApp } from "./fixtures";

async function dispatchOne(page: import("@playwright/test").Page) {
  await page.getByLabel("Destination town").selectOption({ label: "Kottayam" });
  await page.getByRole("button", { name: "Dispatch relief" }).click();
  await expect(page.locator(".result")).toBeVisible({ timeout: 20_000 });
}

test("alerts feed and order drawer explain the route", async ({ page, api }) => {
  await openApp(page, api);
  await page.getByRole("radio", { name: "Monsoon surge", exact: true }).click();
  await dispatchOne(page);
  await page.getByRole("button", { name: /^Alerts/ }).click();
  await expect(page.getByRole("log", { name: "Alert feed" })).toBeVisible();
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await page.locator(".result").getByRole("button", { name: /^Why ORD-/ }).first().click();
  const dlg = page.getByRole("dialog", { name: /Order ORD-/ });
  await expect(dlg).toBeVisible();
  await expect(dlg.getByRole("heading", { name: "Why this route" })).toBeVisible();
  await expect(dlg.getByRole("heading", { name: "Legs" })).toBeVisible();
  await expect(dlg.locator(".why")).not.toBeEmpty();
  await expect(dlg.locator(".brief")).not.toHaveText("Loading", { timeout: 10_000 });
});

test("swarm trace drawer lists agent steps", async ({ page, api }) => {
  await openApp(page, api);
  await page.getByRole("button", { name: "Swarm trace" }).first().click();
  const dlg = page.getByRole("dialog", { name: "Swarm trace" });
  await expect(dlg).toContainText("Dispatch relief or run triage");
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  await dispatchOne(page);
  await page.getByRole("button", { name: "Swarm trace" }).first().click();
  await expect(dlg.getByRole("table")).toBeVisible();
  expect(await dlg.locator("tbody tr").count()).toBeGreaterThan(2);
  await expect(dlg.getByRole("list", { name: "In plain words" })).toBeVisible();
  await dlg.getByRole("button", { name: "Close Swarm trace" }).click();
  await expect(dlg).toHaveCount(0);
});
