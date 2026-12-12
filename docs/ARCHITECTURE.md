# PulseLake architecture

## The picture

```
 Galaxy Fit3 ──► Samsung Health ──► Health Connect ──► PulseLake Sync (Android)
                       │                                      │  every ~12 h, HTTPS PUT
                       │ monthly export (CSV + jsons/)         ▼
                       └──────────────► Unity Catalog volume  personal_os.health.raw
                                         ├── samsung_export/<date>/...
                                         ├── health_connect/<date>/hc_*.ndjson
                                         └── manual/   (weight from the app)
                                                      │
              pulselake-daily job (06:30 and 21:30 IST)│
   ┌──────────────────────────────────────────────────┴───────────────────────────┐
   │ 1 ingest   (Python, serverless)  new files only → bronze_samsung,              │
   │                                   bronze_samsung_json, bronze_health_connect   │
   │ 2 transform (dbt on the SQL warehouse) → 23 silver + 12 gold tables, tests     │
   │ 3 analytics (Python, serverless) → gold_health_flags, gold_patterns,           │
   │                                    gold_nudges, gold_correlations              │
   └──────────────────────────────────────────────────────────────────────────────┘
                     │                         │                         │
        AI/BI dashboard             Databricks App (Streamlit)    pulselake-weekly-report
        (3 pages, warehouse)        Ask · Today · Overview ·      (Mon 07:00) → PDF in
                                    Insights · Log · Reports      personal_os.health.reports
                                              │
                                     Agent loop (in the app)
                              ┌───────────────┼──────────────────┐
                    Databricks-hosted model   22 tools          Memory
                    (Foundation Model APIs)   (SQL warehouse,   Lakebase Postgres (default)
                                               aggregates only)  Delta tables (fallback)
```

## Layers

| Layer | Where | What it guarantees |
|---|---|---|
| raw | volume `personal_os.health.raw` | files exactly as they arrived; nothing is edited |
| bronze | Delta tables, written by Python | one row per CSV row or Health Connect record, as text, with file name and load time; each file is read once |
| silver | dbt views and tables | typed, de-duplicated, converted to Asia/Kolkata, private columns removed |
| gold | dbt tables | one table per question: daily, hourly, weekly, workouts, readiness, sitting, meal walks, timeline, baseline |
| analytics | Delta tables, written by Python | flags, patterns with history, nudges, correlations |

Why dbt for silver and gold: SQL that's easy to read and test, lineage, `dbt build` tests every run,
and it runs on the free SQL warehouse through the job's `dbt_task`, which writes its own
connection profile (no token stored). Python stays where it's better: parsing the Samsung
files and the statistics.

## The agent

- **Model:** any Databricks serving endpoint that speaks the OpenAI chat format. Default
  `databricks-meta-llama-3-3-70b-instruct`, fallback `databricks-gpt-oss-120b`. Called with the
  OpenAI client that `WorkspaceClient().serving_endpoints.get_open_ai_client()` returns, so the
  app's own identity is used and there's no API key.
- **Loop** (`agent/core.py`): system prompt with your goals, active patterns and learned rules →
  model picks tools → tools run on the warehouse → model answers with numbers and a chart.
  At most `llm.max_tool_rounds` rounds.
- **Tools** (`agent/tools.py`): the tool list from the project spec. Every tool returns
  aggregates (days, hours, workouts), never minute rows. `run_sql` goes through a guard
  that allows one read-only SELECT on an allow-list of tables.
- **Memory** (`memory/`): conversations, facts, preferences, goals and learned rules.
  Lakebase Postgres by default, Delta tables as a fallback, a JSON file for local runs.
  All three share one interface, so the agent doesn't know which one it's using.
- **Learning loop:** analytics re-tests every pattern daily. A pattern confirmed on 3 runs
  becomes a learned rule in memory (`memory/rules.py`); it's removed if the pattern stops holding.
  Rules shape the nudges and every answer.
- **Serving option:** `agent/responses_agent.py` wraps the same agent as an MLflow
  ResponsesAgent, and the `pulselake-log-agent` job registers it in Unity Catalog, if you
  ever want a serving endpoint. By default it runs inside the app, which saves Free Edition's
  limited endpoints.

## Test data

Samsung's minute-level JSON files (heart rate, stress, SpO2, sitting) were only available as
samples, so `synthetic/` generates realistic ones. Everything built on them carries a mark:
`is_synthetic` in bronze, `synthetic_parts` per day, `uses_synthetic` on patterns, and
`is_synthetic` on flags and nudges. The agent, app, dashboard and report hide or label marked
results. When a full export is loaded, the same code runs on real files and the marks go away.

## Free Edition fit

| Limit | How PulseLake fits |
|---|---|
| Serverless only | jobs use serverless environments; dbt runs on the SQL warehouse |
| One small SQL warehouse | dashboard, app and dbt share it; queries are small aggregates |
| Limited outbound internet | data is pushed in (phone app, CLI upload); nothing is pulled from outside |
| Few serving endpoints | the agent runs inside the app and calls a pay-per-token Foundation Model endpoint |
| One Lakebase project | used for memory, scales to zero |
| No email | the PDF is saved to a volume and downloaded from the app |

## Reuse

- Catalog, schema, goals, thresholds and model are settings (`conf/config.yml`, job args, env vars).
- `sql_client.py` gives one interface for Spark and the SQL warehouse, so analytics, tools and
  the report run the same in a job, in the app and in tests.
- Memory backends share `memory/base.py`.
- Adding a Personal OS area means a new schema, a dbt folder and a few tools. See `personal_os_links.md`.
