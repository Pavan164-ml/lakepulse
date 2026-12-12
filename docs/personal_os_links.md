# Personal OS links (design only)

PulseLake is the health part of a bigger Personal OS. This page plans how other parts of
your life join the health data later. **There is no ingestion code for these yet.** Each
section says what would come in, how it gets into Databricks, and what it would let the
agent learn.

## 1. One catalog, one schema per life area

```
personal_os                 (Unity Catalog catalog)
├── health                  PulseLake (built)
├── calendar                meetings, focus blocks, travel        (phase 1)
├── journal                 Notion journal: mood, energy, tags     (phase 1)
├── habits                  habit tracker check-ins                (phase 2)
├── tasks                   Notion tasks: created, done, overdue   (phase 2)
├── career                  learning hours, job search, reviews    (later)
└── finance                 spend by category, no account numbers  (later)
```

Every area follows the same three layers PulseLake uses:

| Layer | What it holds | Example |
|---|---|---|
| `raw` volume | files exactly as exported | `personal_os.calendar.raw/2026-12-12/events.json` |
| bronze | rows as text, plus file name and load time | `bronze_calendar_events` |
| gold | one tidy table per question, keyed by **date** (and **hour** where useful) | `gold_calendar_daily`, `gold_calendar_hourly` |

The shared keys are `local_date` (in Asia/Kolkata) and `local_hour`. Every gold table in
every area has them, so any two areas join with a plain `JOIN ... USING (local_date)`.

A cross-area schema `personal_os.insights` would hold the joined views and the patterns
found across areas, so health tables never depend on other areas being present.

## 2. Getting data in on Free Edition

Databricks Free Edition limits outbound internet from serverless compute, so a job inside
Databricks can't reliably call the Google Calendar or Notion APIs. The design avoids that:
**data is pushed into the volume from outside**, the same way the phone app pushes Health Connect files.

| Source | How it gets to the volume | Cost |
|---|---|---|
| Google Calendar | A scheduled GitHub Actions workflow in a private repo reads the calendar with a read-only Google token and uploads one JSON file per day with the Databricks Files API | free (GitHub Actions minutes) |
| Notion journal and tasks | Same workflow pattern with a Notion integration token that can see only those two databases | free |
| Habit tracker | The app's CSV export dropped into Google Drive, then copied by the workflow; or manual upload in the PulseLake app | free |
| Career, finance | Monthly CSV export uploaded by hand | free |

Tokens live in GitHub Actions secrets and a Databricks token with only `WRITE VOLUME` on
the raw volumes. None of them go in the public repo.

If outbound internet from Databricks becomes available on your plan later, the same
reader code can run as a Databricks job instead, and the workflow can be switched off.

## 3. What each area adds (first tables)

### Calendar (phase 1)
- `gold_calendar_hourly`: local_date, local_hour, meeting_minutes, is_focus_block, is_travel
- `gold_calendar_daily`: meeting_count, meeting_hours, first_meeting_hour, last_meeting_hour, back_to_back_blocks
- Privacy: keep event titles out of gold; store only a category you choose (work, personal, gym, travel).

### Notion journal (phase 1)
- `gold_journal_daily`: local_date, mood_score (1-5), energy_score (1-5), tags (array)
- Privacy: the journal text stays in raw only and is never shown in the app, the repo or reports.

### Habit tracker (phase 2)
- `gold_habits_daily`: local_date, habit, done (boolean), streak

### Notion tasks (phase 2)
- `gold_tasks_daily`: local_date, created, completed, overdue, deep_work_tasks

### Career and finance (later)
- `gold_career_weekly`: learning_hours, applications, interviews
- `gold_finance_daily`: spend by category only (food, delivery, travel, health). No account or card numbers.

## 4. Joins and the insights they unlock

| Join | Question the agent can answer |
|---|---|
| calendar hourly × health hourly stress | "Do back-to-back meetings raise my stress, and how long does it take to come down?" |
| calendar hourly × sedentary blocks | "Which meetings leave me sitting the longest? Where can a walking break fit?" Sitting nudges then avoid meeting hours. |
| calendar daily × sleep | "Do late meetings shorten my sleep?" |
| journal mood × readiness | "Is my mood better on high-readiness mornings?" |
| journal energy × steps and workouts | "Which activities lift my energy the next day?" |
| habits × sleep and recovery | "Does my no-screens habit help my sleep?" |
| tasks completed × sleep and steps | "Am I more productive after 7 hours of sleep?" |
| finance food delivery × steps and sleep | "Do I order in more on low-sleep days?" |

The agent already has the pieces for this: `get_correlations` (lagged correlations with a
minimum sample size), learned patterns that become rules in memory after 3 confirmations,
and nudges. Cross-area patterns would use the same `Pattern` shape with a new
`category` such as `calendar_stress`, so they appear in the app and the weekly report
with no UI change.

Correlation is not cause, and the agent keeps saying so.

## 5. Phases

| Phase | What | Needs from you |
|---|---|---|
| 0 (done) | Health: Fit3 + Samsung Health + Health Connect | the export and the phone app |
| 1 | Calendar and Notion journal | which calendar, the journal database, mood scale |
| 2 | Habits and Notion tasks | habit tracker app name, tasks database |
| 3 | Career and finance (monthly CSV) | which exports you can produce |
| 4 | Cross-area insights in the app and report | which questions matter most |

## 6. Code that is already reusable for this

- `pulselake.config.Config`: catalog and schema are settings, so a new area is a new config file.
- `pulselake.pipeline.bronze`: reads any CSV or NDJSON folder into a bronze table with file name and load time.
- dbt project layout (`transform/`): add `models/<area>/` with its own sources.
- `pulselake.analytics.patterns.Pattern` and `merge_history`: confirmation counts and active or inactive status.
- `pulselake.memory.rules.sync_rules`: turns confirmed patterns into learned rules for any area.
- `pulselake.agent.tools`: add a tool per gold table; the SQL guard already limits reads to allowed tables.
