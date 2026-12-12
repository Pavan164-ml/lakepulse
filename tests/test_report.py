import datetime as dt

import pandas as pd

from pulselake.report import weekly_pdf


def test_weekly_pdf_renders_from_synthetic_week(tmp_path, cfg, daily):
    start = dt.date(2026, 11, 23)
    week = daily[(pd.to_datetime(daily.local_date) >= pd.Timestamp(start))].head(7).copy()
    for c in ("deep_min", "rem_min", "light_min", "weight_kg", "bmi", "min_spo2", "avg_spo2"):
        week[c] = None
    data = {"week_start": start, "week_end": start + dt.timedelta(days=6), "daily": week.reset_index(drop=True),
            "this": {}, "prev": {"avg_steps": 7000}, "hourly": pd.DataFrame(), "workouts": pd.DataFrame(),
            "flags": pd.DataFrame(), "patterns": pd.DataFrame(),
            "wellness": pd.DataFrame({"local_date": week.local_date, "readiness_score": 70.0, "wellness_score": 65.0,
                                      "is_synthetic": True}),
            "sitting": pd.DataFrame()}
    summary, focus = weekly_pdf.template_summary(weekly_pdf.facts(data, cfg))
    out = weekly_pdf.render_pdf(data, cfg, summary, focus, str(tmp_path / "week.pdf"), name="Test")
    head = open(out, "rb").read(5)
    assert head == b"%PDF-"
