"""Turn learned patterns and today's numbers into a short list of timed nudges.

A nudge is a suggestion for a specific day and time ("11:30 take a 3-minute walk"). Each one names
the pattern or metric behind it so the app and the agent can explain *why*. Nudges built only on
generated test data are dropped unless ``nudges.include_synthetic`` is on.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta

import pandas as pd

NUDGE_COLUMNS = ["nudge_id", "for_date", "time_hint", "category", "message", "reason", "pattern_id",
                 "priority", "is_synthetic"]


def _id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def _hhmm(minutes: int) -> str:
    minutes %= 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _row(for_date, time_hint, category, message, reason, pattern_id, priority, synthetic):
    return {"nudge_id": _id(for_date, category, pattern_id, time_hint), "for_date": for_date,
            "time_hint": time_hint, "category": category, "message": message, "reason": reason,
            "pattern_id": pattern_id, "priority": priority, "is_synthetic": bool(synthetic)}


def build(patterns: pd.DataFrame, daily: pd.DataFrame, wellness: pd.DataFrame | None,
          hourly: pd.DataFrame | None, cfg, for_date: date | None = None) -> pd.DataFrame:
    n_cfg, g = cfg["nudges"], cfg["goals"]
    last_day = pd.to_datetime(daily["local_date"]).max().date() if not daily.empty else date.today()
    for_date = for_date or (last_day + timedelta(days=1))
    is_weekend = for_date.weekday() >= 5
    out: list[dict] = []
    active = patterns[patterns["active"].fillna(False).astype(bool)] if patterns is not None and not patterns.empty \
        else pd.DataFrame(columns=["pattern_id", "uses_synthetic"])
    pat = {r.pattern_id: r for r in active.itertuples(index=False)}

    # 1. Morning: readiness band from the latest morning.
    if wellness is not None and not wellness.empty and "readiness_band" in wellness:
        w = wellness.sort_values("local_date").dropna(subset=["readiness_score"])
        if not w.empty:
            r = w.iloc[-1]
            band, score = r["readiness_band"], r["readiness_score"]
            text = {"ready": "You recovered well. A good day for your harder workout.",
                    "steady": "Normal recovery. Keep to your usual plan.",
                    "easy": "Recovery looks low. Choose an easy walk over a hard session today."}.get(band)
            if text:
                out.append(_row(for_date, "08:00", "readiness", f"Readiness {score:.0f}: {text}",
                                f"Morning readiness on {r['local_date']}", None, 1 if band == "easy" else 3,
                                bool(r.get("is_synthetic", False))))

    # 2. Movement breaks just before your longest workday sitting hours.
    if not is_weekend and hourly is not None and not hourly.empty and "sedentary_min" in hourly:
        h = hourly.copy()
        h["local_date"] = pd.to_datetime(h["local_date"])
        h = h[(h["local_date"] > h["local_date"].max() - pd.Timedelta(days=cfg["patterns"]["lookback_days"]))
              & ~h["is_weekend"].fillna(False).astype(bool)
              & h["hour"].between(g["waking_start_hour"], g["waking_end_hour"] - 1)]
        if not h.empty:
            top = h.groupby("hour")["sedentary_min"].mean().nlargest(2)
            syn = bool(h["is_synthetic"].fillna(False).astype(bool).mean() > 0.5) if "is_synthetic" in h else False
            for hour, minutes in top.items():
                if minutes >= 30:
                    out.append(_row(for_date, _hhmm(int(hour) * 60 + 30), "movement",
                                    "Stand up and walk for 3 minutes.",
                                    f"You usually sit about {minutes:.0f} of 60 minutes around {int(hour):02d}:00 on workdays.",
                                    "sitting_workday_hours", 2, syn))

    # 3. Breathing break before a usual stress peak.
    p = pat.get("stress_peak_hours")
    if p is not None and not is_weekend:
        first = sorted(int(x) for x in re.findall(r"(\d{2}):00", str(p.statement)))
        if first:
            t = first[0] * 60 - n_cfg["breathing_lead_minutes"]
            out.append(_row(for_date, _hhmm(t), "stress", "Take a 3-minute breathing break before your busy hour.",
                            p.statement, p.pattern_id, 2, p.uses_synthetic))
    if "relief_breathing" in pat and "stress_peak_hours" not in pat:
        p = pat["relief_breathing"]
        out.append(_row(for_date, None, "stress", "When stress builds, a short breathing session helps you most.",
                        p.statement, p.pattern_id, 3, p.uses_synthetic))

    # 4. After-lunch walk when it seems to help.
    p = pat.get("meal_walk_stress")
    if p is not None and (p.effect_pct or 0) < 0:
        out.append(_row(for_date, "13:45", "nutrition", "A 10-minute walk after lunch.", p.statement,
                        p.pattern_id, 3, p.uses_synthetic))

    # 5. Bedtime when sleep debt has built up.
    d = daily.sort_values("local_date")
    if "sleep_debt_7d_hours" in d and d["sleep_debt_7d_hours"].notna().any():
        debt = float(d["sleep_debt_7d_hours"].dropna().iloc[-1])
        if debt >= n_cfg["bedtime_debt_hours"]:
            target = g.get("target_bedtime") or "22:45"
            out.append(_row(for_date, target, "sleep",
                            f"Start winding down by {target}. You're about {debt:.1f} h short on sleep this week.",
                            f"Sleep debt over the last 7 nights: {debt:.1f} h.", "sleep_debt", 1, False))

    # 6. Steps goal reminder when yesterday missed it.
    if not d.empty and "steps" in d:
        last = d.iloc[-1]
        if pd.notna(last.get("steps")) and last["steps"] < g["daily_steps"]:
            out.append(_row(for_date, "18:30", "movement",
                            f"An evening walk gets you to {g['daily_steps']:,} steps.",
                            f"Yesterday you walked {int(last['steps']):,} steps.", None, 3, False))

    nud = pd.DataFrame(out, columns=NUDGE_COLUMNS)
    if not n_cfg.get("include_synthetic", False):
        nud = nud[~nud["is_synthetic"].astype(bool)]
    return nud.sort_values(["priority", "time_hint"], na_position="last").reset_index(drop=True)
