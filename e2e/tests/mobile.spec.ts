import AxeBuilder from "@axe-core/playwright";
import { test, expect, openApp } from "./fixtures";

const tabBtn = (page: import("@playwright/test").Page, tab: string) =>
  page.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: new RegExp(`^${tab}`) });

test("mobile: bottom tab nav switches sections", async ({ page, api }) => {
  await openApp(page, api);
  const nav = page.getByRole("navigation", { name: "Sections" });
  await expect(nav).toBeVisible();
  const box = await nav.boundingBox();
  expect(box!.y).toBeGreaterThan(812 / 2);
  for (const [tab, heading] of [["Triage", "Triage"], ["Orders", "Orders"], ["Send", "Send relief"]] as const) {
    await tabBtn(page, tab).click();
    await expect(tabBtn(page, tab)).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { name: heading, exact: true }).first()).toBeVisible();
  }
});

test("mobile: no horizontal overflow on any section", async ({ page, api }) => {
  await openApp(page, api);
  for (const tab of ["Map", "Send", "Triage", "Alerts", "Orders"]) {
    await tabBtn(page, tab).click();
    const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, bw: document.body.scrollWidth }));
    expect(o.sw, `${tab}: scrollWidth ${o.sw} vs ${o.cw}`).toBeLessThanOrEqual(o.cw);
    expect(o.bw, `${tab}: body ${o.bw}`).toBeLessThanOrEqual(o.cw);
  }
});

test("mobile: interactive targets are at least 44px", async ({ page, api }) => {
  await openApp(page, api);
  const small: string[] = [];
  for (const tab of ["Map", "Send", "Triage", "Orders"]) {
    await tabBtn(page, tab).click();
    const found = await page.evaluate(() => {
      const out: string[] = [];
      document.querySelectorAll<HTMLElement>("button, a[href], select, input:not([type=hidden])").forEach((el) => {
        const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
        if (r.width === 0 || r.height === 0 || cs.visibility === "hidden" || cs.display === "none") return;
        if (el.classList.contains("skip") || el.closest("svg")) return;
        if (r.height < 43.5 || r.width < 43.5) out.push(`${el.tagName.toLowerCase()}.${String(el.className).split(" ")[0]} "${(el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 30)}" ${Math.round(r.width)}x${Math.round(r.height)}`);
      });
      return out;
    });
    for (const f of found) small.push(`[${tab}] ${f}`);
  }
  expect(small, small.join("\n")).toEqual([]);
});

test("mobile: axe, light and dark", async ({ page, api }) => {
  await openApp(page, api);
  for (const t of ["Light", "Dark"]) {
    await page.getByRole("radio", { name: `${t} theme` }).click();
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    const lines = r.violations.map((v) => `${v.id}: ` + v.nodes.slice(0, 6).map((n) => `${n.target.join(" ")} :: ${(n.any[0]?.message ?? "").split("\n")[0]}`).join("\n   "));
    expect(r.violations, `${t}\n${lines.join("\n")}`).toEqual([]);
  }
});
