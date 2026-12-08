import { test, expect, openApp } from "./fixtures";
import { readFileSync } from "node:fs";

test("report export downloads valid Markdown and JSON", async ({ page, api }) => {
  await openApp(page, api);
  await page.getByLabel("Destination town").selectOption({ label: "Kottayam" });
  await page.getByRole("button", { name: "Dispatch relief" }).click();
  await expect(page.locator(".result")).toBeVisible({ timeout: 20_000 });
  for (const [label, file] of [["Markdown", "relief-report.md"], ["JSON", "relief-report.json"]] as const) {
    await page.getByRole("button", { name: "Report" }).click();
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: new RegExp(label) }).click()]);
    expect(dl.suggestedFilename()).toBe(file);
    const text = readFileSync((await dl.path())!, "utf8");
    if (label === "JSON") { const j = JSON.parse(text); expect(typeof j).toBe("object"); expect(JSON.stringify(j)).toContain("ORD-"); }
    else { expect(text).toMatch(/^# /m); expect(text).toContain("ORD-"); }
  }
});

test("theme toggle persists light/dark/system across reload", async ({ page, api }) => {
  await openApp(page, api);
  const html = page.locator("html");
  await page.getByRole("radio", { name: "Dark theme" }).click();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("radio", { name: "Dark theme" })).toBeChecked();
  await page.getByRole("radio", { name: "Light theme" }).click();
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.getByRole("radio", { name: "System theme" }).click();
  await page.reload();
  await expect(html).not.toHaveAttribute("data-theme", /.+/);
  await expect(page.getByRole("radio", { name: "System theme" })).toBeChecked();
});

test("Ctrl+K opens palette; Esc closes palette and drawers", async ({ page, api }) => {
  await openApp(page, api);
  await page.keyboard.press("Control+k");
  const pal = page.getByRole("dialog", { name: "Command palette" });
  await expect(pal).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Search commands" })).toBeFocused();
  await page.keyboard.type("dark");
  await expect(pal.getByRole("option").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(pal).toBeHidden();
  await page.getByRole("button", { name: "Swarm trace" }).first().click();
  const dlg = page.getByRole("dialog", { name: "Swarm trace" });
  await expect(dlg).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
});

test("palette can run a command (switch theme)", async ({ page, api }) => {
  await openApp(page, api);
  await page.keyboard.press("Control+k");
  await page.keyboard.type("dark");
  await page.keyboard.press("Enter");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
