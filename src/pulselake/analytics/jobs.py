"""Analytics job: health flags + pattern history. Runs after gold in the daily pipeline."""
from __future__ import annotations

from datetime import date

import pandas as pd

from pulselake.analytics import context_patterns
from pulselake.analytics import flags as flag_rules
from pulselake.analytics import nudges as nudge_rules
from pulselake.analytics import patterns as pattern_mining
from pulselake.config import Config
from pulselake.spark_utils import table_exists, write_table


def _coerce(pdf: pd.DataFrame, schema: str) -> pd.DataFrame:
    """Make every column match the Spark type in ``schema`` (Spark rejects an int in a double column)."""
    out = pd.DataFrame(index=pdf.index)
    for part in schema.split(","):
        name, typ = part.split()
        col = pdf[name] if name in pdf else pd.Series([None] * len(pdf), index=pdf.index)
        if typ == "double":
            col = pd.to_numeric(col, errors="coerce").astype(float)
        elif typ == "int":
            col = pd.to_numeric(col, errors="coerce").round().astype("Int64")
        elif typ == "boolean":
            col = col.map(lambda v: None if v is None or (isinstance(v, float) and pd.isna(v)) else bool(v))
        elif typ == "date":
            col = pd.to_datetime(col, errors="coerce").dt.date
        elif typ == "string":
            col = col.map(lambda v: None if v is None or (isinstance(v, float) and pd.isna(v)) else str(v))
        out[name] = col
    out = out.astype(object)
    return out.where(out.notna(), None)


def _to_spark(spark, pdf: pd.DataFrame, schema: str):
    if pdf.empty:
        return spark.createDataFrame([], schema)
    rows = [tuple(None if (isinstance(v, float) and v != v) else (int(v) if hasattr(v, "dtype") and "int" in str(v.dtype) else v)
                  for v in r) for r in _coerce(pdf, schema).itertuples(index=False, name=None)]
    return spark.createDataFrame(rows, schema)


FLAGS_SCHEMA = ("local_date date, flag string, category string, severity string, value double, "
                "threshold double, message string, suggestion string, is_synthetic boolean")
PATTERNS_SCHEMA = ("pattern_id string, category string, statement string, evidence string, effect_pct double, "
                   "confidence string, samples int, suggestion string, computed_on date, uses_synthetic boolean, "
                   "first_seen date, last_seen date, times_confirmed int, active boolean")
NUDGES_SCHEMA = ("nudge_id string, for_date date, time_hint string, category string, message string, "
                 "reason string, pattern_id string, priority int, is_synthetic boolean")
CORR_SCHEMA = "metric_a string, metric_b string, lag_days int, r double, n int, strength string, uses_synthetic boolean"


def _fix_decimals(pdf: pd.DataFrame) -> pd.DataFrame:
    """Spark decimals arrive as Python Decimal objects; turn those columns into floats."""
    from decimal import Decimal
    for c in pdf.columns:
        if pdf[c].dtype == object:
            sample = pdf[c].dropna().head(20)
            if len(sample) and all(isinstance(v, Decimal) for v in sample):
                pdf[c] = pdf[c].astype(float)
    return pdf


def _read(spark, cfg: Config, name: str) -> pd.DataFrame:
    return _fix_decimals(spark.table(cfg.table(name)).toPandas())


def _opt(spark, cfg: Config, name: str) -> pd.DataFrame | None:
    return _read(spark, cfg, name) if table_exists(spark, cfg.table(name)) else None


def run(spark, cfg: Config, today: date | None = None) -> dict:
    daily = _read(spark, cfg, "gold_daily_health")
    weekly = _read(spark, cfg, "gold_weekly_health")
    hourly_compat = _read(spark, cfg, "gold_hourly_activity")
    hourly = _opt(spark, cfg, "gold_hourly_summary")
    meals = _opt(spark, cfg, "gold_meal_walks")
    walks = _opt(spark, cfg, "gold_walks")
    workouts = _opt(spark, cfg, "gold_workout_summary")
    wellness = _opt(spark, cfg, "gold_wellness_daily")
    baseline = _opt(spark, cfg, "gold_metric_baseline")
    today = today or (pd.to_datetime(daily["local_date"]).max().date() if not daily.empty else date.today())

    parts = [flag_rules.daily_flags(daily, cfg), flag_rules.weekly_flags(weekly, cfg),
             flag_rules.class_goal_flags(workouts, cfg, today),
             flag_rules.alert_flags(daily, cfg), flag_rules.anomaly_flags(baseline),
             flag_rules.readiness_flags(wellness, cfg)]
    f = pd.concat([p for p in parts if not p.empty], ignore_index=True) if any(not p.empty for p in parts) \
        else parts[0]
    f = flag_rules.mark_synthetic(f, daily)
    write_table(_to_spark(spark, f, FLAGS_SCHEMA), cfg, "gold_health_flags")
    print(f"[analytics] gold_health_flags      {len(f):>6} rows")

    found = pattern_mining.mine(daily, hourly_compat, cfg, today=today)
    found += context_patterns.mine_context(daily, hourly, meals, workouts, cfg, today=today, walks=walks)
    name = cfg.table("gold_patterns")
    existing = spark.table(name).toPandas() if table_exists(spark, name) else None
    merged = pattern_mining.merge_history(existing, found, today)
    merged["uses_synthetic"] = merged["uses_synthetic"].fillna(False).astype(bool)
    # ``existing`` is already collected into pandas, so overwriting the table we read from is safe
    write_table(_to_spark(spark, merged, PATTERNS_SCHEMA), cfg, "gold_patterns")
    print(f"[analytics] gold_patterns          {len(merged):>6} rows ({len(found)} active)")

    nud = nudge_rules.build(merged, daily, wellness, hourly, cfg)
    write_table(_to_spark(spark, nud, NUDGES_SCHEMA), cfg, "gold_nudges")
    print(f"[analytics] gold_nudges            {len(nud):>6} rows")

    corr = context_patterns.correlations(daily)
    write_table(_to_spark(spark, corr, CORR_SCHEMA), cfg, "gold_correlations")
    print(f"[analytics] gold_correlations      {len(corr):>6} rows")
    return {"flags": len(f), "patterns": len(found), "nudges": len(nud), "correlations": len(corr)}
