# PulseLake

Your Galaxy Fit3 and Samsung Health data in a lakehouse on **Databricks Free Edition**:
a daily pipeline, a dashboard, a Q&A app with a memory-aware agent, learned patterns and
nudges, and a weekly PDF report. All AI runs on **Databricks-hosted models** (Foundation
Model APIs). No outside AI provider is used.

PulseLake is the health part of a bigger Personal OS. See `docs/personal_os_links.md`.

> **This repo holds no real health data.** Everything you see in tests, screenshots and
> `docs/sample_weekly_report.pdf` is generated test data. A check (`scripts/check_no_real_data.py`)
> runs in a pre-commit hook and on GitHub to stop real exports, tokens and GPS points getting in.

## What it does

| Part | What you get |
|---|---|
| Ingest | Samsung Health export (CSV and the linked minute-level JSON files) and daily Health Connect files from the phone app, landed in a Unity Catalog volume |
| Transform | dbt models on the SQL warehouse: 23 silver tables (typed, cleaned, in your time zone) and 12 gold tables (daily, hourly, weekly, workouts, readiness, sitting, meal walks, day timeline) |
| Analytics | Health flags, anomalies against your own baseline, learned patterns (sleep, steps, stress triggers, what lowers stress, sitting, after-meal walks, fitness trend), correlations and next-day nudges |
| Agent | Tool-calling agent on a Databricks-hosted model. 22 tools that return aggregates, never minute rows. Memory in Lakebase Postgres, with Delta tables as the fallback. Confirmed patterns become learned rules in memory |
| App | Databricks App (Streamlit): Ask (chat with charts), Today (readiness, nudges, replay your day), Overview, Insights (patterns, flags and what it remembers), Log weight, Reports |
| Dashboard | AI/BI dashboard with three pages: Overview, Activity and sleep, Recovery and stress |
| Report | Weekly PDF every Monday 07:00 with KPIs, charts and a written summary |
| Phone | Small Android app that reads Health Connect and uploads to your volume twice a day; GitHub Actions builds the APK |

## Repo layout

```
databricks.yml, resources/   Databricks Asset Bundle (jobs, app, dashboard)
conf/config.yml              every setting: catalog, goals, thresholds, model, memory
src/pulselake/               reusable Python package
  ingest/  pipeline/         Samsung CSV + JSON, Health Connect, manual entries -> bronze
  analytics/                 flags, patterns, context patterns, nudges, correlations
  agent/                     LLM client, tools, prompts, agent loop, MLflow ResponsesAgent
  memory/                    Lakebase, Delta and local stores; learned rules
  report/                    charts and weekly PDF
  synthetic/                 realistic test data (CSV and minute-level JSON)
transform/                   dbt project (silver and gold models, tests, macros)
app/                         Databricks App (Streamlit)
dashboards/                  dashboard JSON and the script that builds it
jobs/                        job entry points
android/                     phone sync app (Kotlin)
scripts/                     local runner, local SQL, data guard
tests/                       pytest suite
docs/                        checklist, architecture, Q&A, data catalogue, OS links
```

## Set up on Databricks (Windows, CLI)

`docs/PAVAN_CHECKLIST.md` has the same steps as tick boxes.

### 1. Install and sign in

```powershell
winget install Databricks.DatabricksCLI
databricks -v
databricks auth login --host https://<your-workspace>.cloud.databricks.com
```

Sign in with the Google account you use for Free Edition. This saves a `DEFAULT` profile
on your laptop, so no token goes in the repo.

### 2. Get the code and fill in two values

```powershell
git clone https://github.com/<you>/pulselake
cd pulselake
```

- Find your SQL warehouse id: **SQL Warehouses → Serverless Starter Warehouse → Overview**.
- Create the catalog `personal_os` in **Catalog → + → Create catalog** (or use `workspace` and pass `--var catalog=workspace`).

### 3. Deploy and run setup

```powershell
databricks bundle validate --var warehouse_id=<id>
databricks bundle deploy   --var warehouse_id=<id>
databricks bundle run pulselake_setup --var warehouse_id=<id>
```

Setup creates the `health` schema, the `raw` and `reports` volumes, the raw folders and the
Delta memory tables. It is safe to run again.

### 4. Upload your Samsung Health export

Copy the whole export folder, including `jsons/`, into the raw volume:

```powershell
databricks fs cp -r "C:\the_fitness_project\data" dbfs:/Volumes/personal_os/health/raw/samsung_export/2026-12-12 --overwrite
```

Then run the pipeline once by hand:

```powershell
databricks bundle run pulselake_daily --var warehouse_id=<id>
```

It runs ingest (Python) → transform (dbt on the warehouse) → analytics (Python), and
then twice a day on its own at 06:30 and 21:30 IST.

### 5. Lakebase memory (default)

1. Open **Lakebase Postgres** from the app switcher (top right) and create a project named
   `pulselake-memory`. Free Edition allows one project and it scales to zero when idle.
2. Open the project → **Connect** and copy the endpoint path
   (`projects/<id>/branches/<id>/endpoints/<id>`).
3. Open **Compute → Apps → pulselake → Edit → Resources → Add resource → Database**, pick the
   project, permission **Can connect and create**.
4. Paste the endpoint path into `ENDPOINT_NAME` in `app.yaml`, then deploy again.

If Lakebase can't be reached, the app uses the Delta memory tables instead (`memory.fallback` in config).

### 6. Give the app access to your data

The app runs as its own service principal (shown on the app's **Authorization** tab). In a SQL editor:

```sql
GRANT USE CATALOG ON CATALOG personal_os TO `<app-service-principal>`;
GRANT USE SCHEMA, SELECT ON SCHEMA personal_os.health TO `<app-service-principal>`;
GRANT MODIFY ON TABLE personal_os.health.agent_conversations TO `<app-service-principal>`;
GRANT MODIFY ON TABLE personal_os.health.agent_memory_events TO `<app-service-principal>`;
GRANT READ VOLUME ON VOLUME personal_os.health.reports TO `<app-service-principal>`;
GRANT READ VOLUME, WRITE VOLUME ON VOLUME personal_os.health.raw TO `<app-service-principal>`;
```

Set `PULSELAKE_USER_NAME` in `app.yaml` to the name you want the app to use, then:

```powershell
databricks bundle deploy --var warehouse_id=<id>
databricks bundle run pulselake_app --var warehouse_id=<id>
```

### 7. Check the model

Open **Serving** and check that `databricks-meta-llama-3-3-70b-instruct` is listed. To use
another Databricks-hosted model, change `llm.endpoint` in `conf/config.yml` and the
`llm_endpoint` bundle variable. The fallback is `databricks-gpt-oss-120b`.

## Obsidian notes (optional)

The agent can search your Obsidian notes. Only the folders in `vault.folders` (`conf/config.yml`)
are uploaded; note text from them is sent to the Databricks-hosted model when you ask about it.

```powershell
python scripts/vault_push.py --vault "C:\path\to\vault" --dry-run
python scripts/vault_push.py --vault "C:\path\to\vault"
```

The next daily run loads the upload into `vault_notes`.

To send notes automatically, keep your vault in a private GitHub repo, copy
`scripts/lifevault-sync.yml` to `.github/workflows/` there, and add the repository secrets
`DATABRICKS_HOST` and `DATABRICKS_TOKEN`. Each push that changes a note uploads the folders again.

## Daily phone sync (Android)

1. On GitHub open **Actions → Android APK → Run workflow**. When it finishes, download
   the `pulselake-sync-apk` artifact and unzip it.
2. Copy `app-debug.apk` to your phone and install it (allow "Install unknown apps" for your
   file manager once).
3. In Databricks: **Settings → Developer → Access tokens → Generate new token**, 90 days.
   The token carries your own permissions, so keep the expiry short and revoke it if the phone is lost.
   The phone writes only to `/Volumes/personal_os/health/raw/health_connect` (the default in the app).
4. Open PulseLake Sync on the phone and enter the workspace URL, the token and the volume
   folder. Grant the Health Connect permissions it asks for. **The token is typed only into
   the app**, where it is stored encrypted. It is never in the APK or the repo.
5. Tap **Sync now** once. After that it syncs about every 12 hours.

Samsung Health doesn't share stress to Health Connect, so stress updates when you upload
an export (once a month is enough).

## Run it on your laptop (no Databricks)

Needs Python 3.11+ and Java 17+. Two virtual envs keep dbt's Spark version apart from the app's.

```bash
# pipeline env: bronze -> dbt -> analytics on a local Spark warehouse
python -m venv .venv-pipeline && . .venv-pipeline/bin/activate
pip install -r requirements-local.txt
export PYTHONPATH=src
python -m pulselake.synthetic.generate --out .local_data --days 120   # test data
python scripts/run_local.py --data .local_data --dbt .venv-pipeline/bin/dbt
python scripts/local_sql.py "select * from gold_daily_health order by local_date desc limit 5"

# app and tests env
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
```

`--data` is a folder holding `samsung_export/`, `health_connect/` and `manual/`. To try your
real export, copy it into `<folder>/samsung_export/` outside the repo and point `--data`
there. The local warehouse and data folders are git-ignored.

## Configuration

Everything lives in `conf/config.yml`: catalog and schema, time zone, goals (6,000 steps,
7 hours of sleep, 60 minutes longest sitting, plus placeholders), flag thresholds, the
model endpoint, memory backend, nudge settings and report settings. Jobs accept
`--catalog` and `--schema`, and the app reads `PULSELAKE_*` environment variables.

## Safety

- Wellness insights, not diagnosis. The agent states missing days and uncertainty, and
  suggests a doctor for low SpO2 or repeated heart-rate alerts.
- GPS, profile, friends, photos and mood free text are dropped at ingest and never shown.
- Generated test data is marked (`is_synthetic`, `synthetic_parts`, `uses_synthetic`) and
  never presented as your insight.
- Guardrails in our own code (`agent/guardrails.py`, switch `guardrails.enabled`): emails, phone, card and
  ID numbers are redacted from questions, tool text and answers before the model or memory keeps them;
  "ignore your instructions" and prompt-extraction messages get a fixed reply; self-harm messages get
  a care message; instruction-like text inside notes is neutralised; diagnosis-style wording gets a
  "not a diagnosis" line. Hits are recorded in the MLflow trace (names only, never the matched text).
  AI Gateway on the endpoint showed no sign of being enforced on Free Edition, so these do not rely on it.
- The agent can read only gold tables and a few silver tables through a SQL guard.

## Docs

- `docs/PAVAN_CHECKLIST.md`: what to do, as tick boxes
- `docs/ARCHITECTURE.md`: how the parts fit
- `docs/PROJECT_QA.md`: plain-language Q&A for explaining the project
- `docs/data_catalogue.md`: every table
- `docs/personal_os_links.md`: plan for calendar, journal, habits, tasks and more
