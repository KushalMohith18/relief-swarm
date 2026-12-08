# Deploy runbook: Relief Swarm on Cloud Run (free tier)

Project `promptwars-0369`. Run from the repo root in PowerShell. Every command in section 2 changes cloud state: approve one by one.

## 0. Decisions

| Item | Value | Why |
|---|---|---|
| Cloud Run region | `us-central1` | Tier-1 pricing, inside the Cloud Run free tier |
| Vertex location | `global` | Current Gemini 3.x models are confirmed on the global endpoint; regional support not confirmed |
| Model | `gemini-3.5-flash-lite` (alt: `gemini-3.8-flash`) | `gemini-2.5-flash` (the code default) is retired on Vertex since 2026-10-20 |
| Auth | Cloud Run service account via Vertex AI | No key in image or repo |

`app/agents.py` reads `GEMINI_MODEL`, so no code change is needed. If Gemini fails, the deterministic planner still serves every request.

## 1. Preflight (read-only)

```powershell
gcloud auth login                       # user step: the stored token is expired
gcloud auth list
gcloud billing projects describe promptwars-0369 --format="value(billingEnabled)"   # expect True
gcloud services list --enabled --project promptwars-0369 --format="value(config.name)"
gcloud resource-manager org-policies describe iam.allowedPolicyMemberDomains --effective --project promptwars-0369
```

Note: the default gcloud project is another project (`online-boutique-...`). Always pass `--project promptwars-0369` as below; do not rely on defaults. If the org policy restricts `allUsers`, public access will fail with 403: stop and ask the org admin.

## 2. State-changing commands (in order)

```powershell
$P = "promptwars-0369"; $R = "us-central1"
```

1. Enable APIs (free to enable; touches project service config only).
   ```powershell
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com aiplatform.googleapis.com --project $P
   ```
2. Look up the runtime service account (read-only; default is the Compute SA).
   ```powershell
   $N = gcloud projects describe $P --format="value(projectNumber)"
   $SA = "$N-compute@developer.gserviceaccount.com"
   ```
3. Allow that SA to call Vertex AI (IAM change; least privilege for Gemini calls).
   ```powershell
   gcloud projects add-iam-policy-binding $P --member "serviceAccount:$SA" --role roles/aiplatform.user --condition=None
   ```
4. Source deploy (Cloud Build builds the multi-stage Dockerfile, pushes to Artifact Registry, creates a public service; scales to zero).
   ```powershell
   gcloud run deploy relief-swarm --source . --project $P --region $R --allow-unauthenticated `
     --min-instances 0 --max-instances 2 --memory 512Mi --cpu 1 --concurrency 20 --timeout 120 `
     --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=TRUE,GOOGLE_CLOUD_PROJECT=$P,GOOGLE_CLOUD_LOCATION=global,GEMINI_MODEL=gemini-3.5-flash-lite"
   ```
   First run asks to create an Artifact Registry repo `cloud-run-source-deploy`: answer Y. If the build fails with a permission error, grant the build role to the SA (IAM change):
   ```powershell
   gcloud projects add-iam-policy-binding $P --member "serviceAccount:$SA" --role roles/cloudbuild.builds.builder --condition=None
   ```
   If `--allow-unauthenticated` is rejected, grant public access explicitly:
   ```powershell
   gcloud run services add-iam-policy-binding relief-swarm --project $P --region $R --member allUsers --role roles/run.invoker
   ```

## 3. Verify

```powershell
$URL = gcloud run services describe relief-swarm --project $P --region $R --format="value(status.url)"
curl.exe -s "$URL/healthz"                      # {"ok":true}
curl.exe -s "$URL/api/state" | Select-Object -First 1   # JSON, "llm":true when Vertex auth is set
curl.exe -s -X POST "$URL/api/reset"            # optional: clean demo state
gcloud run services logs read relief-swarm --project $P --region $R --limit 30   # look for Vertex 403/404 errors
```

Then open `$URL` in a logged-out/incognito browser, confirm the page loads, submit a relief request and confirm an order appears. If events say "Gemini swarm unavailable", the planner covered it: check logs for a model-not-found (try `gemini-3.8-flash`) or permission error (step 3).

## 4. Rollback and teardown

```powershell
gcloud run revisions list --service relief-swarm --project $P --region $R
gcloud run services update-traffic relief-swarm --project $P --region $R --to-revisions <PREVIOUS_REVISION>=100   # rollback
gcloud run services delete relief-swarm --project $P --region $R          # teardown (do only after winners are announced)
gcloud artifacts repositories delete cloud-run-source-deploy --project $P --location $R   # removes stored images
```

The link must stay live until winners are announced; delete only afterwards.

## 5. Free-tier safeguards

- Scale to zero (`--min-instances 0`) and max 2 instances cap spend. Idle cost is zero.
- Cloud Run free tier (monthly, per billing account): 2M requests, 180k vCPU-s, 360k GiB-s. Demo traffic is far below it.
- Cloud Build: 2,500 free build-minutes/month (e2-standard-2 default pool in some setups differs: check the console). Artifact Registry: 0.5 GB free; this image is small, delete old images after redeploys.
- Vertex AI is NOT free: the app caps Gemini at 5 calls/minute and flash-lite is cheap, but set a budget alert (Console > Billing > Budgets > e.g. 5 USD, alerts at 50/90/100%). Alerts do not stop spend.
- Free-tier quotas change; verify on the Cloud Run pricing page before the deadline.

Fallback if Vertex is blocked or too costly: leave Gemini off (planner only) by omitting the Vertex env vars, or use an AI Studio key stored in Secret Manager and mounted with `--set-secrets GOOGLE_API_KEY=gemini-key:latest` (creating the secret is a state change; type the value at the prompt, never commit it). Use this only if Vertex returns persistent 403/404.

## 6. Pre-submission checklist

- [ ] GitHub repo is public, has ONE branch, is under 10 MB, and the submitted link ends in `.git`.
- [ ] Deployed link is a public Cloud Run URL (opens logged out) and stays live until winners are announced.
- [ ] LinkedIn post is public and clearly tied to PS 02.
- [ ] Max 2 submission attempts; the latest score counts. Submit once everything above is verified.

Repo size check (excludes untracked bulk folders):

```powershell
(Get-ChildItem -Recurse -File -Force | Where-Object { $_.FullName -notmatch '\\(node_modules|\.venv|.cl[a]ude|\.git|\.pytest_cache|__pycache__)\\' } | Measure-Object Length -Sum).Sum / 1MB
```

Must not be committed: `.venv/`, `node_modules/`, `.pytest_cache/`, `__pycache__/`, `.env*`, any API key or service-account JSON, `frontend/dist`. Commit `frontend/package-lock.json` and the built `app/static` only if the build is not run in Docker (Docker builds it, so it is optional).
