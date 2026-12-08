import { test, expect, openApp } from "./fixtures";

test("3-step relief flow: item, destination, dispatch, result, order listed", async ({ page, api }) => {
  await openApp(page, api);
  await page.getByRole("radio", { name: "Medicine" }).click();
  await expect(page.getByRole("radio", { name: "Medicine" })).toBeChecked();
  const dispatch = page.getByRole("button", { name: "Dispatch relief" });
  await expect(dispatch).toBeDisabled();
  await page.getByLabel("Destination town").selectOption({ label: "Kottayam" });
  await page.getByLabel("Quantity in units").fill("40");
  await expect(dispatch).toBeEnabled();
  await dispatch.click();
  const result = page.locator(".result");
  await expect(result).toBeVisible({ timeout: 20_000 });
  await expect(result.locator("p").first()).not.toBeEmpty();
  await expect(page.getByText("Planned by the built-in planner")).toBeVisible();
  await expect(result.getByRole("button", { name: /^Why ORD-\d+/ }).first()).toBeVisible();
  await page.getByRole("button", { name: "Orders", exact: true }).click();
  await expect(page.getByRole("button", { name: /Open order ORD-\d+, 40 medicine to Kottayam/i })).toBeVisible();
});

test("destination can be chosen by clicking a town on the map", async ({ page, api }) => {
  await openApp(page, api);
  await page.getByRole("button", { name: /^Thrissur,/ }).first().click();
  await expect(page.getByLabel("Destination town").locator("option:checked")).toHaveText("Thrissur");
  await expect(page.getByRole("button", { name: "Dispatch relief" })).toBeEnabled();
});
