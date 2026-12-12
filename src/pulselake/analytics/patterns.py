"""Pattern mining: small, explainable statistics about *your* behaviour.

Each detector looks at the last ``patterns.lookback_days`` of daily data and, when it has enough
samples and the effect is big enough, returns a Pattern with a plain-English statement and the
numbers behind it. The patterns job merges today's findings into ``gold_patterns`` so each pattern
keeps ``first_seen``, ``last_seen`` and ``times_confirmed``: a pattern that keeps showing up week
after week becomes something the agent can lean on, and one that fades out is marked inactive.

Everything here is plain pandas so it runs the same on a laptop, in a job and in tests.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

import numpy as np
import pandas as pd

PATTERN_COLUMNS = ["pattern_id", "category", "statement", "evidence", "effect_pct", "confidence",
                   "samples", "suggestion", "computed_on", "uses_synthetic"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@dataclass
class Pattern:
    pattern_id: str
    category: str
    statement: str
    evidence: str
    effect_pct: float
    confidence: str  # low | medium | high
    samples: int
    suggestion: str
    computed_on: date = field(default_factory=date.today)
    uses_synthetic: bool = False  # built from generated test data: never present as a real insight


def _confidence(n: int, effect: float, min_samples: int) -> str:
    if n >= 4 * min_samples and abs(effect) >= 15:
        return "high"
    if n >= 2 * min_samples:
        return "medium"
    return "low"


def _pct(a: float, b: float) -> float:
    return 0.0 if not b else (a - b) / b * 100.0


def _compare(df: pd.DataFrame, mask: pd.Series, metric: str, min_samples: int):
    """Mean of ``metric`` where mask is True vs False, if both sides have enough data."""
    yes, no = df.loc[mask, metric].dropna(), df.loc[~mask, metric].dropna()
    if len(yes) < min_samples or len(no) < min_samples:
        return None
    return yes.mean(), no.mean(), len(yes) + len(no)


def mine(daily: pd.DataFrame, hourly: pd.DataFrame | None, cfg, today: date | None = None) -> list[Pattern]:
    p, g = cfg["patterns"], cfg["goals"]
    today = today or date.today()
    min_n, min_eff = p["min_samples"], p["min_effect_pct"]

    df = daily.copy()
    df["local_date"] = pd.to_datetime(df["local_date"])
    end = df["local_date"].max()
    if pd.isna(end):
        return []
    df = df[df["local_date"] > end - pd.Timedelta(days=p["lookback_days"])].sort_values("local_date")
    df = df.set_index("local_date").asfreq("D").reset_index()  # one row per calendar day
    df["weekday_idx"] = df["local_date"].dt.day_of_week
    found: list[Pattern] = []

    # 1. workouts -> sleep that night (sleep is dated by the morning you wake up, so look one day ahead)
    if {"workouts", "sleep_hours"} <= set(df.columns):
        df["next_sleep"] = df["sleep_hours"].shift(-1)
        r = _compare(df, df["workouts"].fillna(0) > 0, "next_sleep", min_n)
        if r:
            yes, no, n = r
            eff = _pct(yes, no)
            if abs(eff) >= min_eff:
                more = eff > 0
                found.append(Pattern(
                    "workout_sleep", "sleep",
                    f"You sleep {'longer' if more else 'less'} after workout days: {yes:.1f} h vs {no:.1f} h.",
                    f"Next-night sleep after workout days vs rest days, last {p['lookback_days']} days.",
                    round(eff, 1), _confidence(n, eff, min_n), n,
                    "Workouts seem to help your sleep. A short session on low-energy days may still pay off."
                    if more else "Late or hard workouts may be cutting your sleep. Try finishing earlier."))

    # 2. weekday vs weekend steps
    if "steps" in df:
        r = _compare(df, df["weekday_idx"] >= 5, "steps", min_n)
        if r:
            wkend, wkday, n = r
            eff = _pct(wkend, wkday)
            if abs(eff) >= min_eff:
                found.append(Pattern(
                    "weekend_steps", "activity",
                    f"You walk {'more' if eff > 0 else 'less'} at weekends: {wkend:,.0f} vs {wkday:,.0f} steps on weekdays.",
                    "Average daily steps, Saturday and Sunday vs Monday to Friday.",
                    round(eff, 1), _confidence(n, eff, min_n), n,
                    "Weekdays are your weak spot; a walking meeting or a walk after work closes most of the gap."
                    if eff > 0 else "Weekends are quieter. Plan one outdoor activity each weekend."))

    # 3. late bedtime -> next-day steps
    if {"bedtime_min", "steps"} <= set(df.columns):
        late_cut = _bedtime_cut(g.get("target_bedtime"), df["bedtime_min"])
        if late_cut is not None:
            # bedtime_min on day d is the night that ended on morning d, so compare with steps on day d
            r = _compare(df, df["bedtime_min"] > late_cut, "steps", min_n)
            if r:
                late, early, n = r
                eff = _pct(late, early)
                if abs(eff) >= min_eff:
                    found.append(Pattern(
                        "late_bed_steps", "sleep",
                        f"After late nights you move {'less' if eff < 0 else 'more'} the next day: "
                        f"{late:,.0f} vs {early:,.0f} steps.",
                        f"Days after a bedtime later than {_hhmm(late_cut)} vs earlier nights.",
                        round(eff, 1), _confidence(n, eff, min_n), n,
                        "Protecting your bedtime looks like it protects tomorrow's activity too."))

    # 4. short sleep -> stress and resting heart rate the same day
    if "sleep_hours" in df:
        short = df["sleep_hours"] < g["sleep_hours"]
        for metric, label, unit in (("avg_stress", "stress score", ""), ("resting_hr", "resting heart rate", " bpm")):
            if metric not in df:
                continue
            r = _compare(df, short & df["sleep_hours"].notna(), metric, min_n)
            if r:
                s, ok, n = r
                eff = _pct(s, ok)
                if abs(eff) >= min_eff / 2:  # these move less in % terms
                    found.append(Pattern(
                        f"short_sleep_{metric}", "recovery",
                        f"On days after less than {g['sleep_hours']} h of sleep your {label} is "
                        f"{'higher' if eff > 0 else 'lower'}: {s:.0f}{unit} vs {ok:.0f}{unit}.",
                        f"Same-day {label} after short vs enough sleep.",
                        round(eff, 1), _confidence(n, eff, min_n), n,
                        "Short nights show up in your body the next day. Keep hard workouts for well-slept days."))

    # 5. which weekday is the most sedentary
    if "longest_sitting_min" in df:
        by_day = df.groupby("weekday_idx")["longest_sitting_min"].agg(["mean", "count"])
        by_day = by_day[by_day["count"] >= max(2, min_n // 3)]
        if len(by_day) >= 5:
            worst = int(by_day["mean"].idxmax())
            overall = df["longest_sitting_min"].mean()
            eff = _pct(by_day.loc[worst, "mean"], overall)
            if eff >= min_eff:
                found.append(Pattern(
                    "sitting_weekday", "activity",
                    f"{WEEKDAYS[worst]}s are your longest sitting days: the longest stretch averages "
                    f"{by_day.loc[worst, 'mean']:.0f} min vs {overall:.0f} min overall.",
                    "Longest stretch with almost no steps, by weekday.",
                    round(eff, 1), _confidence(int(by_day["count"].sum()), eff, min_n), int(by_day["count"].sum()),
                    f"Put movement breaks in your {WEEKDAYS[worst]} calendar."))

    # 6. which hours you sit the most (from hourly steps)
    if hourly is not None and not hourly.empty:
        h = hourly.copy()
        h["local_date"] = pd.to_datetime(h["local_date"])
        h = h[h["local_date"] > end - pd.Timedelta(days=p["lookback_days"])]
        waking = h[(h["hour"] >= g["waking_start_hour"]) & (h["hour"] < g["waking_end_hour"])]
        if waking["local_date"].nunique() >= min_n:
            per_hour = waking.groupby("hour")["steps"].mean()
            low = per_hour.nsmallest(3).sort_index()
            avg = per_hour.mean()
            eff = _pct(low.mean(), avg)
            if eff <= -min_eff:
                hours = ", ".join(f"{int(x):02d}:00" for x in low.index)
                found.append(Pattern(
                    "sitting_hours", "activity",
                    f"Your quietest waking hours are {hours}, with about {low.mean():.0f} steps an hour "
                    f"vs {avg:.0f} on average.",
                    "Average steps per hour of the day, waking hours only.",
                    round(eff, 1), _confidence(int(waking['local_date'].nunique()), eff, min_n),
                    int(waking["local_date"].nunique()),
                    "A 5-minute walk at the start of those hours breaks the longest sitting stretches."))

    # 7. trend: last 14 days vs the 14 before
    for metric, label, fmt in (("steps", "steps", "{:,.0f}"), ("sleep_hours", "sleep", "{:.1f} h"),
                               ("resting_hr", "resting heart rate", "{:.0f} bpm")):
        if metric not in df:
            continue
        last = df[df["local_date"] > end - pd.Timedelta(days=14)][metric].dropna()
        prev = df[(df["local_date"] <= end - pd.Timedelta(days=14)) &
                  (df["local_date"] > end - pd.Timedelta(days=28))][metric].dropna()
        if len(last) >= min_n and len(prev) >= min_n:
            eff = _pct(last.mean(), prev.mean())
            if abs(eff) >= min_eff:
                up = eff > 0
                good = up if metric != "resting_hr" else not up
                found.append(Pattern(
                    f"trend_{metric}", "trend",
                    f"Your {label} {'are' if metric == 'steps' else 'is'} {'up' if up else 'down'} {abs(eff):.0f}% "
                    f"over the last two weeks: "
                    f"{fmt.format(last.mean())} vs {fmt.format(prev.mean())}.",
                    "Average of the last 14 days vs the 14 days before.",
                    round(eff, 1), _confidence(len(last) + len(prev), eff, min_n), len(last) + len(prev),
                    "Nice direction, keep the routine that got you here." if good
                    else "Worth a look: what changed in the last two weeks?"))

    # 8. goal streaks (current run of days meeting each goal)
    for col, label in (("steps_goal_met", f"{g['daily_steps']:,}-step"), ("sleep_goal_met", f"{g['sleep_hours']} h sleep")):
        if col not in df:
            continue
        s = df[col].dropna().astype(bool)
        if s.empty:
            continue
        rate = s.mean() * 100
        streak = 0
        for v in reversed(s.tolist()):
            if not v:
                break
            streak += 1
        found.append(Pattern(
            f"goal_rate_{col}", "goals",
            f"You met your {label} goal on {rate:.0f}% of tracked days; current streak {streak} day(s).",
            f"Share of days with data in the last {p['lookback_days']} days.",
            round(rate, 1), _confidence(len(s), 20, min_n), len(s),
            "Small daily wins compound: aim to beat your current streak."))

    # 9. what your best days have in common (top 20% steps)
    if {"steps", "sleep_hours", "workouts"} <= set(df.columns):
        valid = df.dropna(subset=["steps"])
        if len(valid) >= 3 * min_n:
            cut = valid["steps"].quantile(0.8)
            best, rest = valid[valid["steps"] >= cut], valid[valid["steps"] < cut]
            wk_share = (best["weekday_idx"] >= 5).mean() * 100
            wo_best = (best["workouts"].fillna(0) > 0).mean() * 100
            wo_rest = (rest["workouts"].fillna(0) > 0).mean() * 100
            found.append(Pattern(
                "best_day_profile", "activity",
                f"Your most active days (over {cut:,.0f} steps) include a workout {wo_best:.0f}% of the time "
                f"vs {wo_rest:.0f}% on other days, and {wk_share:.0f}% of them fall on weekends.",
                "Top 20% of days by steps compared with the rest.",
                round(_pct(wo_best, wo_rest) if wo_rest else 0, 1), _confidence(len(valid), 20, min_n), len(valid),
                "Scheduling a workout is the simplest lever you have for a high-activity day."))

    syn = _synthetic_share(df)
    for pat in found:
        pat.computed_on = today
        pat.uses_synthetic = pat.uses_synthetic or syn.get(pat.pattern_id, False)
    return found


# Which synthetic part of gold_daily_health each daily pattern leans on.
_PATTERN_PARTS = {"sitting_weekday": "sitting", "sitting_hours": "sitting", "short_sleep_resting_hr": "minute heart rate",
                  "trend_resting_hr": "minute heart rate"}


def _synthetic_share(df: pd.DataFrame) -> dict[str, bool]:
    """A pattern counts as synthetic when more than half its days used generated data for its input."""
    if "synthetic_parts" not in df:
        return {}
    parts = df["synthetic_parts"].fillna("")
    return {pid: bool((parts.str.contains(part)).mean() > 0.5) for pid, part in _PATTERN_PARTS.items()}


def _hhmm(m: float) -> str:
    m = int(round(m)) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _bedtime_cut(target: str | None, bedtimes: pd.Series):
    """Late = after your target bedtime, or after your own median bedtime + 45 min if no target."""
    if target:
        h, m = (int(x) for x in str(target).split(":"))
        v = h * 60 + m
        return v + 1440 if h < 12 else v
    b = bedtimes.dropna()
    return None if b.empty else b.median() + 45


def merge_history(existing: pd.DataFrame | None, found: list[Pattern], today: date) -> pd.DataFrame:
    """Fold today's findings into the pattern history (first_seen, last_seen, times_confirmed, active)."""
    new = pd.DataFrame([asdict(x) for x in found], columns=PATTERN_COLUMNS)
    cols = PATTERN_COLUMNS + ["first_seen", "last_seen", "times_confirmed", "active"]
    if existing is not None and not existing.empty and "uses_synthetic" not in existing:
        existing = existing.assign(uses_synthetic=False)
    if existing is None or existing.empty:
        new["first_seen"] = today
        new["last_seen"] = today
        new["times_confirmed"] = 1
        new["active"] = True
        return new[cols]
    old = existing.set_index("pattern_id")
    rows = []
    for _, r in new.iterrows():
        d = r.to_dict()
        if r["pattern_id"] in old.index:
            prev = old.loc[r["pattern_id"]]
            d["first_seen"] = prev["first_seen"]
            already_today = str(prev["last_seen"]) == str(today)
            d["times_confirmed"] = int(prev["times_confirmed"]) + (0 if already_today else 1)
        else:
            d["first_seen"] = today
            d["times_confirmed"] = 1
        d["last_seen"] = today
        d["active"] = True
        rows.append(d)
    seen = set(new["pattern_id"])
    for pid, prev in old.iterrows():
        if pid not in seen:  # not found today: keep the history, mark it inactive
            d = prev.to_dict()
            d["pattern_id"] = pid
            d["active"] = False
            rows.append(d)
    out = pd.DataFrame(rows)
    for c in cols:
        if c not in out:
            out[c] = np.nan
    return out[cols]
