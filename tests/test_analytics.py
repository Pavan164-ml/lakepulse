import datetime as dt

import pandas as pd

from pulselake.analytics import context_patterns, flags, nudges, patterns


def test_planted_sleep_stress_pattern_is_found(daily, cfg):
    found = {p.pattern_id: p for p in patterns.mine(daily, None, cfg, today=dt.date(2026, 11, 29))}
    assert "short_sleep_avg_stress" in found
    assert found["short_sleep_avg_stress"].effect_pct > 0
    assert "weekend_steps" in found


def test_merge_history_counts_confirmations(daily, cfg):
    d1, d2 = dt.date(2026, 11, 28), dt.date(2026, 11, 29)
    first = patterns.merge_history(None, patterns.mine(daily, None, cfg, today=d1), d1)
    second = patterns.merge_history(first, patterns.mine(daily, None, cfg, today=d2), d2)
    assert (second.set_index("pattern_id")["times_confirmed"] >= 2).any()
    # an old table without uses_synthetic still merges
    third = patterns.merge_history(second.drop(columns="uses_synthetic"), [], d2)
    assert not third["active"].any()


def test_alert_flags_suggest_doctor_after_several(daily, cfg):
    d = daily.copy()
    d.loc[d.index[-3:], "hr_alerts"] = 1
    f = flags.alert_flags(d, cfg)
    assert "hr_alerts_repeated" in set(f["flag"])
    assert "doctor" in f[f["flag"] == "hr_alerts_repeated"]["suggestion"].iloc[0]


def test_class_goal_flags_count_codes_per_complete_week():
    cfg = {"goals": {"class_goals_since": "2026-12-16", "class_goals": [
        {"name": "Dance", "per_week": 2, "samsung": [8002], "health_connect": [16]},
        {"name": "HRX", "per_week": 3, "samsung": [], "health_connect": []}]}}  # no codes: off
    w = pd.DataFrame({"local_date": [dt.date(2026, 12, 14), dt.date(2026, 12, 18), dt.date(2026, 12, 22)],
                      "exercise_code": ["8002", "16", "8002"],
                      "code_source": ["samsung", "health_connect", "samsung"]})
    f = flags.class_goal_flags(w, cfg, today=dt.date(2026, 12, 29))
    # week of 14 Dec met (2), week of 21 Dec missed (1), week of 28 Dec not complete yet
    assert list(f["local_date"]) == [dt.date(2026, 12, 21)]
    assert f["value"].iloc[0] == 1 and "Dance" in f["message"].iloc[0]


def test_class_goal_progress_counts_this_week_and_skips_goals_without_codes():
    cfg = {"goals": {"class_goals": [
        {"name": "Dance", "per_week": 2, "samsung": [8002], "health_connect": []},
        {"name": "HRX", "per_week": 3, "samsung": [], "health_connect": []}]}}
    w = pd.DataFrame({"local_date": [dt.date(2026, 12, 13), dt.date(2026, 12, 14), dt.date(2026, 12, 16)],
                      "exercise_code": ["8002", "8002", "1001"], "code_source": ["samsung"] * 3})
    assert flags.class_goal_progress(w, cfg, dt.date(2026, 12, 14)) == [{"name": "Dance", "per_week": 2, "done": 1}]


def test_walk_timing_finds_usual_window_and_evening_sleep_effect(daily, cfg):
    d = daily.copy()
    d["local_date"] = pd.to_datetime(d["local_date"]).dt.date
    days = sorted(d["local_date"])[-60:]
    walk_days = [x for x in days if pd.Timestamp(x).dayofweek < 5 and x.toordinal() % 3 != 0]
    walks = pd.DataFrame({"local_date": walk_days, "start_hour": 19, "minutes": 25.0, "is_weekend": False})
    d["sleep_hours"] = 6.5
    for x in walk_days:  # planted effect: the night after a walk is longer
        nxt = x + dt.timedelta(days=1)
        d.loc[d["local_date"] == nxt, "sleep_hours"] = 7.8
    found = {p.pattern_id: p for p in context_patterns.walk_timing(walks, d, cfg, pd.Timestamp(days[-1]), 90)}
    assert "walk_window_weekdays" in found and "19:00" in found["walk_window_weekdays"].statement
    assert found["walk_evening_sleep"].effect_pct > 0
    assert context_patterns.walk_timing(walks.iloc[0:0], d, cfg, pd.Timestamp(days[-1]), 90) == []


def test_water_flag_skips_unlogged_days(daily, cfg):
    d = daily.copy()
    d["water_ml"] = None
    d.loc[d.index[-1], "water_ml"] = 1500.0
    d.loc[d.index[-2], "water_ml"] = 0.0
    f = flags.daily_flags(d, cfg)
    assert list(f[f["flag"] == "water_below_goal"]["local_date"]) == [d["local_date"].iloc[-1]]


def test_synthetic_flags_are_marked(daily, cfg):
    d = daily.copy()
    d["synthetic_parts"] = "sitting"
    f = flags.mark_synthetic(flags.daily_flags(d, cfg), d)
    assert f[f["flag"] == "long_sitting"]["is_synthetic"].all()
    assert not f[f["flag"] == "sleep_below_goal"]["is_synthetic"].any()


def _hourly(days=40):
    rows = []
    for i in range(days):
        day = dt.date(2026, 10, 1) + dt.timedelta(days=i)
        weekend = day.weekday() >= 5
        for h in range(8, 22):
            stress = 45 + (15 if (h == 11 and not weekend) else 0)
            rows.append({"local_date": day, "hour": h, "hour_start": pd.Timestamp(day) + pd.Timedelta(hours=h),
                         "is_weekend": weekend, "asleep": False, "avg_stress": stress,
                         "breathing_prev_hour": h == 15, "active_hour": h in (9, 18), "in_workout": False,
                         "sedentary_min": 50 if h in (12, 16) else 20, "short_sleep_last_night": False,
                         "is_synthetic": True})
    return pd.DataFrame(rows)


def test_context_patterns_find_stress_peak_and_mark_synthetic(daily, cfg):
    h = _hourly()
    found = {p.pattern_id: p for p in context_patterns.stress_triggers(h, cfg, pd.Timestamp("2026-11-09"), 90)}
    assert "stress_peak_hours" in found and "11:00" in found["stress_peak_hours"].statement
    assert found["stress_peak_hours"].uses_synthetic
    sit = context_patterns.sitting_workday(h, cfg, pd.Timestamp("2026-11-09"), 90)
    assert sit and "12:00" in sit[0].statement


def test_nudges_skip_synthetic_and_include_bedtime(daily, cfg):
    d = daily.copy()
    d.loc[d.index[-1], "sleep_debt_7d_hours"] = 4.0
    pats = pd.DataFrame([{"pattern_id": "stress_peak_hours", "statement": "peaks around 11:00", "active": True,
                          "uses_synthetic": True, "effect_pct": 20.0}])
    n = nudges.build(pats, d, None, None, cfg)
    assert "sleep" in set(n["category"])
    assert not n["is_synthetic"].any()  # the synthetic stress nudge is dropped


def test_correlations_report_n(daily):
    c = context_patterns.correlations(daily)
    row = c[(c.metric_a == "sleep_hours") & (c.metric_b == "avg_stress") & (c.lag_days == 0)].iloc[0]
    assert row["r"] < -0.5 and row["n"] >= 20
