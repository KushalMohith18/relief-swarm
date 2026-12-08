# Relief Swarm e2e (Playwright, Chromium only)

Setup (once):
    cd e2e
    npm install
    npx playwright install chromium

Run (from e2e/; starts uvicorn on 127.0.0.1:8766 with FORCE_SIMULATED_AI=1 via the .venv in the project root; build the UI into app/static first):
    npx playwright test
    npx playwright test tests/api.spec.ts          # one file
    npx playwright test --project=mobile            # 375x812 only
    npx playwright show-report                      # HTML report

Notes: one worker (shared in-memory backend), state reset via POST /api/reset per test, per-test X-Forwarded-For for rate limits (TRUSTED_PROXY_HOPS=1).
Tests tagged `test.fail(true, "KNOWN BUG ...")` document open product bugs in FINDINGS.md; they fail the suite when the bug is fixed, so remove the line then.
