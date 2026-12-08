import { test, expect, openApp } from "./fixtures";

test("add requests, run triage, ranked served/deferred with reasons", async ({ page, api }) => {
  await openApp(page, api);
  await page.getByRole("radio", { name: "Triage crunch", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Triage", exact: true })).toBeVisible();
  const add = async (town: string, item: string, qty: string, urg: string) => {
    await page.getByLabel("Town", { exact: true }).selectOption({ label: town });
    await page.getByLabel("Item", { exact: true }).selectOption({ label: item });
    await page.getByLabel("Units").fill(qty);
    await page.getByRole("radio", { name: new RegExp(`^${urg},`) }).click();
    await page.getByRole("button", { name: "Add request" }).click();
  };
  await add("Kollam", "Food", "900", "1");
  await add("Idukki", "Medicine", "40", "5");
  await add("Kottayam", "Water", "500", "3");
  await expect(page.getByRole("heading", { name: /Queue, 3 of 12/ })).toBeVisible();
  await page.getByRole("button", { name: "Run triage on 3" }).click();
  const list = page.locator("ol.decisions > li");
  await expect(list).toHaveCount(3, { timeout: 20_000 });
  await expect(page.getByRole("heading", { name: /Ranked decisions, \d+ served and \d+ deferred/ })).toBeVisible();
  // highest urgency is ranked first, and every row has a reason sentence
  await expect(list.first()).toContainText("medicine");
  for (let i = 0; i < 3; i++) {
    await expect(list.nth(i)).toContainText(/Served|Deferred/);
    expect((await list.nth(i).locator(".al-detail").innerText()).trim().length).toBeGreaterThan(5);
  }
});

test("drill prefill loads ten requests; some served, some deferred, all with reasons", async ({ page, api }) => {
  await openApp(page, api);
  await page.getByRole("radio", { name: "Triage crunch", exact: true }).click();
  await page.getByRole("button", { name: "Load them" }).click();
  await expect(page.getByRole("heading", { name: /Queue, 10 of 12/ })).toBeVisible();
  await page.getByRole("button", { name: "Run triage on 10" }).click();
  await expect(page.locator("ol.decisions > li")).toHaveCount(10, { timeout: 20_000 });
  expect(await page.locator("ol.decisions > li[data-served='false']").count()).toBeGreaterThan(0);
  expect(await page.locator("ol.decisions > li[data-served='true']").count()).toBeGreaterThan(0);
  const reasons = await page.locator("ol.decisions .al-detail").allInnerTexts();
  expect(reasons.every((r) => r.trim().length > 5)).toBeTruthy();
});
