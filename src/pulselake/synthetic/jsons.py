"""Generate the JSON time series that Samsung links from CSV rows, as clearly marked synthetic data.

Samsung keeps minute-level detail (heart rate, stress, SpO2, 10-minute steps, hourly movement,
workout tracks, alerts) in JSON files linked from a CSV column. This module writes those files
for any export folder, so every minute-level feature can be built and tested before the real
JSON files are loaded. The values are generated from each CSV row's own summary (its average,
minimum and maximum, its daily step total), so they are consistent with the CSVs.

Every file is written under ``<export>/jsons/<data type>/<first char>/<file name>``, the same
layout as a real export, and a ``jsons/_SYNTHETIC`` marker is written next to them. Bronze reads
the marker and stores ``is_synthetic = true`` on every row, which flows to silver and gold, the
app shows a "synthetic" badge, and the agent says so. When the real ``jsons/`` folder arrives it
replaces this one and nothing else changes.

Usage::

    python -m pulselake.synthetic.jsons --export data/sample/samsung_export/samsunghealth_sample_...

Never run this on a folder you upload to Databricks as real data unless you mean to: the marker
keeps it labelled, but it is still made-up detail.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from pulselake.ingest import samsung

MIN = 60_000
MARKER = "_SYNTHETIC"


# ---- helpers ----------------------------------------------------------------------
def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _epoch_ms(value: str | None) -> int | None:
    """Samsung UTC string or epoch ms -> epoch ms."""
    if not value:
        return None
    v = value.strip()
    if v.isdigit():
        return int(v)
    try:
        dt = datetime.strptime(v[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return int(dt.timestamp() * 1000)


def _offset_ms(time_offset: str | None) -> int:
    v = (time_offset or "UTC+0530").replace("UTC", "")
    try:
        sign = -1 if v.startswith("-") else 1
        v = v.lstrip("+-")
        return sign * (int(v[:2]) * 60 + int(v[2:4])) * MIN
    except (ValueError, IndexError):
        return 330 * MIN


def _rng(*parts) -> random.Random:
    seed = int(hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)
    return random.Random(seed)


def _clip(x, lo, hi):
    return max(lo, min(hi, x))


def _local_hour(ms: int, off: int) -> float:
    t = datetime.fromtimestamp((ms + off) / 1000, tz=timezone.utc)
    return t.hour + t.minute / 60


def _write(export_dir: str, data_type: str, name: str, data) -> None:
    path = samsung.json_path(export_dir, data_type, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))


def _rows(export_dir: str, data_type: str) -> list[dict]:
    for f in samsung.discover_files(export_dir):
        if f.data_type == data_type and os.path.dirname(f.path) == export_dir:
            return samsung.read_file(f.path)
    return []


# Typical share of a day's steps per hour when only the daily total is known (a desk-job day).
_HOUR_SHAPE = [0, 0, 0, 0, 0, 0, 1, 4, 7, 6, 4, 4, 6, 7, 4, 4, 5, 6, 8, 9, 7, 5, 2, 1]


class Context:
    """Facts shared across generators: workouts (for heart-rate recovery) and 10-min steps."""

    def __init__(self, export_dir: str):
        self.export_dir = export_dir
        self.workouts: list[tuple[int, int, float, float]] = []   # start, end, mean_hr, max_hr
        for r in _rows(export_dir, "com.samsung.shealth.exercise"):
            s, e = _epoch_ms(r.get("start_time")), _epoch_ms(r.get("end_time"))
            if s and e and e > s:
                self.workouts.append((s, e, _num(r.get("mean_heart_rate"), 0) or 125.0,
                                      _num(r.get("max_heart_rate"), 0) or 150.0))
        self.workouts.sort()
        # 10-minute step bins from the short-interval step file, when the export has one
        self.step_bins: dict[int, int] = defaultdict(int)
        for r in _rows(export_dir, "com.samsung.shealth.tracker.pedometer_step_count"):
            s = _epoch_ms(r.get("start_time"))
            c = _num(r.get("count"))
            if s and c is not None:
                b = s - s % (10 * MIN)
                self.step_bins[b] = max(self.step_bins[b], int(c))
        first = min((w[0] for w in self.workouts), default=None)
        self.first_workout_ms = first

    def workout_state(self, ms: int):
        """('in', mean, max) during a workout, ('after', minutes_after, start_hr, fitness) for 15 min
        after one, else None. Fitness improves slowly over time so recovery gets faster."""
        for s, e, mean, mx in self.workouts:
            if s <= ms < e:
                return ("in", mean, mx)
            if e <= ms < e + 15 * MIN:
                months = (s - (self.first_workout_ms or s)) / (30 * 24 * 60 * MIN)
                return ("after", (ms - e) / MIN, mean, min(1.0, 0.4 + 0.08 * months))
        return None


# ---- generators: one per (data type, link column) ----------------------------------
def heart_rate_bins(ctx: Context, row: dict, next_start: int | None) -> list[dict]:
    start = _epoch_ms(row.get("start_time"))
    if start is None:
        return []
    avg = _num(row.get("heart_rate"), 70.0)
    lo = _num(row.get("min"), avg - 6)
    hi = _num(row.get("max"), avg + 8)
    span = 10 if next_start is None else int(_clip((next_start - start) / MIN, 1, 60))
    rng = _rng("hr", row.get("datauuid"), start)
    out = []
    for i in range(span):
        t = start + i * MIN
        state = ctx.workout_state(t)
        if state and state[0] == "in":
            bpm = state[1] + rng.gauss(0, 6)
        elif state and state[0] == "after":
            # heart rate falls back towards rest; fitter -> faster fall (larger drop at 1 and 5 min)
            minutes, start_hr, fitness = state[1], state[2], state[3]
            tau = 6.0 - 3.5 * fitness
            bpm = avg + (start_hr - avg) * math.exp(-minutes / tau) + rng.gauss(0, 2)
        else:
            bpm = _clip(avg + rng.gauss(0, max(1.0, (hi - lo) / 4)), lo, hi)
        bpm = int(round(_clip(bpm, 35, 210)))
        out.append({"start_time": t, "end_time": t + 59_000, "heart_rate": bpm,
                    "heart_rate_min": max(30, bpm - rng.randint(1, 4)),
                    "heart_rate_max": bpm + rng.randint(1, 5)})
    return out


def stress_level(score: float) -> int:
    """Samsung's own level meaning is undocumented; this uses 0-3 bands for test data only."""
    return 0 if score < 30 else 1 if score < 50 else 2 if score < 75 else 3


def stress_bins(ctx: Context, row: dict, _next) -> list[dict]:
    start, end = _epoch_ms(row.get("start_time")), _epoch_ms(row.get("end_time"))
    if start is None:
        return []
    end = end if end and end > start else start + 59 * MIN
    score = _num(row.get("score"), 0) or 40.0
    lo, hi = _num(row.get("min"), score - 15), _num(row.get("max"), score + 15)
    rng = _rng("stress", row.get("datauuid"), start)
    out, t, cur = [], start, score
    while t < end:
        cur = _clip(0.7 * cur + 0.3 * score + rng.gauss(0, 6), max(1, lo), min(100, hi))
        s = int(round(cur))
        out.append({"start_time": t, "end_time": t + 59_000, "score": s, "score_min": max(1, s - 4),
                    "score_max": min(100, s + 4), "level": stress_level(s), "flag": 0})
        t += MIN
    return out


def spo2_bins(ctx: Context, row: dict, _next) -> list[dict]:
    start, end = _epoch_ms(row.get("start_time")), _epoch_ms(row.get("end_time"))
    if start is None:
        return []
    end = end if end and end > start else start + MIN
    avg = _num(row.get("spo2"), 96.0)
    lo = _num(row.get("min"), avg - 3)
    hi = _num(row.get("max"), min(100, avg + 2))
    rng = _rng("spo2", row.get("datauuid"), start)
    out, t = [], start
    while t < end:
        v = avg + rng.gauss(0, 1.0)
        if rng.random() < 0.01:
            v = lo
        v = int(round(_clip(v, lo, hi)))
        out.append({"spo2": v, "spo2_min": max(70, v - 1), "spo2_max": min(100, v + 1),
                    "start_time": t, "end_time": t + 59_000})
        t += MIN
    return out


def _day_bins(ctx: Context, day_ms: int, total: float, rng: random.Random) -> list[int]:
    """144 ten-minute step counts for the local day starting at ``day_ms`` (UTC ms of local midnight)."""
    known = [ctx.step_bins.get(day_ms + i * 10 * MIN, 0) for i in range(144)]
    if sum(known) > 0:
        return known
    weights = []
    for i in range(144):
        w = _HOUR_SHAPE[i // 6] * (0.2 + rng.random() * 1.6)
        if rng.random() < 0.55:
            w *= 0.05   # most 10-minute blocks at a desk have almost no steps
        weights.append(w)
    s = sum(weights) or 1.0
    return [int(total * w / s) for w in weights]


def _local_midnight_utc_ms(row: dict) -> int | None:
    """``day_time`` is documented as local midnight in epoch ms; some exports use UTC midnight.
    Either way, take the calendar date it names and return UTC ms of that local midnight."""
    v = _epoch_ms(row.get("day_time"))
    if v is None:
        return None
    d = datetime.fromtimestamp(v / 1000, tz=timezone.utc)
    if d.hour >= 12:            # local midnight east of UTC shows as the previous evening in UTC
        d = d + timedelta(days=1)
    local_midnight = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    return int(local_midnight.timestamp() * 1000) - 330 * MIN


def pedometer_bins(ctx: Context, row: dict, _next) -> list[dict]:
    day = _local_midnight_utc_ms(row)
    total = _num(row.get("step_count"), 0) or 0
    if day is None:
        return []
    rng = _rng("ped", row.get("datauuid"), day)
    run_share = (_num(row.get("run_step_count"), 0) or 0) / total if total else 0.0
    out = []
    for i, steps in enumerate(_day_bins(ctx, day, total, rng)):
        if steps <= 0:
            continue
        run = int(steps * run_share)
        out.append({"mStartTime": day + i * 10 * MIN, "mTimeUnit": 600000, "mStepCount": steps,
                    "mWalkStepCount": steps - run, "mRunStepCount": run,
                    "mDistance": round(steps * 0.74, 1), "mCalorie": round(steps * 0.04, 2),
                    "mSpeed": round(_clip(1.1 + rng.gauss(0, 0.15), 0.5, 3.0), 2),
                    "mTotalActiveTime": float(min(600000, steps * 520)), "mNowHealthyStep": 0})
    return out


def achievement(ctx: Context, row: dict, _next, state: dict) -> dict:
    total = int(_num(row.get("step_count"), 0) or 0)
    target = 6000
    met = total >= target
    state["streak"] = state.get("streak", 0) + 1 if met else 0
    if total > state.get("best", 0):
        state["best"], state["best_day"] = total, _epoch_ms(row.get("day_time")) or 0
    return {"mBestSteps": state.get("best", 0), "mBestStepsDate": state.get("best_day", 0),
            "mIsGoalAchieved": met, "mNDayStreak": state["streak"], "mTarget": target,
            "mTargetAchievedSteps": min(total, target), "mVersionCode": 1}


def activity_extra(ctx: Context, row: dict, _next, state: dict) -> dict:
    day = _local_midnight_utc_ms(row)
    total = _num(row.get("step_count"), 0) or 0
    rng = _rng("act", row.get("datauuid"), day)
    bins = _day_bins(ctx, day or 0, total, rng) if day is not None else [0] * 144
    hours = [sum(bins[h * 6:(h + 1) * 6]) for h in range(24)]
    target_moved = _num(row.get("move_hourly_count"))
    moved = [s >= 250 for s in hours]
    if target_moved is not None:    # keep consistent with the CSV's own count
        order = sorted(range(24), key=lambda h: -hours[h])
        moved = [h in order[:int(target_moved)] for h in range(24)]
    goal_met = total >= 6000
    state["streak"] = state.get("streak", 0) + 1 if goal_met else 0
    units = [{"distance": round(hours[h] * 0.74, 1), "dynamicActiveTime": min(3_600_000, hours[h] * 520),
              "exerciseCalorie": 0.0, "exerciseTime": 0, "floorCount": 0,
              "mCalorie": round(hours[h] * 0.04, 2), "mOthersTime": 0, "mRunTime": 0,
              "mStartTime": (day or 0) + h * 60 * MIN, "mTimeUnit": 3_600_000,
              "mWalkTime": min(3_600_000, hours[h] * 520), "runStep": 0, "walkStep": hours[h]}
             for h in range(24)]
    return {"hourlyDataList": [{"moveHourly": moved[h], "startTime": (day or 0) + h * 60 * MIN} for h in range(24)],
            "mAdaptiveGoal": 6000, "mIsGoalAchieved": goal_met, "mIsMostActiveAchieved": False,
            "mMostActiveMinutes": int(sum(1 for b in bins if b >= 800) * 10),
            "mStreakDayCount": state["streak"], "mUnitDataList": units, "version": 1}


def calories_extra(ctx: Context, row: dict, _next) -> dict:
    rng = _rng("cal", row.get("datauuid"), row.get("day_time"))
    steps = int(_clip(rng.gauss(6000, 2500), 500, 20000))
    return {"activityLevel": 2, "stepCount": steps,
            "activityList": [{"activeTime": steps * 520, "calorie": round(steps * 0.04, 1),
                              "distance": round(steps * 0.74, 1), "type": 1}]}


def live_data(ctx: Context, row: dict, _next) -> list[dict]:
    start, end = _epoch_ms(row.get("start_time")), _epoch_ms(row.get("end_time"))
    if start is None:
        return []
    end = end if end and end > start else start + 30 * MIN
    minutes = max(1, int((end - start) / MIN))
    dist = _num(row.get("distance"), 0) or 0
    cal = _num(row.get("calorie"), 0) or minutes * 5.0
    rng = _rng("live", row.get("datauuid"), start)
    out = []
    for i in range(minutes):
        out.append({"start_time": start + i * MIN, "calorie": round(cal / minutes, 2),
                    "distance": round(dist / minutes, 1),
                    "speed": round(max(0.0, dist / minutes / 60 + rng.gauss(0, 0.1)), 2),
                    "segment": 1})
    return out


def sensing_status(ctx: Context, row: dict, _next) -> dict:
    return {"sampling_rate": 1, "heart_rate": {"is_valid": True, "max_hr_auto": 192,
                                                "max_hr_custom": 0, "type": 0}}


def alert_bins(ctx: Context, row: dict, _next) -> list[dict]:
    start = _epoch_ms(row.get("start_time"))
    if start is None:
        return []
    hr = _num(row.get("heart_rate"), 125.0)
    rng = _rng("alert", row.get("datauuid"), start)
    return [{"start_time": start + i * MIN, "end_time": start + i * MIN + 59_000,
             "heart_rate": int(hr + rng.gauss(0, 3)), "heart_rate_min": int(hr - 5),
             "heart_rate_max": int(hr + 6)} for i in range(-5, 6)]


def floors_raw(ctx: Context, row: dict, _next) -> list[dict]:
    end = _epoch_ms(row.get("end_time")) or _epoch_ms(row.get("start_time"))
    floor = _num(row.get("floor"), 1.0)
    return [{"end_time": end, "floor": floor}] if end else []


def floors_day(ctx: Context, row: dict, _next) -> list[int]:
    total = int(_num(row.get("floor_count"), 0) or 0)
    rng = _rng("floors", row.get("datauuid"))
    hours = [0] * 24
    for _ in range(total):
        hours[rng.choice([8, 9, 10, 13, 14, 18, 19, 20])] += 1
    return hours


GENERATORS = {
    ("com.samsung.shealth.tracker.heart_rate", "binning_data"): (heart_rate_bins, False),
    ("com.samsung.shealth.stress", "binning_data"): (stress_bins, False),
    ("com.samsung.shealth.tracker.oxygen_saturation", "binning"): (spo2_bins, False),
    ("com.samsung.shealth.tracker.pedometer_day_summary", "binning_data"): (pedometer_bins, False),
    ("com.samsung.shealth.tracker.pedometer_day_summary", "achievement"): (achievement, True),
    ("com.samsung.shealth.activity.day_summary", "extra_data"): (activity_extra, True),
    ("com.samsung.shealth.calories_burned.details", "extra_data"): (calories_extra, False),
    ("com.samsung.shealth.exercise", "live_data"): (live_data, False),
    ("com.samsung.shealth.exercise", "sensing_status"): (sensing_status, False),
    ("com.samsung.shealth.alerted_heart_rate", "binning_data"): (alert_bins, False),
    ("com.samsung.health.floors_climbed", "raw_data"): (floors_raw, False),
    ("com.samsung.shealth.tracker.floors_day_summary", "binning_data"): (floors_day, False),
}


def fill(export_dir: str, only_linked: bool = True) -> dict[str, int]:
    """Write synthetic JSON files for every linked CSV row in ``export_dir``.

    ``only_linked``: write a file only where the CSV row names one (real exports). The sample
    export from ``generate.py`` names one on every row.
    """
    ctx = Context(export_dir)
    counts: dict[str, int] = {}
    for (data_type, col), (fn, stateful) in GENERATORS.items():
        rows = _rows(export_dir, data_type)
        if not rows:
            continue
        key_time = "day_time" if any("day_time" in r for r in rows[:5]) else "start_time"
        rows.sort(key=lambda r: _epoch_ms(r.get(key_time)) or 0)
        starts = [_epoch_ms(r.get("start_time")) for r in rows]
        state: dict = {}
        n = 0
        for i, row in enumerate(rows):
            name = row.get(col)
            if not name or not name.endswith(".json"):
                continue
            nxt = starts[i + 1] if i + 1 < len(starts) else None
            data = fn(ctx, row, nxt, state) if stateful else fn(ctx, row, nxt)
            if data in (None, [], {}):
                continue
            _write(export_dir, data_type, name, data)
            n += 1
        counts[f"{data_type.split('.')[-1]}/{col}"] = n
    os.makedirs(os.path.join(export_dir, "jsons"), exist_ok=True)
    with open(os.path.join(export_dir, "jsons", MARKER), "w", encoding="utf-8") as fh:
        fh.write("Generated by pulselake.synthetic.jsons. Not real readings.\n")
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--export", required=True, help="export folder that holds the CSV files")
    a = ap.parse_args()
    for k, v in fill(a.export).items():
        print(f"{k:<40} {v:>7} files")


if __name__ == "__main__":
    main()
