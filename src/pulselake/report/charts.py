"""Matplotlib charts for the weekly PDF. Light, print-friendly, one axis per chart, thin marks."""
from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

BLUE, BLUE_DARK, BLUE_MID, BLUE_LIGHT = "#257de0", "#1757ac", "#519ced", "#9dc8f7"
ORANGE = "#f47230"
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": GRID, "axes.labelcolor": TEXT_2,
    "xtick.color": TEXT_2, "ytick.color": TEXT_2, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "axes.titlesize": 9, "axes.titleweight": "bold", "axes.titlecolor": TEXT, "axes.titlelocation": "left",
})


def _fig(w: float = 3.6, h: float = 2.1):
    fig, ax = plt.subplots(figsize=(w, h), dpi=200)
    ax.grid(axis="x", visible=False)
    return fig, ax


def _png(fig) -> io.BytesIO:
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf


def _labels(days: pd.Series) -> list[str]:
    return [pd.Timestamp(d).strftime("%a\n%d") for d in days]


def _goal(ax, value: float, label: str):
    """Dashed reference line; the goal is named in the chart title so the label never hits a bar."""
    ax.axhline(value, color=TEXT_2, linewidth=1, linestyle=(0, (4, 3)))
    ax.set_title(f"{ax.get_title(loc='left')}  ·  {label} (dashed)", loc="left")


def _empty(ax, msg: str):
    ax.text(0.5, 0.5, msg, ha="center", va="center", transform=ax.transAxes, color=TEXT_2)
    ax.set_xticks([])
    ax.set_yticks([])


def steps_chart(week: pd.DataFrame, goal: float):
    fig, ax = _fig()
    ax.set_title("Steps per day")
    if week["steps"].notna().any():
        x = range(len(week))
        ax.bar(x, week["steps"].fillna(0), color=BLUE, width=0.6, edgecolor="white", linewidth=1)
        ax.set_xticks(list(x), _labels(week["local_date"]))
        _goal(ax, goal, f"goal {goal:,.0f}")
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v/1000:.0f}k"))
    else:
        _empty(ax, "No step data this week")
    return _png(fig)


def sleep_chart(week: pd.DataFrame, goal_h: float):
    fig, ax = _fig()
    ax.set_title("Sleep per night (hours)")
    if week["sleep_hours"].notna().any():
        x = list(range(len(week)))
        deep = week["deep_min"].fillna(0) / 60
        rem = week["rem_min"].fillna(0) / 60
        light = week["light_min"].fillna(0) / 60
        staged = (deep + rem + light) > 0
        other = (week["sleep_hours"].fillna(0) - (deep + rem + light)).clip(lower=0).where(~staged, 0)
        bottom = pd.Series(0.0, index=week.index)
        for vals, color, name in ((deep, BLUE_DARK, "Deep"), (rem, BLUE_MID, "REM"), (light, BLUE_LIGHT, "Light"),
                                  (other, "#cfcfcf", "No stage data")):
            if vals.sum() > 0:
                ax.bar(x, vals, bottom=bottom, color=color, width=0.6, edgecolor="white", linewidth=1, label=name)
                bottom = bottom + vals
        ax.set_xticks(x, _labels(week["local_date"]))
        _goal(ax, goal_h, f"goal {goal_h:g} h")
        ax.legend(loc="upper right", fontsize=6.5, frameon=False, ncol=4)
        ax.set_ylim(0, max(goal_h, float(bottom.max())) * 1.45)
    else:
        _empty(ax, "No sleep recorded this week")
    return _png(fig)


def line_chart(week: pd.DataFrame, col: str, title: str, color: str = BLUE, fmt: str = "{:.0f}"):
    fig, ax = _fig()
    ax.set_title(title)
    s = week[col]
    if s.notna().any():
        x = list(range(len(week)))
        ax.plot(x, s, color=color, linewidth=2, marker="o", markersize=4, markeredgecolor="white")
        last = s.last_valid_index()
        ax.annotate(fmt.format(s[last]), (x[last], s[last]), xytext=(4, 4), textcoords="offset points",
                    fontsize=7, color=TEXT)
        ax.set_xticks(x, _labels(week["local_date"]))
        lo, hi = s.min(), s.max()
        pad = max((hi - lo) * 0.4, 2)
        ax.set_ylim(lo - pad, hi + pad)
    else:
        _empty(ax, f"No {title.lower()} data this week")
    return _png(fig)


def hourly_chart(hourly: pd.DataFrame, start_h: int, end_h: int):
    fig, ax = _fig(7.4, 2.0)
    ax.set_title("Average steps by hour of day (waking hours)")
    if not hourly.empty:
        per = hourly.groupby("hour")["steps"].mean().reindex(range(start_h, end_h), fill_value=0)
        ax.bar(per.index, per.values, color=BLUE, width=0.7, edgecolor="white", linewidth=1)
        ax.set_xticks(list(per.index), [f"{h:02d}" for h in per.index])
        low = per.nsmallest(3)
        for h, v in low.items():
            ax.annotate("low", (h, v), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=6,
                        color=TEXT_2)
    else:
        _empty(ax, "No minute-level steps this week")
    return _png(fig)


def sitting_chart(week: pd.DataFrame, limit: float):
    fig, ax = _fig()
    ax.set_title("Longest sitting (min)")
    if week["longest_sitting_min"].notna().any():
        x = list(range(len(week)))
        ax.bar(x, week["longest_sitting_min"].fillna(0), color=ORANGE, width=0.6, edgecolor="white", linewidth=1)
        ax.set_xticks(x, _labels(week["local_date"]))
        _goal(ax, limit, f"limit {limit:g}")
    else:
        _empty(ax, "No sitting data this week")
    return _png(fig)
