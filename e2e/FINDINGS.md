# Product findings (QA, e2e re-run 2026-12-08 20:45 IST, after frontend fixes)

Verified FIXED (markers removed, tests pass): F-1 icon button name (mobile axe light and dark, color-contrast enabled, clean), F-2 44px targets, F-3 mobile horizontal overflow.

## F-4b [moderate, a11y best-practice] heading-order still failing, desktop, both themes - owner FRONTEND
- Repro: Monsoon surge, dispatch to Kottayam, run axe -> a11y.spec "triage, alerts, orders and drawers".
- Selector: `h4` (`<h4>Roads</h4>`, frontend/src/components/TownPanel.tsx line ~41). It follows `<h2>{town}</h2>` directly, skipping h3.
- Fix: make it h3 (or insert an h3 level). Test is marked test.fail; remove the marker after the fix.
- No color-contrast violations reported in any scan (desktop light/dark, mobile light/dark); axe reports violations only, so no ratios are available.

## Test-side fixes (not product bugs)
- Triage spec: Town label now exact. Palette spec: option scoped to the dialog.
