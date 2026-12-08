import { test, expect, openApp } from "./fixtures";

const sit = (page: import("@playwright/test").Page) => page.getByRole("region", { name: "Situation" });
const drill = (page: import("@playwright/test").Page, title: string) => page.getByRole("radio", { name: title, exact: true });

test("each scenario drill changes the status bar and the map", async ({ page, api }) => {
  await openApp(page, api);
  const seen = new Set<string>();
  for (const title of ["Monsoon surge", "Cyclone winds", "Landslide cut-off", "Triage crunch"]) {
    const before = await sit(page).innerText();
    await drill(page, title).click();
    await expect(drill(page, title)).toBeChecked();
    await expect(sit(page)).not.toHaveText(before, { timeout: 10_000 });
    seen.add(await sit(page).innerText());
    await expect(page.locator(".drill-note")).not.toBeEmpty();
  }
  expect(seen.size).toBeGreaterThanOrEqual(3);

  await drill(page, "Cyclone winds").click();
  await expect(sit(page)).toContainText(/58 km\/h/);
  await expect(sit(page)).toContainText(/Drones grounded/);

  await drill(page, "Monsoon surge").click();
  await expect(page.getByRole("button", { name: /Alappuzha, severe flood risk/ })).toBeVisible();
});

test("landslide scenario shows Alappuzha as cut off on the map", async ({ page, api }) => {
  await openApp(page, api);
  await drill(page, "Landslide cut-off").click();
  await expect(page.getByRole("button", { name: /Alappuzha,.*cut off by road/ })).toBeVisible();
  await page.getByRole("button", { name: "Reset" }).click();
  await expect(page.getByRole("button", { name: /Alappuzha,.*cut off by road/ })).toHaveCount(0);
});
