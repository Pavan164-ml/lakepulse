"""Patterns that need the hour-by-hour context: stress triggers and what lowers stress, sitting by
workday hour, after-meal walks, workout recovery and fitness trends, sleep debt and social jet lag.

Inputs are the gold tables as pandas DataFrames. Every pattern says how many hours or days it rests
on and carries ``uses_synthetic`` so generated test data never reads as a real insight.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from pulselake.analytics.patterns import Pattern, _confidence, _pct


def _recent(df: pd.DataFrame, col: str, end: pd.Timestamp, days: int) -> pd.DataFrame:
    d = df.copy()
    d[col] = pd.to_datetime(d[col])
    return d[d[col] > end - pd.Timedelta(days=days)]


def _syn(df: pd.DataFrame) -> bool:
    return bool("is_synthetic" in df and len(df) and df["is_synthetic"].fillna(False).astype(bool).mean() > 0.5)


def _h(hour: int) -> str:
    return f"{int(hour):02d}:00"


def stress_triggers(hourly: pd.DataFrame, cfg, end, days) -> list[Pattern]:
    """When stress peaks (hour of day on workdays) and which situations come with higher stress."""
    p, g = cfg["patterns"], cfg["goals"]
    min_n, min_eff = p["min_samples"], p["min_effect_pct"]
    h = _recent(hourly, "local_date", end, days)
    h = h[(~h["asleep"].fillna(False).astype(bool)) & h["avg_stress"].notna()
          & h["hour"].between(g["waking_start_hour"], g["waking_end_hour"] - 1)]
    out: list[Pattern] = []
    if h["local_date"].nunique() < min_n:
        return out
    overall = h["avg_stress"].mean()
    work = h[~h["is_weekend"].fillna(False).astype(bool)]
    by_hour = work.groupby("hour")["avg_stress"].agg(["mean", "count"])
    by_hour = by_hour[by_hour["count"] >= min_n]
    peaks = by_hour[by_hour["mean"] >= overall * (1 + min_eff / 100)].sort_values("mean", ascending=False).head(3)
    if not peaks.empty:
        hours = ", ".join(_h(x) for x in sorted(peaks.index))
        eff = _pct(peaks["mean"].mean(), overall)
        n = int(peaks["count"].sum())
        out.append(Pattern(
            "stress_peak_hours", "stress",
            f"On workdays your stress peaks around {hours}: about {peaks['mean'].mean():.0f} vs {overall:.0f} on average.",
            f"Average stress by hour on weekdays, waking hours, last {days} days.",
            round(eff, 1), _confidence(n, eff, min_n), n,
            "Put a 3-minute breathing break or a short walk just before those hours.", uses_synthetic=_syn(work)))
    # situations: compare stress in hours with and without each context
    contexts = [("short_sleep_last_night", "after a short night", "higher", "Protect sleep before demanding days."),
                ("meal_prev_2h", "in the two hours after a meal", None, ""),
                ("in_workout", "during workouts", None, "")]
    for col, label, _want, tip in contexts[:1]:
        if col not in h:
            continue
        yes, no = h[h[col].fillna(False).astype(bool)], h[~h[col].fillna(False).astype(bool)]
        if yes["local_date"].nunique() >= min_n and no["local_date"].nunique() >= min_n:
            eff = _pct(yes["avg_stress"].mean(), no["avg_stress"].mean())
            if eff >= min_eff:
                n = int(yes["local_date"].nunique() + no["local_date"].nunique())
                out.append(Pattern(
                    f"stress_{col}", "stress",
                    f"Your stress runs higher {label}: {yes['avg_stress'].mean():.0f} vs {no['avg_stress'].mean():.0f}.",
                    "Average waking-hour stress, days after less than your sleep goal vs other days.",
                    round(eff, 1), _confidence(n, eff, min_n), n, tip, uses_synthetic=_syn(h)))
    return out


def stress_relief(hourly: pd.DataFrame, cfg, end, days) -> list[Pattern]:
    """Does stress drop in the hour after a breathing session or after an active hour?"""
    p = cfg["patterns"]
    min_n, min_eff = p["min_samples"], p["min_effect_pct"]
    h = _recent(hourly, "local_date", end, days).sort_values("hour_start")
    h = h[~h["asleep"].fillna(False).astype(bool)]
    out: list[Pattern] = []
    h["prev_active"] = h.groupby("local_date")["active_hour"].shift(1).fillna(False).astype(bool)
    for col, pid, label, tip in (
            ("breathing_prev_hour", "relief_breathing", "a breathing session",
             "When stress builds, a few minutes of guided breathing is your quickest reset."),
            ("prev_active", "relief_walk", "an active hour (250+ steps)",
             "A short walk works as a stress break for you, not just for steps.")):
        yes = h[h[col].fillna(False).astype(bool) & ~h["in_workout"].fillna(False).astype(bool)]["avg_stress"].dropna()
        no = h[~h[col].fillna(False).astype(bool)]["avg_stress"].dropna()
        if len(yes) >= min_n and len(no) >= min_n:
            eff = _pct(yes.mean(), no.mean())
            if eff <= -min_eff:
                n = int(len(yes) + len(no))
                out.append(Pattern(
                    pid, "stress",
                    f"Your stress is lower in the hour after {label}: {yes.mean():.0f} vs {no.mean():.0f}.",
                    f"Average stress in the following hour, {len(yes)} hours after vs {len(no)} other waking hours.",
                    round(eff, 1), _confidence(len(yes) * 4, eff, min_n), n, tip, uses_synthetic=_syn(h)))
    return out


def sitting_workday(hourly: pd.DataFrame, cfg, end, days) -> list[Pattern]:
    """The workday hours where you sit the longest, so nudges can land just before them."""
    p, g = cfg["patterns"], cfg["goals"]
    h = _recent(hourly, "local_date", end, days)
    h = h[(~h["is_weekend"].fillna(False).astype(bool))
          & h["hour"].between(g["waking_start_hour"], g["waking_end_hour"] - 1)]
    if h["local_date"].nunique() < p["min_samples"]:
        return []
    by_hour = h.groupby("hour")["sedentary_min"].mean()
    top = by_hour.nlargest(2).sort_index()
    if top.empty or top.mean() < 30:
        return []
    eff = _pct(top.mean(), by_hour.mean())
    n = int(h["local_date"].nunique())
    hours = " and ".join(_h(x) for x in top.index)
    return [Pattern(
        "sitting_workday_hours", "activity",
        f"On workdays you sit the most around {hours}: about {top.mean():.0f} of 60 minutes still.",
        f"Average sitting minutes per hour on weekdays, last {days} days.",
        round(eff, 1), _confidence(n, eff, p["min_samples"]), n,
        f"A 3-minute walk at {_h(top.index[0])} breaks your longest sitting stretch.", uses_synthetic=_syn(h))]


def meal_walks(meals: pd.DataFrame, cfg, end, days) -> list[Pattern]:
    p = cfg["patterns"]
    if meals is None or meals.empty:
        return []
    m = _recent(meals, "local_date", end, days)
    yes, no = m[m["walked"].fillna(False).astype(bool)], m[~m["walked"].fillna(False).astype(bool)]
    out: list[Pattern] = []
    for metric, label in (("avg_stress_1_3h", "stress"),):
        a, b = yes[metric].dropna(), no[metric].dropna()
        if len(a) >= p["min_samples"] // 2 and len(b) >= p["min_samples"] // 2:
            eff = _pct(a.mean(), b.mean())
            if abs(eff) >= p["min_effect_pct"] / 2:
                n = int(len(a) + len(b))
                out.append(Pattern(
                    "meal_walk_stress", "nutrition",
                    f"After meals you walked off, your {label} 1-3 hours later is {'lower' if eff < 0 else 'higher'}: "
                    f"{a.mean():.0f} vs {b.mean():.0f}.",
                    f"{len(a)} meals with a walk 15-60 minutes after vs {len(b)} without.",
                    round(eff, 1), _confidence(n, eff, p["min_samples"]), n,
                    "A 10-minute walk after lunch suits you." if eff < 0 else "No clear benefit yet; keep logging meals.",
                    uses_synthetic=_syn(m)))
    share = len(yes) / len(m) * 100 if len(m) else 0
    if len(m) >= p["min_samples"]:
        out.append(Pattern(
            "meal_walk_habit", "nutrition",
            f"You walked after {share:.0f}% of logged lunches and dinners ({len(yes)} of {len(m)}).",
            "Meals with 500+ steps 15-60 minutes after.", round(share, 1),
            _confidence(len(m), 20, p["min_samples"]), len(m),
            "Pair the walk with something you already do after lunch, like a call.", uses_synthetic=_syn(m)))
    return out


def workout_fitness(workouts: pd.DataFrame, cfg, end, days) -> list[Pattern]:
    """Heart-rate recovery and VO2 max trends: are workouts getting easier for your heart?"""
    p = cfg["patterns"]
    if workouts is None or workouts.empty:
        return []
    w = workouts.copy()
    w["local_date"] = pd.to_datetime(w["local_date"])
    w = w.sort_values("start_local")
    out: list[Pattern] = []
    for col, pid, label, unit, better in (("hr_drop_1min", "recovery_trend", "heart-rate drop 1 minute after workouts",
                                           " bpm", "up"),
                                          ("vo2_max", "vo2_trend", "VO2 max estimate", "", "up")):
        s = w[["local_date", col, "is_synthetic"]].dropna(subset=[col])
        if len(s) < 2 * max(4, p["min_samples"] // 2):
            continue
        half = min(8, len(s) // 2)
        last, prev = s.tail(half), s.iloc[-2 * half:-half]
        eff = _pct(last[col].mean(), prev[col].mean())
        if abs(eff) >= p["min_effect_pct"] / 2:
            up = eff > 0
            good = up == (better == "up")
            out.append(Pattern(
                pid, "fitness",
                f"Your {label} is {'up' if up else 'down'}: {last[col].mean():.1f}{unit} over the last {half} workouts "
                f"vs {prev[col].mean():.1f}{unit} before.",
                f"Last {half} workouts with this measure vs the {half} before.",
                round(eff, 1), _confidence(2 * half, eff, p["min_samples"]), 2 * half,
                "Your heart is adapting. Keep most sessions easy and one a week harder." if good
                else "Recovery looks slower lately; check sleep and keep a few easy days.",
                uses_synthetic=_syn(s)))
    return out


def sleep_rhythm(daily: pd.DataFrame, cfg, end, days) -> list[Pattern]:
    """Sleep debt and social jet lag (weekend bedtime drift)."""
    p, g = cfg["patterns"], cfg["goals"]
    d = _recent(daily, "local_date", end, days).sort_values("local_date")
    out: list[Pattern] = []
    if "sleep_debt_7d_hours" in d and d["sleep_debt_7d_hours"].notna().any():
        debt = float(d["sleep_debt_7d_hours"].dropna().iloc[-1])
        if debt >= 3:
            out.append(Pattern(
                "sleep_debt", "sleep",
                f"You're about {debt:.1f} h short of your {g['sleep_hours']} h goal over the last 7 nights.",
                "Hours under the sleep goal, summed over the last week.", round(debt, 1), "high", 7,
                "Two earlier nights in a row pay back most of it; catch-up lie-ins shift your body clock."))
    if "bedtime_min" in d:
        b = d.dropna(subset=["bedtime_min"]).copy()
        b["weekend_night"] = pd.to_datetime(b["local_date"]).dt.day_of_week.isin([5, 6])  # Sat/Sun mornings
        wk, wd = b[b["weekend_night"]]["bedtime_min"], b[~b["weekend_night"]]["bedtime_min"]
        if len(wk) >= 3 and len(wd) >= p["min_samples"]:
            diff = wk.mean() - wd.mean()
            if abs(diff) >= 60:
                out.append(Pattern(
                    "social_jet_lag", "sleep",
                    f"Your weekend bedtime is about {abs(diff) / 60:.1f} h {'later' if diff > 0 else 'earlier'} than on weekdays.",
                    "Average bedtime before Saturday and Sunday mornings vs other nights.",
                    round(diff, 0), _confidence(len(wk) + len(wd), 20, p["min_samples"]), int(len(wk) + len(wd)),
                    "Keeping weekend bedtimes within an hour of weekdays makes Mondays easier."))
    return out


def walk_timing(walks: pd.DataFrame, daily: pd.DataFrame, cfg, end, days) -> list[Pattern]:
    """When you usually walk, and how the night after an evening walk compares with one without."""
    p = cfg["patterns"]
    if walks is None or walks.empty:
        return []
    w = _recent(walks, "local_date", end, days)
    w = w[w["minutes"] >= 10]
    out: list[Pattern] = []
    for is_weekend, label in ((False, "weekdays"), (True, "weekends")):
        part = w[w["is_weekend"].fillna(False).astype(bool) == is_weekend]
        n_days = part["local_date"].nunique()
        if n_days < p["min_samples"]:
            continue
        by_hour = part.groupby("start_hour")["local_date"].nunique().sort_values(ascending=False)
        peak = int(by_hour.index[0])
        # the busiest hour plus the next one counts as the usual window
        window = part[part["start_hour"].isin([peak, peak + 1])]["local_date"].nunique()
        all_days = pd.to_datetime(daily["local_date"])
        all_days = all_days[all_days > end - pd.Timedelta(days=days)]
        total = int(((all_days.dt.day_of_week >= 5) == is_weekend).sum())
        share = window / total * 100 if total else 0
        if share >= 25:
            out.append(Pattern(
                f"walk_window_{label}", "walk_timing",
                f"On {label} you usually walk around {_h(peak)}-{_h(peak + 2)}: on {window} of {total} days "
                f"({share:.0f}%).",
                f"Walks of 10+ minutes (recorded or found in your step counts), last {days} days.",
                round(share, 1), _confidence(total, share, p["min_samples"]), int(total),
                f"If it gets to {_h(peak + 1)} and you haven't walked, that's your cue.", uses_synthetic=_syn(part)))
    # night after an evening walk (sleep belongs to the day you wake up, so the next day's row)
    d = _recent(daily, "local_date", end, days)
    d["local_date"] = pd.to_datetime(d["local_date"]).dt.date
    evening = set(pd.to_datetime(w[w["start_hour"].between(16, 21)]["local_date"]).dt.date)
    sleep = d.set_index("local_date")["sleep_hours"].dropna()
    yes = [sleep[x + pd.Timedelta(days=1)] for x in evening if x + pd.Timedelta(days=1) in sleep.index]
    no = [v for day, v in sleep.items() if day - pd.Timedelta(days=1) not in evening]
    if len(yes) >= p["min_samples"] and len(no) >= p["min_samples"]:
        eff = _pct(float(np.mean(yes)), float(np.mean(no)))
        if abs(eff) >= p["min_effect_pct"] / 2:
            n = len(yes) + len(no)
            out.append(Pattern(
                "walk_evening_sleep", "walk_timing",
                f"The night after an evening walk (16:00-22:00) you sleep {np.mean(yes):.1f} h vs {np.mean(no):.1f} h "
                f"without one.", f"{len(yes)} nights after an evening walk vs {len(no)} without.",
                round(eff, 1), _confidence(n, eff, p["min_samples"]), n,
                "An evening walk tends to go with longer sleep for you; it may be worth protecting."
                if eff > 0 else "No sleep benefit from evening walks in your data so far.",
                uses_synthetic=_syn(w)))
    return out


def mine_context(daily, hourly, meals, workouts, cfg, today: date | None = None, walks=None) -> list[Pattern]:
    days = cfg["patterns"]["lookback_days"]
    end = pd.to_datetime(daily["local_date"]).max() if daily is not None and not daily.empty else None
    if end is None or pd.isna(end):
        return []
    found: list[Pattern] = []
    if hourly is not None and not hourly.empty:
        found += stress_triggers(hourly, cfg, end, days)
        found += stress_relief(hourly, cfg, end, days)
        found += sitting_workday(hourly, cfg, end, days)
    found += meal_walks(meals, cfg, end, days)
    found += workout_fitness(workouts, cfg, end, max(days, 180))
    found += sleep_rhythm(daily, cfg, end, days)
    found += walk_timing(walks, daily, cfg, end, days)
    for pat in found:
        pat.computed_on = today or date.today()
    return found


def correlations(daily: pd.DataFrame, end_days: int = 180, min_n: int = 20) -> pd.DataFrame:
    """Same-day and next-day correlations between daily metrics, for the correlation explorer.

    Correlation is not cause: the app shows n and the caveat next to every number.
    """
    cols = ["steps", "sleep_hours", "resting_hr", "avg_stress", "active_hours", "longest_sitting_min",
            "workout_min", "deep_min", "overnight_dip_pct", "mood", "calories_in", "water_ml"]
    d = daily.copy()
    d["local_date"] = pd.to_datetime(d["local_date"])
    d = d[d["local_date"] > d["local_date"].max() - pd.Timedelta(days=end_days)].set_index("local_date").asfreq("D")
    cols = [c for c in cols if c in d and d[c].notna().sum() >= min_n]
    rows = []
    for a in cols:
        for b in cols:
            if a == b:
                continue
            for lag in (0, 1):
                x, y = d[a], d[b].shift(-lag)
                ok = x.notna() & y.notna()
                n = int(ok.sum())
                if n < min_n or x[ok].std() == 0 or y[ok].std() == 0:
                    continue
                r = float(np.corrcoef(x[ok], y[ok])[0, 1])
                rows.append({"metric_a": a, "metric_b": b, "lag_days": lag, "r": round(r, 3), "n": n,
                             "strength": "strong" if abs(r) >= 0.5 else "moderate" if abs(r) >= 0.3 else "weak"})
    out = pd.DataFrame(rows, columns=["metric_a", "metric_b", "lag_days", "r", "n", "strength"])
    syn = bool("is_synthetic" in d and d["is_synthetic"].fillna(False).astype(bool).mean() > 0.5)
    out["uses_synthetic"] = syn
    return out
