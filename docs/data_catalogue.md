# Data catalogue

All tables live in `personal_os.health` (catalog and schema are settings). Dates are local
(Asia/Kolkata). Sleep, SpO2 and overnight heart rate belong to **the day you wake up**.

## Volumes

| Volume | Folders | Written by |
|---|---|---|
| `raw` | `samsung_export/<date>/` (CSV + `jsons/`), `health_connect/<date>/hc_*.ndjson`, `manual/` | you (CLI), the phone app, the app's Log weight form |
| `reports` | `pulselake_week_<week>.pdf` | weekly report job |

## Bronze (Python ingest)

| Table | One row per |
|---|---|
| `bronze_samsung` | Samsung CSV row; `record` is a map of column → text. Private columns (GPS, profile, friends, photos, mood free text) are dropped here |
| `bronze_samsung_json` | minute-level JSON file linked from a CSV row; `is_synthetic` marks generated test data |
| `bronze_health_connect` | Health Connect record from the phone, or a manual entry |
| `bronze_ingest_log` | file already loaded, so re-runs never double-load |

## Silver (dbt)

| Table | What it holds |
|---|---|
| `silver_steps` | steps in short intervals; one source per day so phone and watch don't double count |
| `silver_steps_10min` | Samsung's 10-minute step bins (all devices) |
| `silver_daily_activity` | Samsung daily totals, achievement and streak |
| `silver_activity_hourly` | per hour: moved or not, walking and running time; feeds sitting and replay |
| `silver_calories_daily` | calories burned per day (rest, active) |
| `silver_floors_daily` | floors climbed per day |
| `silver_heart_rate` | heart rate per minute, best source wins |
| `silver_hr_alert` | high or low heart-rate alerts from the watch |
| `silver_sleep_sessions` | each night or nap with duration and efficiency |
| `silver_sleep_stages` | light, deep, REM and awake segments |
| `silver_spo2`, `silver_spo2_minute` | blood oxygen per session and per minute |
| `silver_stress` | hourly stress (0 means no valid reading) |
| `silver_stress_minute` | minute stress; Samsung's level and flag stay out of AI answers |
| `silver_breathing` | guided breathing sessions |
| `silver_exercise` | each workout with weather and max heart rate (no GPS) |
| `silver_exercise_track` | workout minute track (speed, distance, calories) |
| `silver_body` | weight, height, body composition and BMI |
| `silver_nutrition` | meals and their totals |
| `silver_water` | water intake |
| `silver_mood` | 1-5 mood and codes only, never notes, place or company |
| `silver_samsung_goals` | goals set inside Samsung Health |
| `silver_achievements` | badges and personal bests |

## Gold (dbt)

| Table | Grain | Used by |
|---|---|---|
| `gold_daily_health` | day: every metric, goal checks, `synthetic_parts` | everything |
| `gold_weekly_health` | week (Monday start), with change against the previous 4 weeks | dashboard, report, agent |
| `gold_hourly_summary` | hour: steps, heart rate, stress and context (asleep, workout, after a meal, sitting minutes) | patterns, Today tab |
| `gold_hourly_activity` | hour: steps (kept for older tiles) | dashboard |
| `gold_workout_summary` | workout: heart-rate zones, recovery 1 and 5 minutes after, pace | agent, report, dashboard |
| `gold_workouts` | workout: main columns (kept for older tiles) | report |
| `gold_wellness_daily` | day: wellness score and morning readiness score with their parts | Today tab, report, nudges |
| `gold_metric_baseline` | day × metric: value against your own previous 28 days, `is_anomaly` | flags, agent |
| `gold_sedentary_blocks` | sitting block during waking hours, `is_long` over the limit | sitting patterns, nudges |
| `gold_meal_walks` | lunch or dinner: walked after it or not, heart rate and stress 1-3 hours later | meal-walk patterns |
| `gold_overnight_hr` | night: overnight heart rate | readiness |
| `gold_day_timeline` | event: sleep, workout, meal, breathing, mood, alert, long sitting, high-stress hour | replay my day |

## Analytics (Python)

| Table | What it holds |
|---|---|
| `gold_health_flags` | day × flag: goal misses, low SpO2, heart-rate alerts, unusual values, low readiness; `is_synthetic` |
| `gold_patterns` | learned pattern with evidence, effect, confidence, confirmations, active or not, `uses_synthetic` |
| `gold_nudges` | next day's suggestions with time, reason and the pattern behind them; `is_synthetic` |
| `gold_correlations` | metric pairs, same day and next day, with r, sample size and strength |

## Memory

| Store | Tables |
|---|---|
| Lakebase Postgres (default), schema `pulselake` | `agent_conversations`, `agent_memories` |
| Delta (fallback) | `agent_conversations`, `agent_memory_events` |

Memory kinds: preference, goal, fact, observation, rule. Rules come from patterns confirmed 3 times.

## Test-data marks

| Column | Where | Meaning |
|---|---|---|
| `is_synthetic` | bronze JSON, flags, nudges | built from generated test data |
| `synthetic_parts` | gold daily | which parts of that day came from test data |
| `uses_synthetic` | patterns, correlations | most of its days rely on test data |
