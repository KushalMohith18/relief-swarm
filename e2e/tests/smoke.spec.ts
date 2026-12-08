import { test, expect, openApp } from "./fixtures";

test("page loads with title, skip link and no console errors", async ({ page, api }) => {
  const errors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(String(e)));
  await openApp(page, api);
  await expect(page).toHaveTitle(/Relief Swarm/i);
  const skip = page.getByRole("link", { name: "Skip to main content" });
  await expect(skip).toHaveAttribute("href", "#main");
  await page.keyboard.press("Tab");
  await expect(skip).toBeFocused();
  await expect(page.getByRole("main")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Send relief" })).toBeVisible();
  expect(errors, errors.join("\n")).toEqual([]);
});

test("no failed same-origin requests on load", async ({ page, api }) => {
  const bad: string[] = [];
  page.on("response", (r) => { if (r.url().startsWith("http://127.0.0.1") && r.status() >= 400) bad.push(`${r.status()} ${r.url()}`); });
  await openApp(page, api);
  expect(bad).toEqual([]);
});
