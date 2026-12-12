"""Weekly health report as a PDF: KPIs, charts, workouts, flags, patterns and a written summary.

    build_weekly_report(sql, cfg, week_start=None, llm=None, out_path="week.pdf")

Week = Monday to Sunday. With no week_start it reports the last complete week. The written summary
comes from the Databricks-hosted model when ``llm`` is given and ``report.use_llm_summary`` is on;
otherwise (or if the call fails) a template writes it, so the report never depends on the model.
"""
from __future__ import annotations

import datetime as dt
import json

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from pulselake.report import charts

INK, INK_2, LINE, PANEL, ACCENT = "#191919", "#666666", "#e6e6e6", "#f5f7fa", "#257de0"
GOOD, WARN = "#008a17", "#b35c00"


# ------------------------------------------------------------------ data
def last_complete_week(today: dt.date) -> dt.date:
    return today - dt.timedelta(days=today.weekday() + 7)


def load_week(sql, cfg, week_start: dt.date) -> dict:
    end = week_start + dt.timedelta(days=6)
    prev = week_start - dt.timedelta(days=7)
    daily = pd.DataFrame(sql.query(f"SELECT * FROM {cfg.table('gold_daily_health')} WHERE local_date BETWEEN :s AND :e",
                                   {"s": week_start, "e": end}))
    days = pd.DataFrame({"local_date": [week_start + dt.timedelta(days=i) for i in range(7)]})
    if not daily.empty:
        daily["local_date"] = pd.to_datetime(daily["local_date"]).dt.date
        daily = days.merge(daily, on="local_date", how="left")
    else:
        daily = days
    for col in ("steps", "sleep_hours", "deep_min", "rem_min", "light_min", "resting_hr", "avg_stress",
                "longest_sitting_min", "workouts", "workout_min", "weight_kg", "bmi", "avg_spo2", "min_spo2",
                "active_hours", "steps_goal_met", "sleep_goal_met", "hr_alerts"):
        if col not in daily:
            daily[col] = None
        if col not in ("steps_goal_met", "sleep_goal_met"):
            daily[col] = pd.to_numeric(daily[col], errors="coerce")

    def q(name, where, params, order=""):
        try:
            return pd.DataFrame(sql.query(f"SELECT * FROM {cfg.table(name)} WHERE {where} {order}", params))
        except Exception:
            return pd.DataFrame()

    weeks = q("gold_weekly_health", "week_start IN (:a, :b)", {"a": week_start, "b": prev})
    this_w = weeks[pd.to_datetime(weeks["week_start"]).dt.date == week_start].to_dict("records") if not weeks.empty else []
    prev_w = weeks[pd.to_datetime(weeks["week_start"]).dt.date == prev].to_dict("records") if not weeks.empty else []
    return {
        "week_start": week_start, "week_end": end, "daily": daily,
        "this": this_w[0] if this_w else {}, "prev": prev_w[0] if prev_w else {},
        "hourly": q("gold_hourly_activity", "local_date BETWEEN :s AND :e", {"s": week_start, "e": end}),
        "workouts": q("gold_workout_summary", "local_date BETWEEN :s AND :e", {"s": week_start, "e": end},
                      "ORDER BY start_local"),
        # generated test data never appears as a real insight in the report
        "flags": q("gold_health_flags", "local_date BETWEEN :s AND :e AND NOT coalesce(is_synthetic, false)",
                   {"s": week_start, "e": end}, "ORDER BY local_date"),
        "patterns": q("gold_patterns", "active AND NOT coalesce(uses_synthetic, false)", {}, "ORDER BY times_confirmed DESC"),
        "wellness": q("gold_wellness_daily", "local_date BETWEEN :s AND :e", {"s": week_start, "e": end},
                      "ORDER BY local_date"),
        "sitting": q("gold_sedentary_blocks", "local_date BETWEEN :s AND :e AND is_long", {"s": week_start, "e": end}),
    }


# ------------------------------------------------------------------ KPIs and text
def _avg(s: pd.Series):
    s = pd.to_numeric(s, errors="coerce").dropna()
    return None if s.empty else float(s.mean())


def kpis(data: dict, cfg) -> list[dict]:
    d, prev, g = data["daily"], data["prev"], cfg["goals"]

    def delta(now, before, unit="", better_up=True, fmt="{:+,.0f}"):
        if now is None or before is None or pd.isna(before):
            return "no data last week", INK_2
        diff = now - float(before)
        good = (diff >= 0) == better_up
        return f"{fmt.format(diff)}{unit} vs last week", (GOOD if good else WARN) if abs(diff) > 1e-9 else INK_2

    steps = _avg(d["steps"])
    sleep = _avg(d["sleep_hours"])
    rhr = _avg(d["resting_hr"])
    sit = _avg(d["longest_sitting_min"])
    tracked_steps = int(d["steps"].notna().sum())
    tracked_sleep = int(d["sleep_hours"].notna().sum())
    met_steps = int((d["steps"] >= g["daily_steps"]).sum())
    met_sleep = int((d["sleep_hours"] >= g["sleep_hours"]).sum())
    workouts = int(d["workouts"].fillna(0).sum())
    wmin = float(d["workout_min"].fillna(0).sum())
    weight = d["weight_kg"].dropna()
    out = [
        {"label": "Avg daily steps", "value": f"{steps:,.0f}" if steps is not None else "–",
         "note": delta(steps, prev.get("avg_steps"))},
        {"label": f"Days at {g['daily_steps']:,}+ steps", "value": f"{met_steps} / {tracked_steps or 7}",
         "note": (f"goal {g['daily_steps']:,} a day", INK_2)},
        {"label": "Avg sleep", "value": f"{sleep:.1f} h" if sleep is not None else "–",
         "note": delta(sleep, prev.get("avg_sleep_hours"), " h", fmt="{:+.1f}") if sleep is not None
         else ("no sleep recorded", WARN)},
        {"label": f"Nights at {g['sleep_hours']}+ h", "value": f"{met_sleep} / {tracked_sleep}" if tracked_sleep else "–",
         "note": (f"{tracked_sleep} night(s) tracked", INK_2)},
        {"label": "Resting heart rate", "value": f"{rhr:.0f} bpm" if rhr is not None else "–",
         "note": delta(rhr, prev.get("avg_resting_hr"), " bpm", better_up=False)},
        {"label": "Workouts", "value": f"{workouts}", "note": (f"{wmin:.0f} minutes in total", INK_2)},
        {"label": "Longest sitting (avg)", "value": f"{sit:.0f} min" if sit is not None else "–",
         "note": delta(sit, prev.get("avg_longest_sitting_min"), " min", better_up=False)},
        {"label": "Weight", "value": f"{weight.iloc[-1]:.1f} kg" if not weight.empty else "–",
         "note": (f"{weight.iloc[-1] - weight.iloc[0]:+.1f} kg this week" if len(weight) > 1
                  else ("log at least every 2 days" if weight.empty else "1 entry this week"), INK_2)},
    ]
    w = data.get("wellness")
    if w is not None and not w.empty:
        ready, well = _avg(w["readiness_score"]), _avg(w["wellness_score"])
        test = bool(w["is_synthetic"].fillna(False).astype(bool).any()) if "is_synthetic" in w else False
        out += [{"label": "Avg readiness", "value": f"{ready:.0f} / 100" if ready is not None else "–",
                 "note": ("includes test data" if test else "sleep, heart-rate dip, recovery", WARN if test else INK_2)},
                {"label": "Avg wellness", "value": f"{well:.0f} / 100" if well is not None else "–",
                 "note": ("steps, sleep, moving, sitting, stress", INK_2)}]
    return out


def facts(data: dict, cfg) -> dict:
    """Compact numbers for the summary writer (also what the LLM sees)."""
    d = data["daily"]
    best = d.loc[d["steps"].idxmax()] if d["steps"].notna().any() else None
    return {
        "week": f"{data['week_start']} to {data['week_end']}",
        "kpis": {k["label"]: k["value"] for k in kpis(data, cfg)},
        "best_step_day": None if best is None else {"date": str(best["local_date"]), "steps": int(best["steps"])},
        "days_without_steps_data": int(d["steps"].isna().sum()),
        "nights_without_sleep_data": int(d["sleep_hours"].isna().sum()),
        "avg_stress": _avg(d["avg_stress"]),
        "lowest_spo2": None if d["min_spo2"].dropna().empty else float(d["min_spo2"].min()),
        "workout_types": sorted(set(data["workouts"]["exercise"].dropna())) if not data["workouts"].empty else [],
        "flags": data["flags"]["flag"].value_counts().to_dict() if not data["flags"].empty else {},
        "patterns": data["patterns"]["statement"].head(5).tolist() if not data["patterns"].empty else [],
        "avg_readiness": _avg(data["wellness"]["readiness_score"]) if not data["wellness"].empty else None,
        "avg_wellness": _avg(data["wellness"]["wellness_score"]) if not data["wellness"].empty else None,
        "long_sitting_stretches": int(len(data["sitting"])),
        "heart_rate_alerts": int(pd.to_numeric(d["hr_alerts"], errors="coerce").fillna(0).sum()),
        "days_with_test_data": _test_days(data),
        "goals": cfg["goals"],
    }


def _test_days(data: dict) -> int:
    d = data["daily"]
    return int(d["is_synthetic"].fillna(False).astype(bool).sum()) if "is_synthetic" in d else 0


def template_summary(f: dict) -> tuple[str, list[str]]:
    k = f["kpis"]
    parts = [f"You averaged {k['Avg daily steps']} steps a day and hit your step goal on {k[next(x for x in k if x.startswith('Days at'))]} days."]
    if k["Avg sleep"] != "–":
        parts.append(f"Sleep averaged {k['Avg sleep']}, with {k[next(x for x in k if x.startswith('Nights at'))]} nights at goal.")
    else:
        parts.append("No sleep was recorded this week, so wear the watch to bed to get sleep insights.")
    parts.append(f"You logged {k['Workouts']} workout(s); your longest sitting stretch averaged {k['Longest sitting (avg)']}.")
    if f["best_step_day"]:
        parts.append(f"Your most active day was {f['best_step_day']['date']} with {f['best_step_day']['steps']:,} steps.")
    focus = []
    flags = f["flags"]
    if flags.get("steps_below_goal"):
        focus.append("Add a 15-minute walk on low-step days, ideally after lunch.")
    if flags.get("long_sitting"):
        focus.append("Break up sitting: stand and walk for 2 to 3 minutes every hour.")
    if flags.get("sleep_below_goal") or f["nights_without_sleep_data"] >= 4:
        focus.append("Protect a consistent bedtime and wear the watch at night.")
    if not focus:
        focus.append("Keep the routine going and aim to beat this week's step average.")
    return " ".join(parts), focus[:3]


def llm_summary(llm, f: dict) -> tuple[str, list[str]] | None:
    prompt = ("Write a warm, specific weekly health summary for the person whose numbers are below. "
              "Use only these numbers. 4 to 6 sentences covering steps, sleep, heart, workouts and sitting, "
              "then up to 3 concrete focus points for next week tied to their goals and patterns. "
              "Not medical advice. Reply as JSON: {\"summary\": \"...\", \"focus\": [\"...\"]}.\n\n"
              + json.dumps(f, default=str))
    try:
        reply = llm.chat([{"role": "user", "content": prompt}], None)
        text = reply.get("content", "")
        obj = json.loads(text[text.find("{"): text.rfind("}") + 1])
        return str(obj["summary"]), [str(x) for x in obj.get("focus", [])][:3]
    except Exception:
        return None


# ------------------------------------------------------------------ PDF
def _styles():
    ss = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("t", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=20, textColor=INK,
                                alignment=TA_LEFT, spaceAfter=2),
        "sub": ParagraphStyle("s", parent=ss["Normal"], fontSize=9.5, textColor=INK_2, spaceAfter=10),
        "h2": ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, textColor=INK,
                             spaceBefore=10, spaceAfter=6),
        "body": ParagraphStyle("b", parent=ss["Normal"], fontSize=9.5, leading=14, textColor=INK),
        "small": ParagraphStyle("sm", parent=ss["Normal"], fontSize=7.5, leading=10, textColor=INK_2),
        "kv": ParagraphStyle("kv", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=15, textColor=INK, leading=18),
        "kl": ParagraphStyle("kl", parent=ss["Normal"], fontSize=7.5, textColor=INK_2, leading=9),
    }


def _kpi_grid(items: list[dict], st) -> Table:
    cells = []
    for it in items:
        note, color = it["note"]
        cells.append([Paragraph(it["label"], st["kl"]), Paragraph(it["value"], st["kv"]),
                      Paragraph(f'<font color="{color}">{note}</font>', st["kl"])])
    while len(cells) % 4:
        cells.append("")
    rows = [cells[i:i + 4] for i in range(0, len(cells), 4)]
    t = Table(rows, colWidths=[44 * mm] * 4, rowHeights=[20 * mm] * len(rows))
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(PANEL)),
                           ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(LINE)),
                           ("INNERGRID", (0, 0), (-1, -1), 2, colors.white),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                           ("TOPPADDING", (0, 0), (-1, -1), 5)]))
    return t


def _table(header: list[str], rows: list[list], widths: list[float], st) -> Table:
    data = [[Paragraph(f"<b>{h}</b>", st["small"]) for h in header]]
    data += [[Paragraph(str(c), st["small"]) for c in r] for r in rows]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(INK_2)),
                           ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor(LINE)),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _img(buf, w_mm: float, h_mm: float) -> Image:
    return Image(buf, width=w_mm * mm, height=h_mm * mm)


def render_pdf(data: dict, cfg, summary: str, focus: list[str], out_path: str, name: str = "") -> str:
    st, g = _styles(), cfg["goals"]
    ws, we = data["week_start"], data["week_end"]
    d = data["daily"]
    doc = SimpleDocTemplate(out_path, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=f"PulseLake weekly report {ws}", author="PulseLake")
    story = [Paragraph("Your week in health", st["title"]),
             Paragraph(f"{name + ' · ' if name else ''}{ws:%a %d %b} to {we:%a %d %b %Y} · PulseLake weekly report",
                       st["sub"]),
             _kpi_grid(kpis(data, cfg), st),
             Paragraph("Summary", st["h2"]), Paragraph(summary, st["body"])]
    if focus:
        story += [Spacer(1, 4), Paragraph("<b>Focus for next week</b>", st["body"])]
        story += [Paragraph(f"• {x}", st["body"]) for x in focus]

    pair = lambda a, b: Table([[_img(a, 88, 52), _img(b, 88, 52)]], colWidths=[91 * mm, 91 * mm])  # noqa: E731
    story += [Paragraph("Activity", st["h2"]),
              pair(charts.steps_chart(d, g["daily_steps"]), charts.sitting_chart(d, g["max_sitting_minutes"])),
              _img(charts.hourly_chart(data["hourly"], g["waking_start_hour"], g["waking_end_hour"]), 182, 50),
              KeepTogether([Paragraph("Sleep and recovery", st["h2"]),
                            pair(charts.sleep_chart(d, g["sleep_hours"]),
                                 charts.line_chart(d, "resting_hr", "Resting heart rate (bpm)"))])]
    extra = []
    if d["avg_stress"].notna().any():
        extra.append(charts.line_chart(d, "avg_stress", "Average stress (0-100)", charts.ORANGE))
    if d["weight_kg"].notna().any():
        extra.append(charts.line_chart(d, "weight_kg", "Weight (kg)", fmt="{:.1f}"))
    if len(extra) == 2:
        story.append(pair(*extra))
    elif extra:
        story.append(Table([[_img(extra[0], 88, 52), ""]], colWidths=[91 * mm, 91 * mm]))

    story.append(PageBreak())
    story.append(Paragraph("Day by day", st["h2"]))
    rows = []
    for r in d.itertuples(index=False):
        f = lambda v, fmt: "–" if v is None or pd.isna(v) else fmt.format(v)  # noqa: E731
        rows.append([f"{r.local_date:%a %d}", f(r.steps, "{:,.0f}"), f(r.sleep_hours, "{:.1f}"),
                     f(r.resting_hr, "{:.0f}"), f(r.longest_sitting_min, "{:.0f}"), f(r.active_hours, "{:.0f}"),
                     f(r.avg_stress, "{:.0f}"), f(r.workouts, "{:.0f}")])
    story.append(_table(["Day", "Steps", "Sleep h", "Rest HR", "Longest sit", "Active h", "Stress", "Workouts"],
                        rows, [24 * mm, 24 * mm, 20 * mm, 20 * mm, 24 * mm, 22 * mm, 20 * mm, 22 * mm], st))

    wk = data["workouts"]
    story.append(Paragraph("Workouts", st["h2"]))
    if wk.empty:
        story.append(Paragraph("No workouts logged this week.", st["body"]))
    else:
        rows = [[pd.Timestamp(r["start_local"]).strftime("%a %d %H:%M"), r.get("title") or str(r["exercise"]).replace("_", " ").capitalize(),
                 f"{r['duration_min']:.0f} min" if pd.notna(r["duration_min"]) else "–",
                 f"{r['calories']:.0f}" if pd.notna(r.get("calories")) else "–",
                 f"{r['avg_hr']:.0f}" if pd.notna(r.get("avg_hr")) else "–",
                 f"{r['hard_min']:.0f} min" if pd.notna(r.get("hard_min")) else "–",
                 f"{r['hr_drop_1min']:.0f} bpm" if pd.notna(r.get("hr_drop_1min")) else "–",
                 f"{r['sleep_hours_after']:.1f} h" if pd.notna(r.get("sleep_hours_after")) else "–"]
                for r in wk.to_dict("records")]
        story.append(_table(["When", "Workout", "Duration", "kcal", "Avg HR", "Zones 4-5", "HR drop 1 min",
                             "Sleep that night"], rows,
                            [27 * mm, 36 * mm, 18 * mm, 14 * mm, 16 * mm, 20 * mm, 24 * mm, 27 * mm], st))
        if "is_synthetic" in wk and wk["is_synthetic"].fillna(False).astype(bool).any():
            story.append(Paragraph("Heart-rate zones and recovery use generated minute heart rate until the full "
                                   "export is loaded.", st["small"]))

    fl = data["flags"]
    story.append(Paragraph("Nudges this week", st["h2"]))
    if fl.empty:
        story.append(Paragraph("Nothing flagged. Well done.", st["body"]))
    else:
        counts = fl.groupby("flag").agg(days=("local_date", "nunique"), message=("message", "last"),
                                        suggestion=("suggestion", "first")).reset_index()
        rows = [[r.flag.replace("_", " "), r.days, r.message, r.suggestion] for r in counts.itertuples()]
        story.append(_table(["Flag", "Days", "Latest", "Try this"], rows, [30 * mm, 12 * mm, 70 * mm, 70 * mm], st))

    pt = data["patterns"]
    if not pt.empty:
        story.append(KeepTogether([Paragraph("Patterns learned from your history", st["h2"])] + [
            _table(["Pattern", "Confidence", "Seen"],
                   [[r["statement"], r["confidence"], f"{r['times_confirmed']}x since {r['first_seen']}"]
                    for r in pt.head(8).to_dict("records")], [120 * mm, 24 * mm, 38 * mm], st)]))

    missing = int(d["steps"].isna().sum()), int(d["sleep_hours"].isna().sum())
    test_days = _test_days(data)
    test_note = (f" {test_days} day(s) include generated minute-level test values (active hours, sitting or "
                 "heart rate) until the full export with minute files is loaded; patterns and nudges built on them "
                 "are left out of this report." if test_days else "")
    story += [Spacer(1, 10), Paragraph(
        f"Data notes: {missing[0]} day(s) without step data and {missing[1]} night(s) without sleep data this week."
        f"{test_note} Wellness insights from your watch, not medical advice. Generated by PulseLake on Databricks.",
        st["small"])]
    doc.build(story)
    return out_path


def build_weekly_report(sql, cfg, out_path: str, week_start: dt.date | None = None, llm=None,
                        today: dt.date | None = None, name: str = "") -> str:
    today = today or dt.date.today()
    week_start = week_start or last_complete_week(today)
    data = load_week(sql, cfg, week_start)
    f = facts(data, cfg)
    result = llm_summary(llm, f) if llm is not None and cfg.get("report.use_llm_summary", True) else None
    summary, focus = result or template_summary(f)
    return render_pdf(data, cfg, summary, focus, out_path, name)
