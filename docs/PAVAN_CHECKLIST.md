# PulseLake: what I need from you

PulseLake is the health part of your Personal OS: Galaxy Fit3 data in a lakehouse on Databricks
Free Edition, with a dashboard, a memory-aware agent, a Q&A app, nudges and a weekly PDF report.

Tick each box as you go. Items marked **(blocking)** stop a later step until they're done.
The README has the same commands with more detail.

---

## 1. Decisions already made (change any you like)

- [ ] **Name:** `pulselake`, catalog and schema `personal_os.health` (both are settings in `conf/config.yml`).
- [ ] **Model:** `databricks-meta-llama-3-3-70b-instruct`, fallback `databricks-gpt-oss-120b`. Databricks-hosted only.
- [ ] **Transformations:** dbt on the free SQL warehouse (silver and gold), Python for ingest and analytics.
- [ ] **Memory:** Lakebase Postgres by default, Delta tables as the fallback. Free Edition allows one Lakebase project and it scales to zero.
- [ ] **Agent runs inside the app**, so it doesn't use one of Free Edition's few serving endpoints.
- [ ] **Daily job** at 06:30 and 21:30 IST; **weekly PDF** Mondays 07:00 IST, saved to the `reports` volume.
- [ ] **Phone sync:** the PulseLake Sync app uploads straight to your Databricks volume; GitHub Actions builds the APK.
- [ ] **Minute-level features** (sitting, stress triggers, heart-rate recovery) run on generated test data until your full export with `jsons/` is loaded. They're labelled "test data" everywhere.
- [ ] **Wellness, not medical advice.** Low SpO2 or repeated heart-rate alerts get a plain "see a doctor" suggestion.

## 2. Goals (`conf/config.yml` → `goals:`)

- [ ] Daily steps: **6000**
- [ ] Sleep: **7 h**
- [ ] Longest sitting stretch before a nudge: **60 min**, waking hours **08:00-22:00**
- [ ] Workouts per week: _blank_
- [ ] Target bedtime (e.g. `23:30`): _blank_
- [ ] Target weight (kg): _blank_
- [ ] Height (cm), **needed for BMI** if Samsung Health has none: _blank_
- [ ] Resting heart rate to stay under: _blank_ (otherwise it compares with your own 28-day normal)
- [ ] Anything else to watch (water, caffeine cut-off): ______
- [ ] If you change steps, sleep or sitting, change the same values in `databricks.yml` (`steps_goal`, `sleep_hours_goal`, `max_sitting_minutes`).

## 3. Databricks setup **(blocking for deploy)**

- [ ] Install the CLI: `winget install Databricks.DatabricksCLI`
- [ ] Sign in: `databricks auth login --host https://<your-workspace-url>` (your Google account)
- [ ] Copy your **Serverless Starter Warehouse ID** (SQL Warehouses → the warehouse → Overview)
- [ ] Create the catalog `personal_os` (Catalog → + → Create catalog)
- [ ] Check that `databricks-meta-llama-3-3-70b-instruct` is listed under **Serving**
- [ ] `databricks bundle validate --var warehouse_id=<id>`
- [ ] `databricks bundle deploy --var warehouse_id=<id>`
- [ ] `databricks bundle run pulselake_setup --var warehouse_id=<id>`

## 4. Your Samsung Health export **(blocking for real insights)**

- [ ] Export from Samsung Health (Settings → Download personal data).
- [ ] Upload the **whole** export folder, **including `jsons/`**, to the raw volume:
      `databricks fs cp -r "C:\the_fitness_project\data" dbfs:/Volumes/personal_os/health/raw/samsung_export/<today> --overwrite`
- [ ] Run the pipeline once: `databricks bundle run pulselake_daily --var warehouse_id=<id>`
- [ ] Open the dashboard and check the numbers look like Samsung Health's
- [ ] Upload a fresh export about once a month (stress only arrives this way)

## 5. Lakebase memory **(blocking for memory in the app)**

- [ ] Open **Lakebase Postgres** (app switcher, top right) → create a project named `pulselake-memory`
- [ ] Project → **Connect** → copy the endpoint path (`projects/.../branches/.../endpoints/...`)
- [ ] Paste it into `ENDPOINT_NAME` in `app.yaml`
- [ ] Apps → pulselake → Edit → Resources → **Add resource → Database** → your project → **Can connect and create**

## 6. The app

- [ ] Set `PULSELAKE_USER_NAME` in `app.yaml` (how the app greets you)
- [ ] `databricks bundle deploy --var warehouse_id=<id>`, then `databricks bundle run pulselake_app --var warehouse_id=<id>`
- [ ] Copy the app's service principal from its **Authorization** tab and run the `GRANT` statements in the README (step 6)
- [ ] Open the app and ask 5 real questions; note any answer that felt wrong

## 7. Phone sync (PulseLake Sync)

- [ ] In Samsung Health: Settings → Health Connect → allow sharing of steps, sleep, heart rate, blood oxygen, exercise and weight
- [ ] On GitHub: **Actions → Android APK → Run workflow**, then download the `pulselake-sync-apk` artifact
- [ ] Install `app-debug.apk` on your phone (allow "Install unknown apps" for your file manager once)
- [ ] In Databricks: **Settings → Developer → Access tokens → Generate new token**, 90-day expiry
- [ ] In PulseLake Sync, enter the workspace URL, the token and the folder `/Volumes/personal_os/health/raw/health_connect`.
      **Type the token only into the app**, never into chat, GitHub or any file.
- [ ] Grant the Health Connect permissions it asks for, including background reading
- [ ] Tap **Sync now** once and check a file appears in the volume
- [ ] Set a reminder to renew the token before it expires

## 8. Weight and BMI

- [ ] Log weight in Samsung Health (flows through Health Connect), or use the app's **Log weight** tab
- [ ] Later: decide whether you want scale-photo reading with a Databricks-hosted vision model

## 9. GitHub

- [ ] The repo `pulselake` is created **private** under your account. When you're happy, make it public:
      GitHub → the repo → Settings → General → Danger Zone → **Change visibility → Public**
- [ ] Clone it: `git clone https://github.com/<you>/pulselake`
- [ ] Turn on the data guard locally: `pip install pre-commit && pre-commit install`
- [ ] Keep real exports outside the repo folder (the guard and `.gitignore` block them, but outside is safest)

## 10. Personal OS links (later, see `docs/personal_os_links.md`)

- [ ] Which Google Calendar(s) to include, and the categories you want (work, personal, gym, travel)
- [ ] Your Notion journal database, and the mood and energy scale you use
- [ ] Your habit tracker app, and whether it can export CSV
- [ ] Your Notion tasks database
- [ ] Which career and finance exports you can produce monthly
- [ ] The 3 cross-area questions that matter most to you

## 11. Review

- [ ] Read `docs/PROJECT_QA.md` (plain-language Q&A)
- [ ] Look over `docs/ARCHITECTURE.md`
- [ ] Open `docs/sample_weekly_report.pdf` (test data) and tell me what to add or drop
- [ ] Tell me which patterns you want it to learn first
