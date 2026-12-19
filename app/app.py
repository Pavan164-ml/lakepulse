"""PulseLake: ask questions about your health data and see the answers as charts.

Runs as a Databricks App (Streamlit). Tabs:
  Ask       chat with the agent (Databricks-hosted model); answers come with charts; remembers you
  Today     morning readiness, today's nudges, and "replay my day" hour by hour
  Overview  KPIs and charts for the last 7/30/90 days, plus what to focus on
  Insights  nudges, learned patterns, and what the agent remembers (edit or delete)
  Log       add a weight entry
  Reports   download weekly PDF reports
"""
from __future__ import annotations

import datetime as dt
import json
import uuid

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import backend as be
from pulselake.agent.insights import focus_cards
from pulselake.analytics.flags import class_goal_progress
from pulselake.ingest import manual
from pulselake.memory.base import KINDS, Memory

st.set_page_config(page_title="PulseLake", page_icon="🌊", layout="wide")
AVATARS = {"user": "🏃", "assistant": "🌊"}

BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#8a8a8a"
SUGGESTED = [
    "How did I do this week against my goals?",
    "When during the day do I sit the longest?",
    "When is my stress highest, and what brings it down?",
    "Replay yesterday for me",
    "What patterns have you noticed about me?",
]
TEST_DATA = "🧪 test data"


def q(sql_text: str, params: dict | None = None) -> pd.DataFrame:
    return pd.DataFrame(be.sql().query(sql_text, params))


@st.cache_data(ttl=600, show_spinner=False)
def daily(start: dt.date, end: dt.date) -> pd.DataFrame:
    df = q(f"SELECT * FROM {be.cfg().table('gold_daily_health')} WHERE local_date BETWEEN :s AND :e "
           "ORDER BY local_date", {"s": start, "e": end})
    if not df.empty:
        df["local_date"] = pd.to_datetime(df["local_date"])
    return df


@st.cache_data(ttl=600, show_spinner=False)
def latest_day() -> dt.date:
    rows = be.sql().query(f"SELECT max(local_date) AS d FROM {be.cfg().table('gold_daily_health')}")
    return rows[0]["d"] if rows and rows[0]["d"] else be.today()


def goal_line(fig, value, label):
    fig.add_hline(y=value, line_dash="dash", line_color=GRAY, line_width=1,
                  annotation_text=label, annotation_position="top left", annotation_font_color=GRAY)


def style(fig, height=300):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=40, b=10), plot_bgcolor="rgba(0,0,0,0)",
                      paper_bgcolor="rgba(0,0,0,0)", hovermode="x unified", legend_title_text="")
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.15)")
    return fig


def draw_chart(spec: dict):
    df = pd.DataFrame(spec.get("data") or [])
    x, ys = spec.get("x"), [y for y in (spec.get("y") or []) if y]
    if df.empty or not x or x not in df or not ys or any(y not in df for y in ys):
        return
    for y in ys:
        df[y] = pd.to_numeric(df[y], errors="coerce")
    title, color = spec.get("title"), spec.get("color")
    if spec.get("type") == "bar":
        fig = px.bar(df, x=x, y=ys[0], color=color if color in df else None, title=title,
                     color_discrete_sequence=[BLUE, ORANGE, "#00b894"])
    elif len(ys) == 1:
        fig = px.line(df, x=x, y=ys[0], markers=True, title=title, color_discrete_sequence=[BLUE])
    else:  # several measures of different scale: one small chart each, never two y-axes
        cols = st.columns(len(ys))
        for col, y in zip(cols, ys):
            f = px.line(df, x=x, y=y, markers=True, title=y.replace("_", " "), color_discrete_sequence=[BLUE])
            col.plotly_chart(style(f, 240), width="stretch")
        return
    st.plotly_chart(style(fig), width="stretch")


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown("### 🌊 PulseLake")
    st.caption(f"Health part of {be.user_name()}'s Personal OS · data up to {latest_day()}")
    try:
        _mem = be.memory()
        _note = f"Memory: {_mem.backend_name or 'on'}"
        if _mem.fallback_reason:
            _note += f" (fallback, {_mem.fallback_reason})"
        st.caption(_note)
    except Exception as exc:  # noqa: BLE001
        st.caption(f"Memory unavailable: {type(exc).__name__}")
    try:
        _used = q(f"SELECT round(sum(seconds) / 60, 1) AS m FROM {be.cfg().table('job_runs')} "
                  "WHERE started_at >= current_timestamp() - INTERVAL 7 DAYS")["m"].iloc[0]
        st.caption(f"Job time, last 7 days: {_used or 0} min")
    except Exception:
        pass  # job_runs appears after the first logged daily run
    if st.button("New conversation", width="stretch"):
        st.session_state.cid = uuid.uuid4().hex[:12]
        st.session_state.chat = []
    st.markdown("**Recent conversations**")
    try:
        for c in be.memory().conversations(limit=12):
            label = (c.get("title") or "Untitled")[:42]
            if st.button(label, key=f"c_{c['conversation_id']}", width="stretch"):
                st.session_state.cid = c["conversation_id"]
                st.session_state.chat = [
                    {"role": t.role, "content": t.content, "meta": json.loads(t.metadata or "{}")}
                    for t in be.memory().history(c["conversation_id"], limit=50)]
    except Exception as exc:  # first run before setup
        st.caption(f"No conversations yet ({type(exc).__name__}).")

st.session_state.setdefault("cid", uuid.uuid4().hex[:12])
st.session_state.setdefault("chat", [])

# A page switch instead of st.tabs: st.chat_input only pins to the window bottom outside tabs.
PAGES = ["Ask", "Today", "Overview", "Walks", "Insights", "Log weight", "Reports"]
page = st.segmented_control("Page", PAGES, default="Ask", key="page", label_visibility="collapsed") or "Ask"

# ------------------------------------------------------------------ Ask
if page == "Ask":
    if not st.session_state.chat:
        st.markdown(f"#### Hi {be.user_name()}, what would you like to know?")
        cols = st.columns(len(SUGGESTED))
        for col, text in zip(cols, SUGGESTED):
            if col.button(text, width="stretch"):
                st.session_state.pending = text
    panel = st.container()
    for i, m in enumerate(st.session_state.chat):
        with panel.chat_message(m["role"], avatar=AVATARS.get(m["role"])):
            st.markdown(m["content"])
            for spec in m.get("charts", []):
                draw_chart(spec)
            if m.get("steps"):
                with st.expander("How I got this"):
                    for s in m["steps"]:
                        st.caption(f"{s['tool']}({s['arguments']}) → {s['rows']} rows"
                                   + (f" · error: {s['error']}" if s.get("error") else ""))
            if m["role"] == "assistant":
                thumb = st.feedback("thumbs", key=f"fb-{st.session_state.cid}-{i}")
                if thumb is not None and m.get("rated") != thumb:
                    try:
                        be.save_feedback(st.session_state.cid, st.session_state.chat[i - 1]["content"],
                                         m["content"], thumb == 1)
                        m["rated"] = thumb
                    except Exception as exc:
                        st.caption(f"Could not save the rating: {exc}")
    question = st.chat_input("Ask about your sleep, steps, heart, workouts, sitting...") or st.session_state.pop("pending", None)
    if question:
        st.session_state.chat.append({"role": "user", "content": question})
        with panel.chat_message("user", avatar=AVATARS["user"]):
            st.markdown(question)
        with panel.chat_message("assistant", avatar=AVATARS["assistant"]):
            with st.spinner("Looking at your data..."):
                try:
                    res = be.agent().ask(question, conversation_id=st.session_state.cid)
                    st.markdown(res.answer)
                    for spec in res.charts:
                        draw_chart(spec)
                    st.session_state.chat.append({"role": "assistant", "content": res.answer, "charts": res.charts,
                                                  "steps": res.steps})
                    st.rerun()  # redraw from history, which adds the thumbs under the new answer
                except Exception as exc:
                    st.error(f"Something went wrong talking to the model or the warehouse: {exc}")

# ------------------------------------------------------------------ Today
if page == "Today":
    end = latest_day()
    # weekly class goals: progress so far this week (Monday to today)
    try:
        monday = be.today() - dt.timedelta(days=be.today().weekday())
        wk = q(f"SELECT local_date, exercise_code, code_source FROM {be.cfg().table('gold_workout_summary')} "
               "WHERE local_date >= :s", {"s": monday})
        goals = class_goal_progress(wk, be.cfg(), monday)
    except Exception:
        goals = []
    if goals:
        st.markdown(f"##### Classes this week (from {monday:%a %d %b})")
        for col, g in zip(st.columns(len(goals)), goals):
            col.metric(g["name"], f"{g['done']} of {g['per_week']}",
                       "goal met" if g["done"] >= g["per_week"] else f"{g['per_week'] - g['done']} to go",
                       delta_color="normal" if g["done"] >= g["per_week"] else "off")
            col.progress(min(g["done"] / g["per_week"], 1.0))
    day = st.date_input("Day", value=end, max_value=end, key="replay_day")
    try:
        well = q(f"SELECT * FROM {be.cfg().table('gold_wellness_daily')} WHERE local_date = :d", {"d": day})
    except Exception:
        well = pd.DataFrame()
    c1, c2, c3 = st.columns([1, 1, 2])
    if not well.empty:
        w = well.iloc[0]
        syn = bool(w.get("synthetic_parts"))
        c1.metric("Readiness", "–" if pd.isna(w["readiness_score"]) else f"{w['readiness_score']:.0f} / 100",
                  help="Sleep, overnight heart-rate dip, resting heart rate vs your usual, and sleep debt.")
        c1.caption(f"{w['readiness_band'] or ''}" + (f" · {TEST_DATA}: {w['synthetic_parts']}" if syn else ""))
        c2.metric("Wellness", "–" if pd.isna(w["wellness_score"]) else f"{w['wellness_score']:.0f} / 100",
                  help="Steps, sleep, moving through the day, sitting and stress against your goals.")
        parts = {k.replace("_part", "").replace("_", " "): w[k] for k in well.columns if k.endswith("_part")}
        pdf = pd.DataFrame({"part": list(parts), "score": [None if pd.isna(v) else float(v) for v in parts.values()]})
        fig = px.bar(pdf.dropna(), x="score", y="part", orientation="h", range_x=[0, 100],
                     color_discrete_sequence=[BLUE], title="What went into the scores (0 to 100)")
        c3.plotly_chart(style(fig, 240), width="stretch")
    else:
        c1.info("No scores for this day yet.")

    try:
        nud = q(f"SELECT time_hint, category, message, reason, is_synthetic FROM {be.cfg().table('gold_nudges')} "
                "ORDER BY time_hint")
    except Exception:
        nud = pd.DataFrame()
    if not nud.empty:
        st.markdown("##### Nudges for today")
        for n in nud.to_dict("records"):
            with st.container(border=True):
                st.markdown(f"**{n['time_hint'] or 'Any time'}** · {n['message']}")
                st.caption(n["reason"] + (f" · {TEST_DATA}" if n["is_synthetic"] else ""))

    st.markdown(f"##### Replay of {day:%A %d %B}")
    try:
        ev = q(f"SELECT start_local, end_local, kind, label, is_synthetic FROM {be.cfg().table('gold_day_timeline')} "
               "WHERE local_date = :d ORDER BY start_local", {"d": day})
        hrs = q(f"SELECT hour, steps, avg_hr, avg_stress, asleep, is_synthetic FROM {be.cfg().table('gold_hourly_summary')} "
                "WHERE local_date = :d ORDER BY hour", {"d": day})
    except Exception:
        ev, hrs = pd.DataFrame(), pd.DataFrame()
    if ev.empty and hrs.empty:
        st.info("Nothing recorded for this day.")
    else:
        if not ev.empty:
            ev["end_local"] = ev["end_local"].fillna(ev["start_local"] + pd.Timedelta(minutes=10))
            ev["shown"] = ev["label"] + ev["is_synthetic"].map({True: f"  ({TEST_DATA})", False: ""})
            fig = px.timeline(ev, x_start="start_local", x_end="end_local", y="kind", hover_name="shown",
                              color="kind", title="Your day in time order")
            fig.update_yaxes(title=None, autorange="reversed")
            st.plotly_chart(style(fig, 320), width="stretch")
        if not hrs.empty:
            a, b = st.columns(2)
            fig = px.bar(hrs, x="hour", y="steps", title="Steps by hour", color_discrete_sequence=[BLUE])
            a.plotly_chart(style(fig, 260), width="stretch")
            if hrs["avg_stress"].notna().any():
                fig = px.line(hrs, x="hour", y="avg_stress", markers=True, title="Stress by hour (0 to 100)",
                              color_discrete_sequence=[ORANGE])
                b.plotly_chart(style(fig, 260), width="stretch")
            if hrs["is_synthetic"].fillna(False).astype(bool).any():
                st.caption(f"{TEST_DATA}: some hourly heart-rate or stress values are generated until your full "
                           "export with minute files is loaded.")
        with st.expander("Table view"):
            st.dataframe(ev.drop(columns=["shown"], errors="ignore"), width="stretch", hide_index=True)

# ------------------------------------------------------------------ Overview
if page == "Overview":
    g = be.cfg()["goals"]
    span = st.segmented_control("Period", ["7 days", "30 days", "90 days", "1 year"], default="30 days")
    days = {"7 days": 7, "30 days": 30, "90 days": 90, "1 year": 365}[span or "30 days"]
    end = latest_day()
    df = daily(end - dt.timedelta(days=days - 1), end)
    prev = daily(end - dt.timedelta(days=2 * days - 1), end - dt.timedelta(days=days))

    def avg(frame, col):
        return None if frame.empty or col not in frame or frame[col].dropna().empty else float(frame[col].mean())

    if df.empty:
        st.info("No data yet. Run the daily pipeline job first.")
    else:
        k = st.columns(6)
        specs = [("Avg steps", "steps", "{:,.0f}", False), ("Avg sleep (h)", "sleep_hours", "{:.1f}", False),
                 ("Resting HR", "resting_hr", "{:.0f}", True), ("Longest sitting (min)", "longest_sitting_min", "{:.0f}", True),
                 ("Active hours", "active_hours", "{:.1f}", False), ("Avg stress", "avg_stress", "{:.0f}", True)]
        for col, (label, c, fmt, lower_better) in zip(k, specs):
            now, before = avg(df, c), avg(prev, c)
            col.metric(label, "–" if now is None else fmt.format(now),
                       None if now is None or before is None else fmt.format(now - before),
                       delta_color="inverse" if lower_better else "normal")
        met = df["steps_goal_met"].fillna(False).astype(bool)
        syn_days = int(df["is_synthetic"].fillna(False).astype(bool).sum()) if "is_synthetic" in df else 0
        if syn_days:
            st.caption(f"{TEST_DATA}: {syn_days} of these days include generated minute-level values "
                       "(active hours, sitting or heart rate). Steps, sleep and workouts are your real readings.")
        st.caption(f"Step goal met on {met.sum()} of {df['steps'].notna().sum()} days · "
                   f"sleep goal met on {df['sleep_goal_met'].fillna(False).astype(bool).sum()} of "
                   f"{df['sleep_hours'].notna().sum()} nights · compared with the {days} days before")

        cards = focus_cards(be.sql(), be.cfg(), end)
        if cards:
            st.markdown("##### What to focus on")
            cc = st.columns(len(cards))
            for col, c in zip(cc, cards):
                with col.container(border=True):
                    st.markdown(f"**{c['title']}**")
                    st.caption(f"{c['detail']}  ·  {c['badge']}")

        a, b = st.columns(2)
        fig = px.bar(df, x="local_date", y="steps", title="Steps", color_discrete_sequence=[BLUE])
        goal_line(fig, g["daily_steps"], f"goal {g['daily_steps']:,}")
        a.plotly_chart(style(fig), width="stretch")
        sl = df.melt(id_vars="local_date", value_vars=[c for c in ("deep_min", "rem_min", "light_min") if c in df],
                     var_name="stage", value_name="minutes")
        sl["hours"] = pd.to_numeric(sl["minutes"], errors="coerce") / 60
        sl["stage"] = sl["stage"].str.replace("_min", "").str.upper().str.replace("LIGHT", "Light").str.replace("DEEP", "Deep")
        fig = px.bar(sl, x="local_date", y="hours", color="stage", title="Sleep (hours by stage)",
                     color_discrete_map={"Deep": "#1757ac", "REM": "#519ced", "Light": "#9dc8f7"})
        goal_line(fig, g["sleep_hours"], f"goal {g['sleep_hours']} h")
        b.plotly_chart(style(fig), width="stretch")

        a, b = st.columns(2)
        fig = px.line(df, x="local_date", y="resting_hr", markers=True, title="Resting heart rate (bpm)",
                      color_discrete_sequence=[BLUE])
        a.plotly_chart(style(fig), width="stretch")
        fig = px.bar(df, x="local_date", y="longest_sitting_min", title="Longest sitting stretch (min)",
                     color_discrete_sequence=[ORANGE])
        goal_line(fig, g["max_sitting_minutes"], f"limit {g['max_sitting_minutes']} min")
        b.plotly_chart(style(fig), width="stretch")

        hourly = q(f"SELECT weekday, hour, avg(steps) AS steps FROM {be.cfg().table('gold_hourly_activity')} "
                   "WHERE local_date BETWEEN :s AND :e GROUP BY 1, 2", {"s": end - dt.timedelta(days=days - 1), "e": end})
        if not hourly.empty:
            order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            pv = hourly.pivot(index="weekday", columns="hour", values="steps").reindex(order)
            fig = go.Figure(go.Heatmap(z=pv.values, x=[f"{h:02d}" for h in pv.columns], y=pv.index,
                                       colorscale=[[0, "#eef5fe"], [1, "#0f4a96"]], colorbar=dict(title="steps"),
                                       hovertemplate="%{y} %{x}:00 · %{z:.0f} steps<extra></extra>"))
            fig.update_layout(title="When you move: average steps by weekday and hour (light = sitting)")
            st.plotly_chart(style(fig, 320), width="stretch")

        if df["weight_kg"].notna().any():
            fig = px.line(df.dropna(subset=["weight_kg"]), x="local_date", y="weight_kg", markers=True,
                          title="Weight (kg)", color_discrete_sequence=[BLUE])
            st.plotly_chart(style(fig), width="stretch")
        with st.expander("Table view"):
            st.dataframe(df, width="stretch", hide_index=True)

# ------------------------------------------------------------------ Insights
if page == "Walks":
    # when you walk: recorded walks plus walks found in your step counts (no location is used)
    span_days = st.segmented_control("Period ", [30, 90, 180], default=90, format_func=lambda d: f"{d} days") or 90
    try:
        wk = q(f"SELECT * FROM {be.cfg().table('gold_walks')} WHERE local_date >= :s ORDER BY start_local",
               {"s": latest_day() - dt.timedelta(days=int(span_days))})
    except Exception:
        wk = pd.DataFrame()
    if wk.empty:
        st.info("No walks yet. They appear after the next daily run.")
    else:
        wk["start_hour"] = wk["start_hour"].astype(int)
        c1, c2, c3 = st.columns(3)
        c1.metric("Walks", len(wk), help="Recorded by the watch or found in your 10-minute step counts.")
        c2.metric("Walks a week", f"{len(wk) / (int(span_days) / 7):.1f}")
        c3.metric("Typical length", f"{wk['minutes'].median():.0f} min")
        grid = wk.pivot_table(index="weekday", columns="start_hour", values="walk_id", aggfunc="count").reindex(
            ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]).reindex(columns=range(24)).fillna(0)
        fig = px.imshow(grid, aspect="auto", color_continuous_scale="Blues", labels={"x": "Hour", "y": "", "color": "Walks"},
                        title="When you walk (number of walks by weekday and start hour)")
        st.plotly_chart(style(fig, 320), width="stretch")
        st.caption(f"{int(wk['after_meal'].sum())} walks started 10-90 minutes after a logged lunch or dinner.")
        try:
            pats = q(f"SELECT statement, suggestion, confidence, samples FROM {be.cfg().table('gold_patterns')} "
                     "WHERE active AND category = 'walk_timing' AND NOT coalesce(uses_synthetic, false)")
        except Exception:
            pats = pd.DataFrame()
        for r in pats.to_dict("records"):
            with st.container(border=True):
                st.markdown(r["statement"])
                st.caption(f"{r['confidence']} confidence, {r['samples']} days. {r['suggestion']}")

if page == "Insights":
    a, b = st.columns([3, 2])
    with a:
        st.markdown("##### Patterns learned from your history")
        show_test = st.toggle("Show patterns found in test data", value=False)
        try:
            pats = q(f"SELECT statement, suggestion, confidence, times_confirmed, first_seen, last_seen, active, "
                     f"uses_synthetic FROM {be.cfg().table('gold_patterns')} ORDER BY active DESC, times_confirmed DESC")
            if not show_test:
                pats = pats[~pats["uses_synthetic"].fillna(False).astype(bool)]
            for p in pats.to_dict("records"):
                with st.container(border=True):
                    st.markdown(("" if p["active"] else "~~") + p["statement"] + ("" if p["active"] else "~~"))
                    st.caption(f"{p['suggestion']}  ·  confidence {p['confidence']} · confirmed "
                               f"{p['times_confirmed']}x since {p['first_seen']}"
                               + ("" if p["active"] else " · no longer seen")
                               + (f" · {TEST_DATA}" if p["uses_synthetic"] else ""))
        except Exception:
            st.caption("No patterns yet. They appear after the daily job has run on a few weeks of data.")
        st.markdown("##### Nudges in the last 14 days")
        try:
            fl = q(f"SELECT local_date, flag, severity, message, suggestion, is_synthetic AS test_data "
                   f"FROM {be.cfg().table('gold_health_flags')} "
                   "WHERE local_date >= :s ORDER BY local_date DESC", {"s": latest_day() - dt.timedelta(days=13)})
            if not show_test:
                fl = fl[~fl["test_data"].fillna(False).astype(bool)].drop(columns="test_data")
            st.dataframe(fl, width="stretch", hide_index=True)
        except Exception:
            st.caption("No nudges yet.")
    with b:
        st.markdown("##### What I remember about you")
        st.caption("The agent saves preferences, goals and facts you tell it. Rules are patterns it has confirmed "
                   "on several days; they come and go as your habits change. Delete anything that's wrong.")
        for m in sorted(be.memory().all_memories(), key=lambda m: m.created_at, reverse=True):
            c1, c2 = st.columns([5, 1])
            c1.markdown(f"**{m.kind}** · {m.content}")
            if c2.button("🗑", key=f"del_{m.memory_id}", help="Forget this"):
                be.memory().forget(m.memory_id)
                st.rerun()
        with st.form("add_memory", clear_on_submit=True):
            kind = st.selectbox("Kind", KINDS)
            text = st.text_input("Something I should remember", placeholder="e.g. I train legs on Wednesdays")
            if st.form_submit_button("Remember") and text.strip():
                be.memory().remember(Memory(kind=kind, content=text.strip(), source="user", importance=3))
                st.rerun()

# ------------------------------------------------------------------ Log weight
if page == "Log weight":
    st.markdown("##### Log your weight")
    st.caption("Saved to your raw data volume; it shows up in charts after the next daily pipeline run. "
               "Weight logged in Samsung Health arrives through the phone sync or export instead.")
    with st.form("weight", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        kg = c1.number_input("Weight (kg)", min_value=20.0, max_value=300.0, value=70.0, step=0.1)
        fat = c2.number_input("Body fat % (optional)", min_value=0.0, max_value=70.0, value=0.0, step=0.1)
        when = c3.date_input("Date", value=be.today())
        at = st.time_input("Time", value=dt.time(8, 0))
        if st.form_submit_button("Save"):
            line = manual.weight_line(kg, dt.datetime.combine(when, at), be.cfg().get("ingest.default_timezone"),
                                      fat or None)
            path = be.upload_manual(line, manual.file_name())
            st.success(f"Saved {kg:.1f} kg for {when}.")
            st.caption(path)

# ------------------------------------------------------------------ Reports
if page == "Reports":
    st.markdown("##### Weekly reports")
    st.caption("A new PDF is made every Monday morning by the weekly report job.")
    files = be.list_reports()
    if not files:
        st.info("No reports yet. Run the weekly report job once to create the first one.")
    for f in files[:12]:
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"📄 {f['name']}")
        c2.download_button("Download", data=be.download(f["path"]), file_name=f["name"], mime="application/pdf",
                           key=f["path"])
