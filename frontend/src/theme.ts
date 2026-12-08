export type ThemePref = "system" | "light" | "dark";
const KEY = "relief-theme";
export const THEMES: ThemePref[] = ["system", "light", "dark"];

export function readPref(): ThemePref {
  try { const v = localStorage.getItem(KEY); if (v === "light" || v === "dark") return v; } catch { /* storage blocked */ }
  return "system";
}

/** "system" removes the attribute so the CSS prefers-color-scheme block decides. */
export function applyPref(p: ThemePref): void {
  const root = document.documentElement;
  if (p === "system") root.removeAttribute("data-theme"); else root.setAttribute("data-theme", p);
  try { if (p === "system") localStorage.removeItem(KEY); else localStorage.setItem(KEY, p); } catch { /* storage blocked */ }
}

/** Runs from main.tsx before React mounts, so the first paint already has the stored theme. */
export function initTheme(): void { applyPref(readPref()); }
