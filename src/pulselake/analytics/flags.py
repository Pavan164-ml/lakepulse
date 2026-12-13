"""Rule-based health flags: gentle nudges against your own goals and general wellness ranges.

These are not medical findings. Every threshold lives in ``conf/config.yml`` so you can tune them,
and rules that need a placeholder goal (bedtime, workouts per week, resting heart rate) stay off
until you fill it in.

Input: the gold daily table as a pandas DataFrame. Output: one row per (day, flag).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

FLAG_COLUMNS = ["local_date", "flag", "category", "severity", "value", "threshold", "message", "suggestion"]


@dataclass
class Flag:
    local_date: object
    flag: str
    category: str
    severity: str  # info | low | medium
    value: float | None
    threshold: float | None
    message: str
    suggestion: str


def _hhmm(minutes_after_midnight: float) -> str:
    m = int(round(minutes_after_midnight)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _hm(hours: float) -> str:
    total = int(round(hours * 60))
    return f"{total // 60} h {total % 60:02d} min"


def _bedtime_target_min(target: str | None) -> float | None:
    """'23:30' -> 1410, '00:30' -> 1470 (same scale as bedtime_min)."""
    if not target:
        return None
    h, m = (int(x) for x in str(target).split(":"))
    value = h * 60 + m
    return value + 1440 if h < 12 else value


def daily_flags(daily: pd.DataFrame, cfg) -> pd.DataFrame:
    g, th = cfg["goals"], cfg["thresholds"]
    df = daily.sort_values("local_date").reset_index(drop=True).copy()
    out: list[Flag] = []

    # personal resting-heart-rate baseline: median of the previous 30 days with data
    if "resting_hr" in df:
        df["rhr_baseline"] = df["resting_hr"].shift(1).rolling(30, min_periods=10).median()
    # days since the last workout
    last = None
    since = []
    for d, w in zip(df["local_date"], df.get("workouts", pd.Series([0] * len(df)))):
        if w and w > 0:
            last = d
        since.append((pd.Timestamp(d) - pd.Timestamp(last)).days if last is not None else np.nan)
    df["days_since_workout"] = since
    bed_target = _bedtime_target_min(g.get("target_bedtime"))

    for r in df.itertuples(index=False):
        d = r.local_date
        steps = getattr(r, "steps", None)
        if steps is not None and not pd.isna(steps) and steps < g["daily_steps"]:
            gap = g["daily_steps"] - steps
            out.append(Flag(d, "steps_below_goal", "activity", "low", float(steps), g["daily_steps"],
                            f"{int(steps):,} steps, {int(gap):,} short of your {g['daily_steps']:,} goal.",
                            "A 15-minute walk after lunch or dinner adds roughly 1,500 to 2,000 steps."))
        sleep_h = getattr(r, "sleep_hours", None)
        if sleep_h is not None and not pd.isna(sleep_h) and sleep_h < g["sleep_hours"]:
            out.append(Flag(d, "sleep_below_goal", "sleep", "low" if sleep_h >= g["sleep_hours"] - 1 else "medium",
                            float(sleep_h), g["sleep_hours"],
                            f"Slept {_hm(sleep_h)}, under your {g['sleep_hours']} h goal.",
                            "Aim to be in bed 30 minutes earlier tonight."))
        water, water_goal = getattr(r, "water_ml", None), g.get("daily_water_ml")
        # unlogged days (0 or null) are skipped: no log is not the same as no water
        if water_goal and water is not None and not pd.isna(water) and 0 < water < water_goal:
            out.append(Flag(d, "water_below_goal", "hydration", "low", float(water), float(water_goal),
                            f"Logged {water / 1000:.1f} L of water, under your {water_goal / 1000:.1f} L goal.",
                            "Keep a bottle on your desk and finish one before lunch."))
        sit = getattr(r, "longest_sitting_min", None)
        if sit is not None and not pd.isna(sit) and sit > g["max_sitting_minutes"]:
            spells = int(getattr(r, "long_sitting_spells", 0) or 0)
            out.append(Flag(d, "long_sitting", "activity", "medium" if sit >= 2 * g["max_sitting_minutes"] else "low",
                            float(sit), g["max_sitting_minutes"],
                            f"Longest sitting stretch was {int(sit)} min ({spells} stretch(es) over "
                            f"{g['max_sitting_minutes']} min).",
                            "Stand up and walk for 2 to 3 minutes every hour; a watch reminder helps."))
        min_spo2 = getattr(r, "min_spo2", None)
        avg_spo2 = getattr(r, "avg_spo2", None)
        if (min_spo2 is not None and not pd.isna(min_spo2) and min_spo2 < th["low_spo2_min"]) or \
                (avg_spo2 is not None and not pd.isna(avg_spo2) and avg_spo2 < th["low_spo2_avg"]):
            out.append(Flag(d, "low_spo2", "oxygen", "medium", float(min_spo2 if not pd.isna(min_spo2) else avg_spo2),
                            th["low_spo2_min"],
                            f"Blood oxygen dipped to {min_spo2:.0f}% overnight (average {avg_spo2:.0f}%)."
                            if not pd.isna(min_spo2) else f"Average blood oxygen was {avg_spo2:.0f}%.",
                            "Wrist SpO2 readings are noisy. If dips keep showing up with snoring or daytime "
                            "tiredness, it's worth mentioning to a doctor."))
        rhr = getattr(r, "resting_hr", None)
        base = getattr(r, "rhr_baseline", None)
        if rhr is not None and base is not None and not pd.isna(rhr) and not pd.isna(base) \
                and rhr - base >= th["resting_hr_rise_bpm"]:
            out.append(Flag(d, "resting_hr_up", "heart", "medium", float(rhr), float(base),
                            f"Resting heart rate {rhr:.0f} bpm, {rhr - base:.0f} above your 30-day usual of {base:.0f}.",
                            "Often a sign of short sleep, stress, alcohol or getting sick. Take it easy today."))
        if g.get("max_resting_hr") and rhr is not None and not pd.isna(rhr) and rhr > g["max_resting_hr"]:
            out.append(Flag(d, "resting_hr_over_target", "heart", "low", float(rhr), g["max_resting_hr"],
                            f"Resting heart rate {rhr:.0f} bpm is above your {g['max_resting_hr']} target.",
                            "Regular cardio and steady sleep bring resting heart rate down over weeks."))
        stress = getattr(r, "avg_stress", None)
        if stress is not None and not pd.isna(stress) and stress >= th["high_stress_avg"]:
            out.append(Flag(d, "high_stress", "stress", "low", float(stress), th["high_stress_avg"],
                            f"Average stress score {stress:.0f} (watch scale 0 to 100).",
                            "Try 5 minutes of slow breathing, or a short walk outside."))
        bed = getattr(r, "bedtime_min", None)
        if bed_target and bed is not None and not pd.isna(bed) and bed > bed_target + 60:
            out.append(Flag(d, "late_bedtime", "sleep", "low", float(bed), bed_target,
                            f"Went to bed at {_hhmm(bed)}, more than an hour after your {g['target_bedtime']} target.",
                            "Put the phone away 30 minutes before your target bedtime."))
        dsw = getattr(r, "days_since_workout", None)
        if dsw is not None and not pd.isna(dsw) and dsw == th["days_without_workout"]:
            out.append(Flag(d, "no_recent_workout", "activity", "low", float(dsw), th["days_without_workout"],
                            f"No workout logged in {int(dsw)} days.",
                            "Even a 20-minute brisk walk counts as a workout."))
        bmi = getattr(r, "bmi", None)
        if bmi is not None and not pd.isna(bmi) and not (18.5 <= bmi < 25):
            out.append(Flag(d, "bmi_outside_range", "body", "info", float(bmi), 25.0,
                            f"BMI {bmi:.1f} is outside the general 18.5 to 25 range.",
                            "BMI ignores muscle, so treat it as a rough guide alongside waist size and strength."))

    frame = pd.DataFrame([asdict(f) for f in out], columns=FLAG_COLUMNS)
    if not frame.empty:
        frame["local_date"] = pd.to_datetime(frame["local_date"]).dt.date
    return frame


def weekly_flags(weekly: pd.DataFrame, cfg) -> pd.DataFrame:
    g, th = cfg["goals"], cfg["thresholds"]
    out: list[Flag] = []
    for r in weekly.itertuples(index=False):
        std = getattr(r, "bedtime_std_min", None)
        if std is not None and not pd.isna(std) and std > th["bedtime_std_minutes"]:
            out.append(Flag(r.week_start, "irregular_bedtime", "sleep", "low", float(std), th["bedtime_std_minutes"],
                            f"Bedtime varied by about {int(std)} minutes this week.",
                            "A steady bedtime, even on weekends, usually improves deep sleep."))
        target = g.get("workouts_per_week")
        if target and getattr(r, "workouts", None) is not None and r.workouts < target:
            out.append(Flag(r.week_start, "workouts_below_target", "activity", "low", float(r.workouts), target,
                            f"{int(r.workouts)} workouts this week against your target of {target}.",
                            "Book your next workout in the calendar like a meeting."))
    frame = pd.DataFrame([asdict(f) for f in out], columns=FLAG_COLUMNS)
    if not frame.empty:
        frame["local_date"] = pd.to_datetime(frame["local_date"]).dt.date
    return frame


def class_goal_progress(workouts: pd.DataFrame | None, cfg, week_start) -> list[dict]:
    """Classes done in the week starting ``week_start`` for each class goal that has workout codes set."""
    out = []
    w = workouts if workouts is not None else pd.DataFrame(columns=["local_date", "exercise_code", "code_source"])
    dates = pd.to_datetime(w["local_date"])
    in_week = ((dates >= pd.Timestamp(week_start)) & (dates < pd.Timestamp(week_start) + pd.Timedelta(days=7))).tolist()
    key = list(zip(w["code_source"].astype(str), w["exercise_code"].astype(str)))
    for c in cfg["goals"].get("class_goals") or []:
        if not (c.get("samsung") or c.get("health_connect")):
            continue  # no codes yet: the goal stays off
        codes = {("samsung", str(x)) for x in c.get("samsung") or []} |                 {("health_connect", str(x)) for x in c.get("health_connect") or []}
        out.append({"name": c["name"], "per_week": c["per_week"],
                    "done": sum(k in codes for k, hit in zip(key, in_week) if hit)})
    return out


def class_goal_flags(workouts: pd.DataFrame | None, cfg, today) -> pd.DataFrame:
    """One flag per complete week (Mon-Sun) where a class goal in ``goals.class_goals`` was missed."""
    since = cfg["goals"].get("class_goals_since")
    out: list[Flag] = []
    if since:
        start = pd.Timestamp(since).date()
        start -= pd.Timedelta(days=start.weekday())
        for ws in pd.date_range(start, pd.Timestamp(today) - pd.Timedelta(days=7), freq="7D").date:
            for c in class_goal_progress(workouts, cfg, ws):
                if c["done"] < c["per_week"]:
                    out.append(Flag(ws, "class_goal_missed", "activity", "low", float(c["done"]), float(c["per_week"]),
                                    f"{c['done']} {c['name']} classes this week against your goal of {c['per_week']}.",
                                    f"Book next week's {c['name']} classes now so they're in the calendar."))
    frame = pd.DataFrame([asdict(f) for f in out], columns=FLAG_COLUMNS)
    if not frame.empty:
        frame["local_date"] = pd.to_datetime(frame["local_date"]).dt.date
    return frame


# ---------------------------------------------------------------------------
# Flags from the newer gold tables: heart-rate alerts, unusual days, readiness.
# ---------------------------------------------------------------------------
_ANOMALY_TEXT = {
    "steps": ("steps", "much lower than usual", "A short walk today helps get back to your normal."),
    "sleep_hours": ("sleep", "much shorter than usual", "An earlier night tonight helps you recover."),
    "resting_hr": ("resting heart rate", "higher than your usual range",
                   "This often follows short sleep, alcohol, a hard workout or a cold. Take it easy today."),
    "overnight_low_hr": ("overnight low heart rate", "higher than usual", "Your body may be under strain; keep today light."),
    "avg_stress": ("stress", "higher than usual", "Plan a few short breathing or walking breaks."),
    "avg_spo2": ("blood oxygen", "lower than usual",
                 "If it stays low or you feel short of breath, talk to a doctor."),
    "active_hours": ("active hours", "fewer than usual", "Try to move a little every hour today."),
    "longest_sitting_min": ("longest sitting stretch", "longer than usual", "Set a gentle reminder to stand each hour."),
    "deep_min": ("deep sleep", "lower than usual", "Keep a steady bedtime and a cool, dark room."),
    "readiness_score": ("readiness", "lower than usual", "Go easy today: a walk instead of a hard session."),
    "wellness_score": ("wellness score", "lower than usual", "Pick one goal to hit today, steps or sleep."),
    "overnight_dip_pct": ("overnight heart-rate dip", "smaller than usual", "Late meals or screens can blunt it."),
    "avg_hr": ("average heart rate", "unusual for you", "Notice how you feel; rest if you feel off."),
}


def alert_flags(daily: pd.DataFrame, cfg) -> pd.DataFrame:
    """Watch heart-rate alerts: several in a week means suggesting a doctor (spec guardrail)."""
    out: list[Flag] = []
    if "hr_alerts" not in daily:
        return pd.DataFrame(out, columns=FLAG_COLUMNS)
    df = daily.sort_values("local_date").copy()
    df["local_date"] = pd.to_datetime(df["local_date"])
    s = df.set_index("local_date")["hr_alerts"].fillna(0).asfreq("D", fill_value=0)
    week = s.rolling(7, min_periods=1).sum()
    limit = cfg["thresholds"].get("hr_alerts_per_week", 3)
    for d, n in s[s > 0].items():
        w = int(week.loc[d])
        if w >= limit:
            out.append(Flag(d.date(), "hr_alerts_repeated", "heart", "medium", float(w), float(limit),
                            f"Your watch raised {w} heart-rate alerts in the last 7 days.",
                            "Several alerts in a week is worth showing a doctor. This is not a diagnosis."))
        else:
            out.append(Flag(d.date(), "hr_alert", "heart", "low", float(n), None,
                            f"Your watch raised {int(n)} heart-rate alert{'s' if n > 1 else ''} today.",
                            "Note what you were doing. If alerts repeat or you feel unwell, see a doctor."))
    return pd.DataFrame([asdict(f) for f in out], columns=FLAG_COLUMNS)


def anomaly_flags(baseline: pd.DataFrame, recent_days: int = 60) -> pd.DataFrame:
    """Days where a metric sat well outside your own 4-week range, on its unusual side."""
    out: list[Flag] = []
    if baseline is None or baseline.empty:
        return pd.DataFrame(out, columns=FLAG_COLUMNS)
    b = baseline[baseline["is_anomaly"].fillna(False).astype(bool)].copy()
    b["local_date"] = pd.to_datetime(b["local_date"])
    b = b[b["local_date"] > b["local_date"].max() - pd.Timedelta(days=recent_days)] if not b.empty else b
    for r in b.itertuples(index=False):
        name, how, tip = _ANOMALY_TEXT.get(r.metric, (r.metric.replace("_", " "), "unusual for you", ""))
        out.append(Flag(r.local_date.date(), f"unusual_{r.metric}", "unusual", "low", float(r.value),
                        float(r.baseline_median), f"Your {name} was {how}: {r.value:.0f} vs a usual {r.baseline_median:.0f}.", tip))
    return pd.DataFrame([asdict(f) for f in out], columns=FLAG_COLUMNS)


def readiness_flags(wellness: pd.DataFrame, cfg) -> pd.DataFrame:
    out: list[Flag] = []
    if wellness is None or wellness.empty or "readiness_score" not in wellness:
        return pd.DataFrame(out, columns=FLAG_COLUMNS)
    low = cfg["thresholds"].get("low_readiness", 50)
    for r in wellness.itertuples(index=False):
        score = getattr(r, "readiness_score", None)
        if score is not None and not pd.isna(score) and score < low:
            out.append(Flag(r.local_date, "low_readiness", "recovery", "low", float(score), float(low),
                            f"Your readiness was {score:.0f} of 100 that morning.",
                            "A lighter day helps: an easy walk, water, and an earlier night."))
    return pd.DataFrame([asdict(f) for f in out], columns=FLAG_COLUMNS)


# Which synthetic part of a day each flag depends on. Flags whose input was generated test data are
# marked ``is_synthetic`` and never shown as real insights.
_FLAG_PARTS = {"long_sitting": "sitting", "resting_hr_up": "minute heart rate",
               "resting_hr_over_target": "minute heart rate", "high_stress": "minute stress",
               "low_readiness": "minute heart rate", "unusual_resting_hr": "minute heart rate",
               "unusual_overnight_low_hr": "minute heart rate", "unusual_overnight_dip_pct": "minute heart rate",
               "unusual_readiness_score": "minute heart rate", "unusual_avg_stress": "minute stress",
               "unusual_active_hours": "active hours", "unusual_longest_sitting_min": "sitting",
               "unusual_wellness_score": "sitting"}


def mark_synthetic(flags: pd.DataFrame, daily: pd.DataFrame) -> pd.DataFrame:
    f = flags.copy()
    if f.empty:
        f["is_synthetic"] = pd.Series(dtype=bool)
        return f
    parts = {}
    if "synthetic_parts" in daily:
        parts = dict(zip(pd.to_datetime(daily["local_date"]).dt.date, daily["synthetic_parts"].fillna("")))
    def one(r):
        part = _FLAG_PARTS.get(r["flag"])
        d = pd.to_datetime(r["local_date"]).date()
        return bool(part and part in parts.get(d, ""))
    f["is_synthetic"] = f.apply(one, axis=1)
    return f
