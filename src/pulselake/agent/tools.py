"""The agent's tools: small, typed functions over the gold tables and memory.

Each tool returns ``{"data": [...rows...], "chart": {...} | None, "note": str | None}``. The model
sees the rows (trimmed); the app also gets the chart hint and draws it, so answers come with graphs.
Add a tool by writing a function and registering it with ``@tool`` - nothing else changes.

Rules every tool follows (from the data spec):
* Aggregates only. No tool returns minute rows, and the free SQL tool can't read minute tables.
* Rows built from generated test data carry ``is_synthetic`` (or ``synthetic_parts``) and a note,
  so the model labels them and never presents them as the user's real results.
* No GPS, Samsung mood notes, Samsung stress ``level``/``flag`` or ``sleep.factor_*`` ever reach
  the model; those columns are dropped at ingestion or never exposed.
* Obsidian note text does reach the model, but only from the folders in ``vault.folders``.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from pulselake import vault_notes
from pulselake.agent import sql_guard
from pulselake.memory.base import KINDS, Memory

DAILY_METRICS = {
    "steps": "Steps walked", "active_min": "Active minutes", "active_hours": "Hours with 250+ steps",
    "inactive_hours": "Waking hours with little movement", "longest_sitting_min": "Longest sitting stretch (min)",
    "long_sitting_spells": "Sitting stretches over the limit", "exercise_min": "Exercise minutes",
    "calories": "Active calories", "distance_m": "Distance (m)",
    "sleep_hours": "Sleep (h)", "time_in_bed_min": "Time in bed (min)", "deep_min": "Deep sleep (min)",
    "rem_min": "REM sleep (min)", "light_min": "Light sleep (min)", "awake_min": "Awake in bed (min)",
    "sleep_score": "Samsung sleep score", "bedtime_min": "Bedtime (minutes after midnight, 1440 = 00:00)",
    "nap_min": "Nap minutes", "avg_hr": "Average heart rate", "resting_hr": "Resting heart rate",
    "max_hr": "Max heart rate", "avg_stress": "Average stress (0-100)", "max_stress": "Max stress",
    "avg_spo2": "Average blood oxygen %", "min_spo2": "Lowest blood oxygen %", "workouts": "Workouts",
    "workout_min": "Workout minutes", "walks": "Walks (tracked apart from workouts)",
    "walk_min": "Walking minutes", "weight_kg": "Weight (kg)", "bmi": "BMI", "body_fat_pct": "Body fat %",
    "steps_goal_met": "Steps goal met", "sleep_goal_met": "Sleep goal met", "sitting_ok": "No long sitting",
    "overnight_low_hr": "Lowest 5-min heart rate while asleep", "daytime_low_hr": "Lowest daytime heart rate",
    "overnight_dip_pct": "Overnight heart-rate dip vs the day (%)", "sleep_debt_7d_hours": "Sleep debt, last 7 nights (h)",
    "sleep_efficiency": "Sleep efficiency %", "hr_alerts": "Watch heart-rate alerts",
    "high_stress_minutes": "Minutes of high stress", "sedentary_min": "Sitting minutes in waking hours",
    "floors": "Floors climbed", "calories_in": "Calories eaten", "protein_g": "Protein (g)",
    "water_ml": "Water (ml)", "mood": "Mood check-in (1-5)", "breathing_min": "Guided breathing minutes",
}
# The free SQL tool may read these. Minute-level tables are left out on purpose: tools return aggregates.
READABLE_TABLES = {"gold_daily_health", "gold_weekly_health", "gold_hourly_summary", "gold_hourly_activity",
                   "gold_workout_summary", "gold_workouts", "gold_walks", "gold_habits_daily", "gold_checkins_daily", "gold_health_flags", "gold_patterns", "gold_nudges",
                   "gold_wellness_daily", "gold_metric_baseline", "gold_day_timeline", "gold_meal_walks",
                   "gold_sedentary_blocks", "gold_overnight_hr", "gold_correlations",
                   "silver_sleep_sessions", "silver_exercise", "silver_body", "silver_nutrition", "silver_water"}
SYNTHETIC_NOTE = ("Some rows come from generated test data (is_synthetic true or synthetic_parts set). Say so "
                  "plainly and don't present those numbers as the user's real results.")
MODEL_ROW_CAP = 60


@dataclass
class ToolContext:
    sql: Any
    cfg: Any
    memory: Any
    today: dt.date
    conversation_id: str | None = None


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable[..., dict]

    def spec(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.parameters}}


REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, properties: dict | None = None, required: list[str] | None = None):
    def wrap(fn):
        REGISTRY[name] = Tool(name, description, {"type": "object", "properties": properties or {},
                                                   "required": required or []}, fn)
        return fn
    return wrap


def _date(v: Any, default: dt.date) -> dt.date:
    if not v:
        return default
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return default


def _range(ctx: ToolContext, args: dict, days: int = 14) -> tuple[dt.date, dt.date]:
    end = _date(args.get("end_date"), ctx.today)
    start = _date(args.get("start_date"), end - dt.timedelta(days=days - 1))
    return min(start, end), max(start, end)


def _metrics(requested: list[str] | None, default: list[str]) -> list[str]:
    picked = [m for m in (requested or []) if m in DAILY_METRICS]
    return picked or default


def _synthetic(rows: list[dict]) -> bool:
    for r in rows:
        if r.get("is_synthetic") is True or r.get("uses_synthetic") is True or r.get("synthetic_parts"):
            return True
    return False


def _result(rows: list[dict], chart: dict | None = None, note: str | None = None) -> dict:
    """Package rows and add the synthetic-data note when any row needs it."""
    notes = [n for n in (note, SYNTHETIC_NOTE if _synthetic(rows) else None) if n]
    return {"data": rows, "chart": chart, "note": " ".join(notes) or None}


def _goal_status(rows: list[dict], goals: dict) -> str | None:
    """Say met / not met in words: the model has got this comparison backwards when left to do it."""
    lines = []
    for col, key in (("steps", "daily_steps"), ("sleep_hours", "sleep_hours")):
        goal = goals.get(key)
        for r in rows[-14:]:
            if goal and r.get(col) is not None:
                v = float(r[col])
                lines.append(f"{r['local_date']} {col} {v:g} {'met' if v >= goal else 'below'} goal {goal}")
    return "Goal status (worked out for you, use as is): " + "; ".join(lines) + "." if lines else None


# ---------------------------------------------------------------- data tools
@tool("get_daily_metrics",
      "Daily health numbers for a date range (defaults to the last 14 days). Use for questions about "
      "specific days, trends, or 'how did I do'. Available metrics: " + ", ".join(DAILY_METRICS),
      {"start_date": {"type": "string", "description": "YYYY-MM-DD"},
       "end_date": {"type": "string", "description": "YYYY-MM-DD"},
       "metrics": {"type": "array", "items": {"type": "string"}, "description": "Column names to return"}})
def get_daily_metrics(ctx: ToolContext, **args) -> dict:
    start, end = _range(ctx, args)
    cols = _metrics(args.get("metrics"), ["steps", "sleep_hours", "resting_hr", "longest_sitting_min",
                                          "workouts", "avg_stress"])
    rows = ctx.sql.query(
        f"SELECT local_date, {', '.join(cols)}, synthetic_parts FROM {ctx.cfg.table('gold_daily_health')} "
        "WHERE local_date BETWEEN :s AND :e ORDER BY local_date", {"s": start, "e": end})
    numeric = [c for c in cols if not c.endswith(("_met", "_ok"))][:3]
    missing = (end - start).days + 1 - len(rows)
    notes = [f"{missing} day(s) in this range have no data at all." if missing > 0 else None,
             _goal_status(rows, ctx.cfg.get("goals") or {})]
    note = " ".join(n for n in notes if n) or None
    return _result(rows, {"type": "line", "x": "local_date", "y": numeric,
                          "title": f"Daily {', '.join(numeric)} ({start} to {end})"}, note)


@tool("get_weekly_summary", "Week-by-week averages and goal counts (weeks start Monday). Use for 'this week', "
      "'last month', week comparisons and the weekly report.",
      {"weeks": {"type": "integer", "description": "How many recent weeks, default 4"}})
def get_weekly_summary(ctx: ToolContext, weeks: int = 4, **_) -> dict:
    rows = ctx.sql.query(
        f"SELECT * FROM {ctx.cfg.table('gold_weekly_health')} WHERE week_start <= :t "
        f"ORDER BY week_start DESC LIMIT {max(1, min(int(weeks), 52))}", {"t": ctx.today})
    rows = list(reversed(rows))
    return _result(rows, {"type": "bar", "x": "week_start", "y": ["avg_steps"], "title": "Average daily steps per week"})


@tool("get_health_flags", "Recent nudges where a day missed a goal or looked unusual (short sleep, long "
      "sitting, low blood oxygen, raised resting heart rate, watch heart-rate alerts, low readiness, days "
      "outside the user's own normal range).",
      {"days": {"type": "integer", "description": "Look back this many days, default 7"},
       "include_synthetic": {"type": "boolean", "description": "Also show flags built on generated test data"}})
def get_health_flags(ctx: ToolContext, days: int = 7, include_synthetic: bool = False, **_) -> dict:
    start = ctx.today - dt.timedelta(days=max(1, int(days)) - 1)
    where = "" if include_synthetic else "AND NOT coalesce(is_synthetic, false)"
    rows = ctx.sql.query(
        f"SELECT local_date, flag, severity, message, suggestion, is_synthetic FROM {ctx.cfg.table('gold_health_flags')} "
        f"WHERE local_date BETWEEN :s AND :e {where} ORDER BY local_date DESC", {"s": start, "e": ctx.today})
    return _result(rows)


@tool("get_patterns", "Patterns learned from the user's own history (sleep after workouts, stress peak hours, what "
      "lowers stress, sitting hours, meal walks, workout recovery, trends), with how many daily runs confirmed "
      "each. Use for 'what have you noticed' and advice.",
      {"include_inactive": {"type": "boolean"},
       "include_synthetic": {"type": "boolean", "description": "Also show patterns found in generated test data"}})
def get_patterns(ctx: ToolContext, include_inactive: bool = False, include_synthetic: bool = False, **_) -> dict:
    cond = [] if include_inactive else ["active"]
    if not include_synthetic:
        cond.append("NOT coalesce(uses_synthetic, false)")
    where = ("WHERE " + " AND ".join(cond)) if cond else ""
    rows = ctx.sql.query(
        f"SELECT pattern_id, category, statement, suggestion, confidence, samples, first_seen, last_seen, "
        f"times_confirmed, active, uses_synthetic FROM {ctx.cfg.table('gold_patterns')} {where} "
        "ORDER BY active DESC, times_confirmed DESC")
    return _result(rows)


@tool("get_workouts", "Workouts in a date range (classes, strength, runs, cycling...): type, duration, calories, "
      "heart rate, minutes in each heart-rate zone (z1 easy to z5 max), heart-rate drop 1 and 5 minutes after "
      "(recovery: bigger is better), pace, VO2 max estimate and the next night's sleep. Walks are NOT workouts and "
      "are left out unless include_walks is true; steps and walks come from get_daily_metrics. "
      "Defaults to the last 30 days.",
      {"start_date": {"type": "string"}, "end_date": {"type": "string"}, "include_walks": {"type": "boolean"}})
def get_workouts(ctx: ToolContext, include_walks: bool = False, **args) -> dict:
    start, end = _range(ctx, args, days=30)
    rows = ctx.sql.query(
        f"""SELECT local_date, start_local, exercise, family, duration_min, calories, avg_hr, max_hr,
                   z1_min, z2_min, z3_min, z4_min, z5_min, hard_min, hr_drop_1min, hr_drop_5min,
                   distance_m, pace_min_per_km, vo2_max, sleep_hours_after, is_synthetic
            FROM {ctx.cfg.table('gold_workout_summary')} WHERE local_date BETWEEN :s AND :e
            {'' if include_walks else "AND exercise <> 'walking'"}
            ORDER BY start_local""", {"s": start, "e": end})
    return _result(rows, {"type": "bar", "x": "local_date", "y": ["duration_min"], "color": "exercise",
                          "title": "Workout minutes"})


@tool("get_walks", "Walks in a date range: when they happened (weekday, hour, daypart), minutes, steps, cadence, "
      "heart rate and whether it followed a meal. Includes walks the watch did not record, found from step "
      "counts. Use for 'when do I usually walk', 'did I walk after dinner'. Defaults to the last 30 days.",
      {"start_date": {"type": "string"}, "end_date": {"type": "string"}})
def get_walks(ctx: ToolContext, **args) -> dict:
    start, end = _range(ctx, args, days=30)
    rows = ctx.sql.query(
        f"""SELECT local_date, start_local, weekday, daypart, minutes, steps, cadence_spm, avg_hr, recorded,
                   after_meal, is_synthetic
            FROM {ctx.cfg.table('gold_walks')} WHERE local_date BETWEEN :s AND :e ORDER BY start_local""",
        {"s": start, "e": end})
    return _result(rows)


@tool("get_habits", "Habit ticks by day for a date range: which habits were done (done = true) and the running "
      "streak. Use for 'how did my habits go this week'. Defaults to the last 14 days.",
      {"start_date": {"type": "string"}, "end_date": {"type": "string"}})
def get_habits(ctx: ToolContext, **args) -> dict:
    start, end = _range(ctx, args, days=14)
    rows = ctx.sql.query(
        f"""SELECT local_date, habit_id, done, streak, is_synthetic FROM {ctx.cfg.table('gold_habits_daily')}
            WHERE local_date BETWEEN :s AND :e ORDER BY local_date, habit_id""", {"s": start, "e": end})
    return _result(rows)


@tool("get_habit_streaks", "Current streak and completion rate (last 30 days) for each habit.", {})
def get_habit_streaks(ctx: ToolContext, **_) -> dict:
    rows = ctx.sql.query(
        f"""SELECT habit_id, max_by(streak, local_date) AS latest_streak, max(streak) AS best_streak,
                   round(100.0 * sum(CASE WHEN done THEN 1 ELSE 0 END) / 30, 0) AS pct_days_done_30d,
                   max(local_date) AS last_event, bool_or(is_synthetic) AS is_synthetic
            FROM {ctx.cfg.table('gold_habits_daily')} WHERE local_date > date_sub(:t, 30) GROUP BY habit_id
            ORDER BY habit_id""", {"t": ctx.today})
    return _result(rows)


@tool("get_checkins", "Evening check-ins (mood and energy, 1 to 5, and tags) for a date range. Defaults to the "
      "last 14 days.", {"start_date": {"type": "string"}, "end_date": {"type": "string"}})
def get_checkins(ctx: ToolContext, **args) -> dict:
    start, end = _range(ctx, args, days=14)
    rows = ctx.sql.query(
        f"""SELECT local_date, mood, energy, tags_json AS tags, is_synthetic FROM {ctx.cfg.table('gold_checkins_daily')}
            WHERE local_date BETWEEN :s AND :e ORDER BY local_date""", {"s": start, "e": end})
    return _result(rows, {"type": "line", "x": "local_date", "y": ["mood", "energy"], "title": "Mood and energy"})


@tool("get_class_goal_progress", "Progress on the weekly class goals (e.g. dance 2 a week, HRX 3 a week) for "
      "this week so far (Monday to today). Goals with no workout codes set yet are not listed.", {})
def get_class_goal_progress(ctx: ToolContext, **_) -> dict:
    import pandas as pd
    from pulselake.analytics.flags import class_goal_progress
    monday = ctx.today - dt.timedelta(days=ctx.today.weekday())
    rows = ctx.sql.query(
        f"""SELECT local_date, exercise_code, code_source FROM {ctx.cfg.table('gold_workout_summary')}
            WHERE local_date >= :s""", {"s": monday})
    data = class_goal_progress(pd.DataFrame(rows, columns=["local_date", "exercise_code", "code_source"]), ctx.cfg, monday)
    return {"data": [{**c, "week_start": str(monday)} for c in data], "chart": None}


HOURLY_METRICS = {"steps": "steps", "avg_hr": "avg_hr", "avg_stress": "avg_stress",
                  "high_stress_min": "high_stress_min", "sedentary_min": "sedentary_min", "active_hour": "active_hour"}


@tool("get_hourly_pattern", "Average of a metric for each hour of the day over a date range, split into workdays "
      "and weekends. Metrics: steps, avg_hr, avg_stress, high_stress_min, sedentary_min, active_hour. Use for "
      "'when do I sit most', 'when is my stress highest', 'when am I active'.",
      {"metric": {"type": "string", "enum": list(HOURLY_METRICS)},
       "start_date": {"type": "string"}, "end_date": {"type": "string"}}, ["metric"])
def get_hourly_pattern(ctx: ToolContext, metric: str = "steps", **args) -> dict:
    col = HOURLY_METRICS.get(metric, "steps")
    start, end = _range(ctx, args, days=28)
    val = f"avg(cast({col} AS double))" if col != "active_hour" else "avg(CASE WHEN active_hour THEN 1.0 ELSE 0 END)"
    rows = ctx.sql.query(
        f"""SELECT hour, CASE WHEN is_weekend THEN 'weekend' ELSE 'workday' END AS day_type,
                   round({val}, 1) AS {metric}, count(DISTINCT local_date) AS days,
                   bool_or(is_synthetic) AS is_synthetic
            FROM {ctx.cfg.table('gold_hourly_summary')}
            WHERE local_date BETWEEN :s AND :e AND NOT asleep AND {col} IS NOT NULL
            GROUP BY 1, 2 ORDER BY 2, 1""", {"s": start, "e": end})
    note = None if rows else "No hourly data in this range."
    return _result(rows, {"type": "bar", "x": "hour", "y": [metric], "color": "day_type",
                          "title": f"{metric} by hour ({start} to {end})"}, note)


@tool("get_hourly_activity", "Average steps for each hour of the day (older, simpler version of get_hourly_pattern).",
      {"days": {"type": "integer", "description": "Look back this many days, default 28"}})
def get_hourly_activity(ctx: ToolContext, days: int = 28, **_) -> dict:
    start = ctx.today - dt.timedelta(days=max(1, int(days)) - 1)
    return get_hourly_pattern(ctx, metric="steps", start_date=start.isoformat(), end_date=ctx.today.isoformat())


@tool("get_body_trend", "Weight, BMI, body fat and muscle over time (one row per weigh-in, plus the change).",
      {"start_date": {"type": "string"}, "end_date": {"type": "string"}})
def get_body_trend(ctx: ToolContext, **args) -> dict:
    start, end = _range(ctx, args, days=180)
    rows = ctx.sql.query(
        f"""SELECT local_date, round(avg(weight_kg), 1) AS weight_kg, round(avg(bmi), 1) AS bmi,
                   round(avg(body_fat_pct), 1) AS body_fat_pct, round(avg(skeletal_muscle_kg), 1) AS skeletal_muscle_kg
            FROM {ctx.cfg.table('silver_body')} WHERE local_date BETWEEN :s AND :e AND weight_kg IS NOT NULL
            GROUP BY local_date ORDER BY local_date""", {"s": start, "e": end})
    note = None
    if len(rows) >= 2:
        note = f"Change over the range: {float(rows[-1]['weight_kg']) - float(rows[0]['weight_kg']):+.1f} kg."
    elif not rows:
        note = "No weigh-ins in this range."
    return _result(rows, {"type": "line", "x": "local_date", "y": ["weight_kg"], "title": "Weight (kg)"}, note)


@tool("get_nutrition", "Daily food and drink totals: calories, protein, carbs, fat, caffeine, meals logged, water.",
      {"start_date": {"type": "string"}, "end_date": {"type": "string"}})
def get_nutrition(ctx: ToolContext, **args) -> dict:
    start, end = _range(ctx, args, days=14)
    rows = ctx.sql.query(
        f"""SELECT n.local_date, round(sum(n.kcal)) AS kcal, round(sum(n.protein_g)) AS protein_g,
                   round(sum(n.carbs_g)) AS carbs_g, round(sum(n.fat_g)) AS fat_g,
                   round(sum(n.caffeine_mg)) AS caffeine_mg, count(DISTINCT n.meal) AS meals,
                   max(w.water_ml) AS water_ml
            FROM {ctx.cfg.table('silver_nutrition')} n
            LEFT JOIN (SELECT local_date, sum(ml) AS water_ml FROM {ctx.cfg.table('silver_water')} GROUP BY 1) w
              ON w.local_date = n.local_date
            WHERE n.local_date BETWEEN :s AND :e GROUP BY n.local_date ORDER BY n.local_date""", {"s": start, "e": end})
    note = None if rows else "No food logged in this range."
    return _result(rows, {"type": "bar", "x": "local_date", "y": ["kcal"], "title": "Calories eaten"}, note)


@tool("get_anomalies", "Days where a metric was well outside the user's own usual range (compared with the 28 days "
      "before), on the side that matters (e.g. resting heart rate high, sleep low).",
      {"days": {"type": "integer", "description": "Look back this many days, default 30"},
       "metric": {"type": "string", "description": "Optional: only this metric"}})
def get_anomalies(ctx: ToolContext, days: int = 30, metric: str | None = None, **_) -> dict:
    start = ctx.today - dt.timedelta(days=max(1, int(days)) - 1)
    params = {"s": start, "e": ctx.today}
    extra = ""
    if metric:
        extra, params["m"] = "AND metric = :m", metric
    rows = ctx.sql.query(
        f"""SELECT local_date, metric, value, baseline_median AS usual, z_score, direction, is_synthetic
            FROM {ctx.cfg.table('gold_metric_baseline')}
            WHERE is_anomaly AND local_date BETWEEN :s AND :e {extra} ORDER BY local_date DESC""", params)
    return _result(rows, None, None if rows else "Nothing unusual in this range.")


@tool("get_alerts", "Heart-rate alerts the watch raised (high or low heart rate while resting), per day, plus "
      "low blood-oxygen days. Several heart-rate alerts in a week means suggesting a doctor.",
      {"days": {"type": "integer", "description": "Look back this many days, default 30"}})
def get_alerts(ctx: ToolContext, days: int = 30, **_) -> dict:
    start = ctx.today - dt.timedelta(days=max(1, int(days)) - 1)
    rows = ctx.sql.query(
        f"""SELECT local_date, hr_alerts, low_hr_alerts, min_spo2, low_spo2_min
            FROM {ctx.cfg.table('gold_daily_health')}
            WHERE local_date BETWEEN :s AND :e AND (hr_alerts > 0 OR low_spo2_min > 0)
            ORDER BY local_date DESC""", {"s": start, "e": ctx.today})
    total = sum(int(r.get("hr_alerts") or 0) for r in rows)
    note = (f"{total} heart-rate alerts in {days} days." if rows else "No alerts in this range.")
    limit = ctx.cfg.get("thresholds.hr_alerts_per_week", 3)
    if total >= limit:
        note += " Several alerts: suggest the user shows these to a doctor (not a diagnosis)."
    return _result(rows, None, note)


@tool("replay_day", "Replay one day hour by hour: sleep, workouts, meals, sitting stretches, stressful hours, "
      "breathing, mood check-ins and alerts in time order, with the day's totals.",
      {"date": {"type": "string", "description": "YYYY-MM-DD, default the latest day"}})
def replay_day(ctx: ToolContext, date: str | None = None, **_) -> dict:
    day = _date(date, ctx.today)
    events = ctx.sql.query(
        f"""SELECT start_local, end_local, kind, label, value, is_synthetic FROM {ctx.cfg.table('gold_day_timeline')}
            WHERE local_date = :d ORDER BY start_local""", {"d": day})
    hours = ctx.sql.query(
        f"""SELECT hour, steps, avg_hr, avg_stress, sedentary_min, asleep, is_synthetic
            FROM {ctx.cfg.table('gold_hourly_summary')} WHERE local_date = :d ORDER BY hour""", {"d": day})
    totals = ctx.sql.query(
        f"""SELECT steps, sleep_hours, active_hours, longest_sitting_min, workouts, avg_stress, resting_hr,
                   synthetic_parts FROM {ctx.cfg.table('gold_daily_health')} WHERE local_date = :d""", {"d": day})
    rows = [{"part": "totals", **t} for t in totals] + [{"part": "event", **e} for e in events]
    parts = [f"{h['hour']}:00 {h['steps']}" for h in hours if h.get("steps")]
    note = f"Hourly steps: {', '.join(parts)}" if hours else None
    if not totals:
        note = f"No data for {day}."
    res = _result(rows + [{"part": "hour", **h} for h in hours], 
                  {"type": "bar", "x": "hour", "y": ["steps"], "title": f"Steps by hour on {day}"}, note)
    res["chart_data"] = hours
    return res


@tool("get_readiness", "Morning readiness (0-100: sleep, overnight heart-rate dip, resting heart rate vs usual, "
      "sleep debt) and the daily wellness score (steps, sleep, moving all day, sitting, stress), with the parts.",
      {"start_date": {"type": "string"}, "end_date": {"type": "string"}})
def get_readiness(ctx: ToolContext, **args) -> dict:
    start, end = _range(ctx, args, days=14)
    rows = ctx.sql.query(
        f"""SELECT local_date, readiness_score, readiness_band, wellness_score, sleep_part, overnight_dip_part,
                   recovery_part, sleep_debt_part, resting_hr, resting_hr_baseline, sleep_debt_7d_hours, synthetic_parts
            FROM {ctx.cfg.table('gold_wellness_daily')} WHERE local_date BETWEEN :s AND :e ORDER BY local_date""",
        {"s": start, "e": end})
    return _result(rows, {"type": "line", "x": "local_date", "y": ["readiness_score", "wellness_score"],
                          "title": "Readiness and wellness"})


@tool("get_nudges", "Today's suggested nudges with times and the reason behind each (from learned patterns).")
def get_nudges(ctx: ToolContext, **_) -> dict:
    rows = ctx.sql.query(
        f"""SELECT for_date, time_hint, category, message, reason, priority, is_synthetic
            FROM {ctx.cfg.table('gold_nudges')} ORDER BY priority, time_hint""")
    return _result(rows)


@tool("get_correlations", "How two daily metrics move together (same day or next day), with the number of days. "
      "Correlation is not cause; always say so.",
      {"metric": {"type": "string", "description": "Optional: only pairs that include this metric"}})
def get_correlations(ctx: ToolContext, metric: str | None = None, **_) -> dict:
    params, where = {}, "WHERE abs(r) >= 0.2"
    if metric:
        where += " AND (metric_a = :m OR metric_b = :m)"
        params["m"] = metric
    rows = ctx.sql.query(
        f"""SELECT metric_a, metric_b, lag_days, r, n, strength, uses_synthetic
            FROM {ctx.cfg.table('gold_correlations')} {where} ORDER BY abs(r) DESC LIMIT 20""", params)
    return _result(rows, None, "Correlation, not cause.")


@tool("compare_periods", "Compare averages of daily metrics between two date ranges (e.g. this month vs last).",
      {"a_start": {"type": "string"}, "a_end": {"type": "string"},
       "b_start": {"type": "string"}, "b_end": {"type": "string"},
       "metrics": {"type": "array", "items": {"type": "string"}}},
      ["a_start", "a_end", "b_start", "b_end"])
def compare_periods(ctx: ToolContext, **args) -> dict:
    cols = _metrics(args.get("metrics"), ["steps", "sleep_hours", "resting_hr", "longest_sitting_min"])
    sel = ", ".join(f"round(avg({c}), 2) AS {c}" for c in cols)
    t = ctx.cfg.table("gold_daily_health")
    rows = ctx.sql.query(
        f"""SELECT 'A' AS period, :as1 AS start_date, :ae1 AS end_date, {sel}, count(*) AS days FROM {t}
            WHERE local_date BETWEEN :as1 AND :ae1
            UNION ALL SELECT 'B', :bs1, :be1, {sel}, count(*) FROM {t} WHERE local_date BETWEEN :bs1 AND :be1""",
        {"as1": _date(args["a_start"], ctx.today), "ae1": _date(args["a_end"], ctx.today),
         "bs1": _date(args["b_start"], ctx.today), "be1": _date(args["b_end"], ctx.today)})
    return {"data": rows, "chart": {"type": "bar", "x": "period", "y": cols[:1], "title": f"{cols[0]}: A vs B"}}


@tool("data_coverage", "Which dates have data for each area (steps, sleep, heart rate, stress, oxygen, weight), and "
      "how many days rely on generated test data. Call this when an answer comes back empty, to explain what's missing.")
def data_coverage(ctx: ToolContext, **_) -> dict:
    t = ctx.cfg.table("gold_daily_health")
    parts = []
    for col in ("steps", "sleep_hours", "resting_hr", "avg_stress", "avg_spo2", "weight_kg", "workouts", "calories_in"):
        parts.append(f"SELECT '{col}' AS metric, min(local_date) AS first_day, max(local_date) AS last_day, "
                     f"count({col}) AS days_with_data FROM {t} WHERE {col} IS NOT NULL")
    parts.append(f"SELECT 'days using generated test data' AS metric, min(local_date), max(local_date), count(*) "
                 f"FROM {t} WHERE is_synthetic")
    return {"data": ctx.sql.query(" UNION ALL ".join(parts)), "chart": None}


@tool("run_sql", "Run one read-only SELECT on PulseLake tables when no other tool fits. Tables: "
      + ", ".join(sorted(READABLE_TABLES)) + ". gold_daily_health has one row per local_date. Aggregate; "
      "never list raw rows when a summary answers the question.",
      {"query": {"type": "string"}, "chart_x": {"type": "string"}, "chart_y": {"type": "string"}}, ["query"])
def run_sql(ctx: ToolContext, query: str, chart_x: str | None = None, chart_y: str | None = None, **_) -> dict:
    try:
        safe = sql_guard.check(query, READABLE_TABLES, ctx.cfg.namespace, ctx.cfg.get("agent.sql_row_limit", 500))
    except sql_guard.UnsafeSql as exc:
        return {"data": [], "error": str(exc), "chart": None}
    rows = ctx.sql.query(safe)
    chart = {"type": "line", "x": chart_x, "y": [chart_y], "title": chart_y} if chart_x and chart_y else None
    return _result(rows, chart)


# ---------------------------------------------------------------- Obsidian notes
JOURNAL = ("01 Daily", "02 Weekly")


@tool("search_notes",
      "Search the user's Obsidian notes: daily journal and habit properties, weekly reviews, decisions, tasks, "
      "career plan (DSA, system design, portfolio) and trackers such as slokas learned. Leave query empty to "
      "get the newest notes. Cite the note path in the answer.",
      {"query": {"type": "string", "description": "Keywords, e.g. 'sloka' or 'DSA trees'"},
       "folder": {"type": "string", "description": "Leave out unless sure. Only these exist: 01 Daily, 02 Weekly, "
                  "04 Decisions, 05 Tasks, 06 Career, 08 Trackers (slokas are in 08 Trackers)"},
       "start_date": {"type": "string", "description": "YYYY-MM-DD, dated notes only"},
       "end_date": {"type": "string", "description": "YYYY-MM-DD, dated notes only"}})
def search_notes(ctx: ToolContext, query: str | None = None, folder: str | None = None, **args) -> dict:
    every = _vault_rows(ctx)
    in_folder = every
    if folder:  # a made-up folder name falls back to all folders
        in_folder = [r for r in every if r["folder"].lower() == folder.lower()] or every
    rows = in_folder
    if args.get("start_date") or args.get("end_date"):
        start, end = _date(args.get("start_date"), dt.date.min), _date(args.get("end_date"), dt.date.max)
        rows = [r for r in rows if r.get("local_date") and start <= _date(r["local_date"], dt.date.min) <= end]
    # Loosen one filter at a time, dates first: trackers such as slokas have no date, and dropping the
    # folder too early would let newer daily notes push them out of the results.
    found = vault_notes.search(rows, query)
    note = None
    if args.get("start_date") and rows and (end - start).days <= 14:
        # a week or two: return every note of the period, journal in full. Keywords would hide days.
        found = [{"path": r["path"], "date": r.get("local_date"), "properties": r.get("properties"),
                  "excerpt": (r.get("content") or "")[:8000 if r["folder"] in JOURNAL else 600]}
                 for r in sorted(rows, key=lambda r: (r["folder"] not in JOURNAL, str(r["local_date"])))]
        note = "Every note dated in this range is listed, journal notes in full. Read them all before answering."
    elif not found:
        found = vault_notes.search(in_folder, query) or vault_notes.search(every, query)
        note = ("Nothing matched with those filters, so they were loosened. Trackers such as slokas have no "
                "date: report what they list and say the dates are not recorded." if found else "No note matched.")
    return {"data": found, "chart": None, "note": note}


@tool("list_notes",
      "List the user's Obsidian notes (path, date, properties such as status) without their text. Use it to "
      "browse or count: how many slokas there are, which tasks exist, or what to open when search finds nothing.",
      {"folder": {"type": "string", "description": "Optional folder, e.g. '08 Trackers'"}})
def list_notes(ctx: ToolContext, folder: str | None = None, **_) -> dict:
    every = _vault_rows(ctx)
    rows = [r for r in every if not folder or r["folder"].lower() == folder.lower()]
    note = None
    if folder and not rows:
        note = "No such folder. Folders are: " + ", ".join(sorted({r["folder"] for r in every}))
    data = [{"path": r["path"], "date": r.get("local_date"), "properties": (r.get("properties") or "")[:500]}
            for r in sorted(rows, key=lambda r: r["path"])]
    return {"data": data, "chart": None, "note": note}


@tool("note_links",
      "Follow the Obsidian [[links]] of one note: what it links to and which notes link back to it. Use it to "
      "find connected notes, themes or people of an idea.",
      {"name": {"type": "string", "description": "Note title or path, e.g. 'Slokas Learned'"}}, ["name"])
def note_links(ctx: ToolContext, name: str, **_) -> dict:
    found = vault_notes.links(_vault_rows(ctx), name)
    note = None if found else "No note with that name. Use list_notes or search_notes to find it."
    return {"data": found, "chart": None, "note": note}


@tool("read_note", "Read one whole Obsidian note, using a path returned by search_notes.",
      {"path": {"type": "string"}}, ["path"])
def read_note(ctx: ToolContext, path: str, **_) -> dict:
    for r in _vault_rows(ctx):
        if r["path"] == path:
            return {"data": [{"path": path, "date": r.get("local_date"), "properties": r.get("properties"),
                              "content": (r.get("content") or "")[:12000]}], "chart": None}
    return {"data": [], "error": "No such note", "chart": None}


def _vault_rows(ctx: ToolContext) -> list[dict]:
    rows = ctx.sql.query(f"SELECT path, folder, title, local_date, properties, content "
                         f"FROM {ctx.cfg.table('vault_notes')}")
    allowed = set(ctx.cfg["vault"]["folders"])  # removing a folder from the config hides it at once
    return [r for r in rows if r["folder"] in allowed]


# ---------------------------------------------------------------- goals and memory
@tool("get_goals", "The user's goals and limits (steps, sleep, sitting, waking hours, placeholders).")
def get_goals(ctx: ToolContext, **_) -> dict:
    return {"data": [{"goal": k, "value": v} for k, v in ctx.cfg["goals"].items()], "chart": None}


@tool("remember", "Save something to long-term memory so you know it in future conversations. Use when the user "
      "states a preference, a goal, a fact about themselves (injury, schedule, diet), or confirms something you "
      "noticed. Don't save one-off questions or numbers that are already in the data.",
      {"kind": {"type": "string", "enum": list(KINDS)},
       "content": {"type": "string", "description": "One short sentence in third person, e.g. 'Prefers morning workouts.'"},
       "importance": {"type": "integer", "description": "1 low, 2 normal, 3 high"}},
      ["kind", "content"])
def remember(ctx: ToolContext, kind: str, content: str, importance: int = 2, **_) -> dict:
    kind = kind if kind in KINDS else "fact"
    dup = ctx.memory.find_duplicate(content)
    if dup:
        return {"data": [{"memory_id": dup.memory_id, "status": "already known", "content": dup.content}], "chart": None}
    mid = ctx.memory.remember(Memory(kind=kind, content=content.strip()[:500], source="agent",
                                     importance=max(1, min(int(importance or 2), 3))))
    return {"data": [{"memory_id": mid, "status": "saved", "kind": kind, "content": content}], "chart": None}


@tool("recall", "Search long-term memory for things the user told you before.",
      {"query": {"type": "string"}}, ["query"])
def recall(ctx: ToolContext, query: str, **_) -> dict:
    mems = ctx.memory.recall(query, limit=10)
    return {"data": [{"memory_id": m.memory_id, "kind": m.kind, "content": m.content,
                      "saved": m.created_at.date().isoformat()} for m in mems], "chart": None}


@tool("forget", "Delete a long-term memory when the user says it's wrong or asks you to forget it.",
      {"memory_id": {"type": "string"}}, ["memory_id"])
def forget(ctx: ToolContext, memory_id: str, **_) -> dict:
    ctx.memory.forget(memory_id)
    return {"data": [{"memory_id": memory_id, "status": "forgotten"}], "chart": None}


# ---------------------------------------------------------------- dispatch
def specs(names: list[str] | None = None) -> list[dict]:
    return [t.spec() for n, t in REGISTRY.items() if not names or n in names]


def call(ctx: ToolContext, name: str, arguments: str | dict) -> dict:
    if name not in REGISTRY:
        return {"data": [], "error": f"Unknown tool {name}", "chart": None}
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
    except json.JSONDecodeError:
        return {"data": [], "error": "Arguments were not valid JSON", "chart": None}
    try:
        return REGISTRY[name].fn(ctx, **args)
    except Exception as exc:  # report the error to the model so it can try again
        return {"data": [], "error": f"{type(exc).__name__}: {exc}", "chart": None}


def for_model(result: dict) -> str:
    """Compact JSON for the model: drop the chart hint and cap rows."""
    rows = result.get("data") or []
    out: dict[str, Any] = {"rows": rows[:MODEL_ROW_CAP], "row_count": len(rows)}
    if len(rows) > MODEL_ROW_CAP:
        out["note"] = f"Showing first {MODEL_ROW_CAP} of {len(rows)} rows; aggregate with run_sql if needed."
    for k in ("error", "note"):
        if result.get(k):
            out[k] = result[k]
    return json.dumps(out, default=str)
