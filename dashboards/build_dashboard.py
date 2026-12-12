"""Generate the AI/BI (Lakeview) dashboard file from Python, so it is versioned and reproducible.

    python dashboards/build_dashboard.py --catalog personal_os --schema health

writes ``dashboards/pulselake_health.lvdash.json``, which the bundle deploys. After deploying you can
edit the dashboard freely in the Databricks UI (no extra cost); to keep UI edits in git, run
``databricks bundle generate dashboard --existing-id <id>`` or re-export the JSON.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

BLUE, ORANGE = "#257de0", "#f47230"


def dataset(name: str, title: str, sql: str) -> dict:
    return {"name": name, "displayName": title, "queryLines": [line + "\n" for line in sql.strip().splitlines()]}


def field(name: str, expr: str | None = None) -> dict:
    return {"name": name, "expression": expr or f"`{name}`"}


def query(ds: str, fields: list[dict], name: str = "main_query", disaggregated: bool = False) -> dict:
    return {"name": name, "query": {"datasetName": ds, "fields": fields, "disaggregated": disaggregated}}


def pos(x, y, w, h) -> dict:
    return {"x": x, "y": y, "width": w, "height": h}


def text(name: str, lines: list[str], p: dict) -> dict:
    return {"widget": {"name": name, "multilineTextboxSpec": {"lines": lines}}, "position": p}


def counter(name: str, ds: str, agg: str, col: str, title: str, p: dict) -> dict:
    alias = f"{agg.lower()}({col})"
    return {"widget": {"name": name, "queries": [query(ds, [field(alias, f"{agg}(`{col}`)")])],
                       "spec": {"version": 2, "widgetType": "counter",
                                "encodings": {"value": {"fieldName": alias, "displayName": title}},
                                "frame": {"showTitle": True, "title": title}}},
            "position": p}


def xy_chart(name: str, kind: str, ds: str, x: str, y: str, agg: str, title: str, p: dict,
             color: str = BLUE, color_by: str | None = None, x_type: str = "temporal") -> dict:
    alias = f"{agg.lower()}({y})"
    fields = [field(x), field(alias, f"{agg}(`{y}`)")]
    enc: dict = {"x": {"fieldName": x, "scale": {"type": x_type}, "displayName": x.replace("_", " ")},
                 "y": {"fieldName": alias, "scale": {"type": "quantitative"}, "displayName": title}}
    if color_by:
        fields.append(field(color_by))
        enc["color"] = {"fieldName": color_by, "scale": {"type": "categorical"}, "displayName": color_by}
    else:
        enc["color"] = {"value": color}  # single series: one fixed colour, no legend
    return {"widget": {"name": name, "queries": [query(ds, fields)],
                       "spec": {"version": 3, "widgetType": kind, "encodings": enc,
                                "frame": {"showTitle": True, "title": title}}},
            "position": p}


def table(name: str, ds: str, cols: list[str], title: str, p: dict) -> dict:
    return {"widget": {"name": name, "queries": [query(ds, [field(c) for c in cols], disaggregated=True)],
                       "spec": {"version": 1, "widgetType": "table",
                                "encodings": {"columns": [{"fieldName": c, "displayName": c.replace("_", " ")}
                                                          for c in cols]},
                                "frame": {"showTitle": True, "title": title}}},
            "position": p}


def date_filter(name: str, targets: list[tuple[str, str]], p: dict) -> dict:
    """One date-range picker that filters every listed (dataset, date column)."""
    queries, fields = [], []
    for i, (ds, col) in enumerate(targets):
        qn = f"f_{ds}_{i}"
        queries.append(query(ds, [field(col), field(f"{col}_associativity",
                                                  "COUNT_IF(`associative_filter_predicate_group`)")], name=qn))
        fields.append({"fieldName": col, "displayName": col, "queryName": qn})
    return {"widget": {"name": name, "queries": queries,
                       "spec": {"version": 2, "widgetType": "filter-date-range-picker",
                                "encodings": {"fields": fields}, "frame": {"showTitle": True, "title": "Dates"}}},
            "position": p}


def build(catalog: str, schema: str) -> dict:
    ns = f"{catalog}.{schema}" if catalog else schema
    datasets = [
        dataset("daily", "Daily health", f"SELECT * FROM {ns}.gold_daily_health"),
        dataset("weekly", "Weekly health", f"SELECT * FROM {ns}.gold_weekly_health"),
        dataset("hourly", "Hourly steps", f"""
SELECT local_date, hour, weekday, steps,
       CASE WHEN weekday IN ('Sat', 'Sun') THEN 'weekend' ELSE 'weekday' END AS day_type
FROM {ns}.gold_hourly_activity"""),
        dataset("workouts", "Workouts", f"SELECT * FROM {ns}.gold_workout_summary"),
        # Flags and patterns built on generated test data are left out: they are not real insights.
        dataset("flags", "Health flags", f"""
SELECT * FROM {ns}.gold_health_flags WHERE NOT coalesce(is_synthetic, false)"""),
        dataset("patterns", "Learned patterns", f"""
SELECT statement, suggestion, confidence, times_confirmed, first_seen, last_seen
FROM {ns}.gold_patterns WHERE active AND NOT coalesce(uses_synthetic, false) ORDER BY times_confirmed DESC"""),
        dataset("wellness", "Readiness and wellness", f"""
SELECT local_date, readiness_score, readiness_band, wellness_score, sleep_debt_7d_hours,
       CASE WHEN is_synthetic THEN 'includes test data' ELSE 'real' END AS data_kind
FROM {ns}.gold_wellness_daily"""),
        dataset("hourly_ctx", "Hourly stress and sitting", f"""
SELECT local_date, hour, CASE WHEN is_weekend THEN 'weekend' ELSE 'workday' END AS day_type,
       avg_stress, sedentary_min, steps
FROM {ns}.gold_hourly_summary WHERE NOT asleep"""),
        dataset("nudges", "Today's nudges", f"""
SELECT time_hint, category, message, reason FROM {ns}.gold_nudges
WHERE NOT coalesce(is_synthetic, false) ORDER BY time_hint"""),
        dataset("meal_walks", "After-meal walks", f"""
SELECT local_date, meal, CASE WHEN walked THEN 'walked after' ELSE 'no walk' END AS after_meal,
       avg_stress_1_3h, avg_hr_1_3h FROM {ns}.gold_meal_walks"""),
    ]
    overview = [
        text("title", ["# PulseLake: your health at a glance",
                       "Fit3 + Samsung Health data, refreshed daily. Goals: 6,000 steps, 7 h sleep, "
                       "no sitting stretch over 60 min."], pos(0, 0, 4, 2)),
        date_filter("dates", [("daily", "local_date"), ("hourly", "local_date"), ("workouts", "local_date"),
                              ("flags", "local_date")], pos(4, 0, 2, 2)),
        counter("c_steps", "daily", "AVG", "steps", "Avg daily steps", pos(0, 2, 1, 3)),
        counter("c_sleep", "daily", "AVG", "sleep_hours", "Avg sleep (h)", pos(1, 2, 1, 3)),
        counter("c_rhr", "daily", "AVG", "resting_hr", "Avg resting HR", pos(2, 2, 1, 3)),
        counter("c_sit", "daily", "AVG", "longest_sitting_min", "Avg longest sitting (min)", pos(3, 2, 1, 3)),
        counter("c_active", "daily", "AVG", "active_hours", "Avg active hours", pos(4, 2, 1, 3)),
        counter("c_work", "daily", "SUM", "workouts", "Workouts", pos(5, 2, 1, 3)),
        xy_chart("steps", "bar", "daily", "local_date", "steps", "SUM", "Steps per day", pos(0, 5, 3, 6)),
        xy_chart("sleep", "bar", "daily", "local_date", "sleep_hours", "SUM", "Sleep hours per night", pos(3, 5, 3, 6)),
        xy_chart("rhr", "line", "daily", "local_date", "resting_hr", "AVG", "Resting heart rate", pos(0, 11, 3, 6)),
        xy_chart("sit", "bar", "daily", "local_date", "longest_sitting_min", "MAX", "Longest sitting stretch (min)",
                 pos(3, 11, 3, 6), color=ORANGE),
        xy_chart("hours", "bar", "hourly", "hour", "steps", "AVG", "Average steps by hour of day", pos(0, 17, 6, 6),
                 color_by="day_type", x_type="categorical"),
        xy_chart("stress", "line", "daily", "local_date", "avg_stress", "AVG", "Average stress", pos(0, 23, 3, 6),
                 color=ORANGE),
        xy_chart("weight", "line", "daily", "local_date", "weight_kg", "AVG", "Weight (kg)", pos(3, 23, 3, 6)),
    ]
    insights = [
        text("ins_title", ["# What the data says about you",
                           "Patterns are re-checked every day; *times confirmed* grows while a pattern holds."],
             pos(0, 0, 6, 2)),
        table("patterns_t", "patterns", ["statement", "suggestion", "confidence", "times_confirmed", "first_seen"],
              "Learned patterns", pos(0, 2, 6, 8)),
        table("flags_t", "flags", ["local_date", "flag", "severity", "message", "suggestion"], "Nudges",
              pos(0, 10, 6, 8)),
        xy_chart("w_steps", "bar", "weekly", "week_start", "avg_steps", "AVG", "Average steps per week", pos(0, 18, 3, 6)),
        xy_chart("w_sleep", "bar", "weekly", "week_start", "avg_sleep_hours", "AVG", "Average sleep per week (h)",
                 pos(3, 18, 3, 6)),
        table("workouts_t", "workouts", ["local_date", "exercise", "duration_min", "calories", "avg_hr", "hard_min",
                                         "hr_drop_1min", "sleep_hours_after"], "Workouts", pos(0, 24, 6, 8)),
    ]
    recovery = [
        text("rec_title", ["# Recovery, stress and sitting",
                           "Readiness = sleep, overnight heart-rate dip, resting heart rate vs your usual, sleep debt. "
                           "Hourly stress and sitting use generated minute data until the full export is loaded."],
             pos(0, 0, 4, 2)),
        date_filter("rec_dates", [("wellness", "local_date"), ("hourly_ctx", "local_date"), ("workouts", "local_date"),
                                  ("meal_walks", "local_date")], pos(4, 0, 2, 2)),
        table("nudges_t", "nudges", ["time_hint", "category", "message", "reason"], "Nudges for today", pos(0, 2, 6, 5)),
        xy_chart("ready", "line", "wellness", "local_date", "readiness_score", "AVG", "Morning readiness (0-100)",
                 pos(0, 7, 3, 6)),
        xy_chart("well", "line", "wellness", "local_date", "wellness_score", "AVG", "Daily wellness score (0-100)",
                 pos(3, 7, 3, 6)),
        xy_chart("stress_hour", "bar", "hourly_ctx", "hour", "avg_stress", "AVG", "Stress by hour of day",
                 pos(0, 13, 3, 6), color_by="day_type", x_type="categorical"),
        xy_chart("sit_hour", "bar", "hourly_ctx", "hour", "sedentary_min", "AVG", "Sitting minutes per hour",
                 pos(3, 13, 3, 6), color_by="day_type", x_type="categorical"),
        xy_chart("hard", "bar", "workouts", "local_date", "hard_min", "SUM", "Minutes in heart-rate zones 4-5",
                 pos(0, 19, 3, 6), color=ORANGE),
        xy_chart("recov", "line", "workouts", "local_date", "hr_drop_1min", "AVG",
                 "Heart-rate drop 1 min after workouts (higher = fitter)", pos(3, 19, 3, 6)),
        xy_chart("meal", "bar", "meal_walks", "after_meal", "avg_stress_1_3h", "AVG",
                 "Stress 1-3 h after meals", pos(0, 25, 3, 6), x_type="categorical"),
        xy_chart("debt", "line", "wellness", "local_date", "sleep_debt_7d_hours", "AVG", "Sleep debt, last 7 nights (h)",
                 pos(3, 25, 3, 6), color=ORANGE),
    ]
    return {"datasets": datasets,
            "pages": [{"name": "overview", "displayName": "Overview", "layout": overview, "pageType": "PAGE_TYPE_CANVAS"},
                      {"name": "insights", "displayName": "Patterns and nudges", "layout": insights,
                       "pageType": "PAGE_TYPE_CANVAS"},
                      {"name": "recovery", "displayName": "Recovery and stress", "layout": recovery,
                       "pageType": "PAGE_TYPE_CANVAS"}]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", default="personal_os")
    ap.add_argument("--schema", default="health")
    ap.add_argument("--out", default=str(Path(__file__).with_name("pulselake_health.lvdash.json")))
    a = ap.parse_args()
    Path(a.out).write_text(json.dumps(build(a.catalog, a.schema), indent=2))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
