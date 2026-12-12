# PulseLake in plain language

Questions people ask, with answers you can say out loud. The first part is for anyone;
the second is for engineers and architects.

## For anyone

**What is PulseLake?**
It's my personal health data platform. My Galaxy Fit3 watch records steps, sleep, heart rate,
stress and blood oxygen. PulseLake collects all of it every day, cleans it, and turns it into
a dashboard, a weekly report and an assistant I can ask questions like "how did I sleep this
week?" or "what lowers my stress?".

**What problem does it solve?**
Samsung Health shows numbers, but it doesn't connect them or tell me what to change. I wanted
to know things like "on days I sleep under 6 hours, do I walk less?" and to get a nudge when I've
been sitting too long. PulseLake answers those questions from my own history.

**What are my goals in it?**
At least 6,000 steps a day, at least 7 hours of sleep, and staying active through the day rather
than sitting for hours. There are placeholders for more, like bedtime and weight.

**How does the data get there?**
The watch syncs to Samsung Health on my phone. Samsung Health shares it with Android's Health
Connect. A small app I built reads Health Connect and uploads the new data to Databricks twice a
day. Once a month I also upload the full Samsung export, which has the extra detail like stress.

**What does it show me?**
- A **Today** page with a morning readiness score, today's nudges, and a replay of any day hour by hour.
- A **dashboard** with trends for steps, sleep, heart rate, stress, workouts and weight.
- An **Ask** page where I type a question and get an answer with a chart.
- A **weekly PDF** every Monday with my numbers, charts and a short summary.

**What is the readiness score?**
A 0-100 score each morning from last night's sleep, how much my heart rate dropped overnight and
my resting heart rate against my own normal. High means a good day to push; low means take it easy.

**Does it learn about me?**
Yes. Every day it tests patterns in my data, for example "my stress peaks around 11:00" or
"I walk 30% less after a short night". When a pattern holds up three times, it becomes a learned
rule in its memory, and it starts giving me nudges based on it, like a walking break before the
hour I usually sit longest. If the pattern stops being true, it drops the rule.

**Is it a doctor?**
No. It gives wellness insights, not diagnoses. It says when data is missing, and if it sees
low blood oxygen or repeated heart-rate alerts it says so plainly and suggests seeing a doctor.

**Is my data private?**
The code is public on GitHub; my data is not. Data stays in my own Databricks workspace. The repo
has a check that blocks health files, tokens and GPS points from being committed. Location,
photos, friends and my mood notes are dropped or never shown.

**Which AI does it use?**
A model hosted by Databricks (Llama 3.3 70B by default). The data never goes to an outside AI service.
I can switch to another Databricks model by changing one setting.

**What does it cost?**
Nothing. It runs on Databricks Free Edition, within its fair-usage limits, and the phone app and
its build are free. If I ever move to a paid workspace, the AI model calls are the main cost.

**Why is some data marked "test data"?**
Samsung's minute-by-minute files weren't all available yet, so I generated realistic test data to
build those features. Anything built on test data is labelled and never shown as a real insight.
When the full export is loaded, the same code uses the real files.

**What comes next?**
PulseLake is the health part of my Personal OS. Next I plan to join my calendar, journal, habits and
tasks, so it can answer things like "do back-to-back meetings raise my stress?".

## For engineers and architects

**What's the architecture in one breath?**
Phone and export files land in a Unity Catalog volume. A daily Databricks job runs Python ingest
to bronze Delta tables, dbt on the SQL warehouse for silver and gold, then Python analytics for flags,
patterns, nudges and correlations. A Databricks App hosts a tool-calling agent on a Foundation Model
endpoint, with memory in Lakebase Postgres. An AI/BI dashboard and a weekly PDF job read the gold tables.
Everything is deployed with a Databricks Asset Bundle.

**Why a medallion layout?**
Raw files are kept untouched so I can rebuild anything. Bronze stores rows as text so a new Samsung
column never breaks ingest. Silver types and cleans. Gold is shaped per question, so the dashboard,
agent and report read small tables.

**Why dbt and not just PySpark?**
SQL transformations are easier to read and review, dbt tests run with every build, and lineage comes
free. Python is kept for what SQL is bad at: parsing Samsung's odd CSV format and statistics.

**How does incremental loading work?**
Ingest records each file it has read and only reads new ones. Health Connect uploads overlap by two
days, and silver de-duplicates by record id, so re-sent records don't double count.

**How does the agent work?**
It's a loop: the model gets a system prompt with my goals, patterns and learned rules, picks from 22
tools, the tools query gold tables on the warehouse, and the model writes the answer with a chart spec.
Tools return aggregates, never minute rows, which keeps prompts small and data exposure low. A SQL
guard lets `run_sql` run one SELECT on an allow-list of tables.

**Why does the agent run in the app and not on a serving endpoint?**
Free Edition limits serving endpoints. Running the loop in the app costs nothing extra and the model
call still goes to a Databricks endpoint. The same agent is also packaged as an MLflow ResponsesAgent
if I want a serving endpoint later.

**How is memory designed?**
One interface with three backends: Lakebase Postgres (default), Delta tables (fallback) and a JSON file
(local). It stores conversations and memories of kinds preference, goal, fact, observation and rule.
Learned rules are synced from confirmed patterns.

**How are patterns found and kept honest?**
Each detector compares groups of days (for example short-sleep days against normal days), needs a
minimum sample, and records effect size and confidence. Pattern history counts confirmations. Correlations
need at least 20 days and are labelled as correlation, not cause.

**How do you avoid showing fake insights from synthetic data?**
Synthetic rows carry `is_synthetic` from bronze onwards. Gold tables list `synthetic_parts` per day. A
pattern is marked `uses_synthetic` when most of its days rely on test data. The agent, app, dashboard and
report filter or label them.

**How is it made reusable?**
Catalog, schema, goals, thresholds and model endpoint are configuration. The SQL client hides whether
it's Spark or the warehouse, so the same analytics code runs in jobs, the app and tests. New life areas
plug in as new schemas with the same layers.

**How is it tested?**
pytest covers parsing, the SQL guard, analytics, memory backends (including Postgres), the agent with a
fake model, the PDF and the repo data guard. An end-to-end test generates data and runs bronze, dbt and
analytics on a local Spark warehouse. dbt tests run on every build.

**How is the phone sync secured?**
The app talks HTTPS only to a Databricks host, stores the token encrypted on the phone, and writes to one
volume folder. The token is never in the APK or the repo.

**What are the known limits?**
Stress isn't shared to Health Connect by Samsung, so it updates with each export. Some features
(minute-level sitting, stress and heart rate) are on test data until a full export with `jsons/` is loaded.
Free Edition can't send email, so the PDF is downloaded from the app.
