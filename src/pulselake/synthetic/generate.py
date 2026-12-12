"""Generate realistic sample data so the whole project runs without real health data.

It writes:

* a Samsung Health style export folder (metadata line, prefixed headers, UTC times + ``time_offset``)
* the JSON time series Samsung links from CSV rows (``jsons/...``), via ``pulselake.synthetic.jsons``,
  with a ``_SYNTHETIC`` marker so nothing generated here is ever mistaken for real readings
* daily Health Connect NDJSON files, in the format the PulseLake Android app uploads

Patterns are planted on purpose so the pattern miner has something to find:
weekday desk-sitting, more steps on weekends, better sleep after workout days, fewer steps after
late nights, higher stress after short sleep, stress peaks around weekday 11:00 and 16:00 calls,
calmer hours after breathing sessions and after-meal walks, faster heart-rate recovery as fitness
builds, and a couple of watch heart-rate alerts.

Usage::

    python -m pulselake.synthetic.generate --out data/sample --days 120
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
OFFSET_STR = "UTC+0530"
STAMP = "20261212070000"

SLEEP_STAGE_CODES = {"awake": 40001, "light": 40002, "deep": 40003, "rem": 40004}
HC_STAGE_CODES = {"awake": 1, "light": 4, "deep": 5, "rem": 6}
EXERCISES = [(1001, "walking", 4.5), (1002, "running", 10.0), (11007, "cycling", 7.0)]


def _fmt(dt_local: datetime) -> str:
    """Local aware datetime -> Samsung UTC string."""
    return dt_local.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.000")


def _uid(*parts) -> str:
    import hashlib
    h = hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def _link(uid: str, data_type: str, column: str) -> str:
    """JSON file name in the CSV link column, as Samsung writes it."""
    thing = data_type.rsplit(".", 1)[-1]
    if data_type.startswith("com.samsung.shealth.tracker.") or data_type.endswith(("exercise", "floors_climbed")):
        return f"{uid}.com.samsung.health.{thing}.{column}.json"
    return f"{uid}.{column}.json"


def _ms_of_day(hh: int, mm: int) -> int:
    return (hh * 60 + mm) * 60_000


def _iso(dt_local: datetime) -> str:
    return dt_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class DayPlan:
    day: date
    weekend: bool
    workout: tuple | None
    bedtime: datetime          # local bedtime that ends on this day's morning (night before)
    wake: datetime
    late_night_before: bool
    sleep_minutes: float


@dataclass
class Tables:
    rows: dict[str, list[dict]] = field(default_factory=dict)
    hc: dict[date, list[dict]] = field(default_factory=dict)

    def add(self, data_type: str, row: dict) -> None:
        self.rows.setdefault(data_type, []).append(row)

    def add_hc(self, day: date, rec: dict) -> None:
        self.hc.setdefault(day, []).append(rec)


def _plan_days(start: date, days: int, rng: random.Random) -> list[DayPlan]:
    plans: list[DayPlan] = []
    prev_workout = False
    for i in range(days):
        d = start + timedelta(days=i)
        weekend = d.weekday() >= 5
        # the night before d: weekends and pre-weekends run later
        late = rng.random() < (0.45 if d.weekday() in (5, 6) else 0.18)
        # hours relative to midnight that starts day d: 23:00 the night before is -1.0
        bed_offset = 0.75 + rng.gauss(0, 0.35) if late else -1.0 + rng.gauss(0, 0.45)
        bedtime = datetime.combine(d, time(0), IST) + timedelta(hours=bed_offset)
        base = 400 + rng.gauss(0, 35)          # minutes in bed
        if prev_workout:
            base += 35                          # planted: better sleep after workout days
        if late:
            base -= 30
        base = max(260, min(560, base))
        wake = bedtime + timedelta(minutes=base)
        workout = None
        if rng.random() < (0.55 if weekend else 0.38):
            code, name, kcal_min = rng.choice(EXERCISES)
            hour = rng.choice([7, 18, 19]) if not weekend else rng.choice([8, 9, 17])
            start_dt = datetime.combine(d, time(hour), IST) + timedelta(minutes=rng.randint(0, 40))
            duration = rng.randint(25, 60)
            workout = (code, name, kcal_min, start_dt, duration)
        plans.append(DayPlan(d, weekend, workout, bedtime, wake, late, base))
        prev_workout = workout is not None
    return plans


def _sleep_stages(start: datetime, end: datetime, rng: random.Random) -> list[tuple[str, datetime, datetime]]:
    stages: list[tuple[str, datetime, datetime]] = []
    t = start
    cycle = ["light", "deep", "light", "rem"]
    i = 0
    while t < end:
        stage = cycle[i % 4]
        if rng.random() < 0.08:
            stage = "awake"
        minutes = {"light": rng.randint(20, 45), "deep": rng.randint(10, 30),
                   "rem": rng.randint(10, 25), "awake": rng.randint(2, 8)}[stage]
        stop = min(end, t + timedelta(minutes=minutes))
        stages.append((stage, t, stop))
        t = stop
        i += 1
    return stages


def generate(days: int = 120, end: date | None = None, seed: int = 7, hc_days: int = 7) -> Tables:
    rng = random.Random(seed)
    end = end or (datetime.now(IST).date() - timedelta(days=1))
    start = end - timedelta(days=days - 1)
    plans = _plan_days(start, days, rng)
    t = Tables()
    hc_start = end - timedelta(days=hc_days - 1)
    weight = 74.0

    for p in plans:
        use_hc = p.day >= hc_start
        export_day = p.day < hc_start + timedelta(days=2)  # 2 days overlap tests de-duplication

        # ---- sleep ------------------------------------------------------
        sleep_id = f"sleep-{p.day.isoformat()}"
        stages = _sleep_stages(p.bedtime, p.wake, rng)
        awake = sum((e - s).total_seconds() / 60 for st, s, e in stages if st == "awake")
        efficiency = round(100 * (1 - awake / max(1.0, p.sleep_minutes)), 1)
        if export_day:
            t.add("com.samsung.shealth.sleep", {
                "start_time": _fmt(p.bedtime), "end_time": _fmt(p.wake), "time_offset": OFFSET_STR,
                "efficiency": efficiency, "sleep_score": int(min(100, 40 + p.sleep_minutes / 8)),
                "sleep_duration": int(p.sleep_minutes - awake),
                "total_rem_duration": int(sum((e - s).total_seconds() / 60 for st, s, e in stages if st == "rem")),
                "total_light_duration": int(sum((e - s).total_seconds() / 60 for st, s, e in stages if st == "light")),
                "sleep_cycle": max(1, int(p.sleep_minutes // 95)),
                "mental_recovery": int(max(5, min(95, 30 + p.sleep_minutes / 10 + rng.gauss(0, 8)))),
                "physical_recovery": int(max(5, min(95, 20 + p.sleep_minutes / 10 + rng.gauss(0, 8)))),
                "movement_awakening": int(max(0, rng.gauss(15, 6))),
                "deep_score": int(max(1, min(20, rng.gauss(12, 3)))),
                "rem_score": int(max(1, min(20, rng.gauss(12, 3)))),
                "latency_score": int(max(1, min(10, rng.gauss(7, 2)))),
                "wake_score": int(max(1, min(20, rng.gauss(12, 3)))),
                "total_sleep_time_score": int(max(1, min(35, p.sleep_minutes / 15))),
                "sleep_latency": int(max(2, rng.gauss(14, 6))) * 60_000,
                "goal_bed_time": _ms_of_day(23, 0), "goal_wake_up_time": _ms_of_day(6, 30),
                "datauuid": sleep_id})
            for st, s, e in stages:
                t.add("com.samsung.health.sleep_stage", {
                    "start_time": _fmt(s), "end_time": _fmt(e), "time_offset": OFFSET_STR,
                    "stage": SLEEP_STAGE_CODES[st], "sleep_id": sleep_id})
        if use_hc:
            t.add_hc(p.day, {"type": "SleepSession", "id": sleep_id, "start": _iso(p.bedtime),
                             "end": _iso(p.wake), "zoneOffset": "+05:30", "origin": "com.sec.android.app.shealth"})
            for st, s, e in stages:
                t.add_hc(p.day, {"type": "SleepStage", "sessionId": sleep_id, "start": _iso(s), "end": _iso(e),
                                 "stage": HC_STAGE_CODES[st], "zoneOffset": "+05:30"})

        # ---- SpO2 during sleep: one row per night, minute readings in the linked JSON --------
        night = [97 + rng.gauss(0, 1.0) for _ in range(12)]
        low = min(night) - (5 if rng.random() < 0.05 else 1)
        if export_day:
            uid = _uid("spo2", p.day)
            t.add("com.samsung.shealth.tracker.oxygen_saturation", {
                "start_time": _fmt(p.bedtime + timedelta(minutes=20)), "end_time": _fmt(p.wake),
                "time_offset": OFFSET_STR, "spo2": round(sum(night) / len(night)), "min": round(max(85, low)),
                "max": round(min(100, max(night) + 1)), "low_duration": 2 if low < 90 else 0,
                "heart_rate": rng.randint(52, 64), "datauuid": uid,
                "binning": _link(uid, "com.samsung.shealth.tracker.oxygen_saturation", "binning")})
        s_ = p.bedtime + timedelta(minutes=20)
        while use_hc and s_ < p.wake:
            t.add_hc(p.day, {"type": "OxygenSaturation", "id": f"spo2-{_iso(s_)}", "time": _iso(s_),
                             "percentage": round(min(100, 97 + rng.gauss(0, 1.2))), "zoneOffset": "+05:30"})
            s_ += timedelta(minutes=30)

        # ---- meals, after-meal walks and breathing (planted effects) -------------------
        meals = [(100001, 8, 30, 420), (100002, 13, 15, 650), (100003, 20, 30, 700)]
        walk_after = {m[0]: (m[0] != 100001 and rng.random() < 0.5) for m in meals}
        breathing_at = (datetime.combine(p.day, time(16, 30), IST)
                        if (not p.weekend and rng.random() < 0.4) else None)
        logging_day = p.day >= end - timedelta(days=29)   # food/water/mood logging is recent
        if export_day and logging_day:
            for code, hh, mm, kcal in meals:
                mt = datetime.combine(p.day, time(hh, mm), IST) + timedelta(minutes=rng.randint(-20, 20))
                fid = f"food-{code}"
                cal = round(kcal * (0.8 + rng.random() * 0.4))
                t.add("com.samsung.health.food_intake", {
                    "start_time": _fmt(mt), "time_offset": OFFSET_STR, "meal_type": code,
                    "name": {100001: "Oats and banana", 100002: "Rice, dal and curd",
                             100003: "Chapati and paneer"}[code], "amount": 1, "unit": 120001,
                    "calorie": cal, "food_info_id": fid, "datauuid": _uid("meal", p.day, code)})
                t.add("com.samsung.health.nutrition", {
                    "start_time": _fmt(mt), "time_offset": OFFSET_STR, "meal_type": code, "title": "meal",
                    "calorie": cal, "protein": round(cal * 0.045, 1), "carbohydrate": round(cal * 0.13, 1),
                    "total_fat": round(cal * 0.03, 1), "sugar": round(cal * 0.02, 1),
                    "sodium": round(cal * 1.1), "dietary_fiber": round(cal * 0.01, 1),
                    "caffeine": 80 if code == 100001 else (60 if rng.random() < 0.3 else 0),
                    "datauuid": _uid("nut", p.day, code)})
            for k in range(rng.randint(4, 9)):
                wt_ = datetime.combine(p.day, time(8), IST) + timedelta(minutes=95 * k)
                t.add("com.samsung.health.water_intake", {
                    "start_time": _fmt(wt_), "time_offset": OFFSET_STR, "amount": 250, "unit_amount": 250,
                    "datauuid": _uid("water", p.day, k)})
            if p.day.toordinal() % 2 == 0:
                mood = 4 if (p.sleep_minutes >= 420 and p.weekend) else 2 if p.sleep_minutes < 380 else 3
                t.add("com.samsung.shealth.mood", {
                    "start_time": _fmt(datetime.combine(p.day, time(21, 30), IST)), "time_offset": OFFSET_STR,
                    "mood_type": mood, "emotions": "1, 4" if mood >= 3 else "7, 12",
                    "factors": "2, 5" if mood >= 3 else "11, 3", "datauuid": _uid("mood", p.day)})
        if export_day and breathing_at:
            t.add("com.samsung.shealth.breathing", {
                "start_time": _fmt(breathing_at), "end_time": _fmt(breathing_at + timedelta(minutes=3)),
                "time_offset": OFFSET_STR, "duration": 180, "cycle": 15, "inhale_duration": 4000,
                "exhale_duration": 6000, "datauuid": _uid("breath", p.day)})

        # ---- steps in 10-minute bins + heart rate + stress -------------
        late_penalty = 0.85 if p.late_night_before else 1.0
        day_steps = 0
        day_distance = 0.0
        active_ms = 0
        day0 = datetime.combine(p.day, time(0), IST)
        short_sleep = p.sleep_minutes < 390
        day_bins: list[int] = []
        for b in range(144):
            bin_start = day0 + timedelta(minutes=10 * b)
            hour = bin_start.hour + bin_start.minute / 60
            asleep = p.bedtime <= bin_start < p.wake
            if asleep or hour < 6.5 or hour >= 23.5:
                steps = 0
            elif not p.weekend and (10 <= hour < 13 or 14 <= hour < 18):
                steps = rng.choice([0, 0, 0, 15, 40, 120]) if rng.random() < 0.95 else rng.randint(150, 600)
            else:
                burst = 0.22 if p.weekend else 0.18
                steps = rng.randint(150, 500) if rng.random() < burst else rng.randint(0, 40)
            for code, hh, mm, _k in meals:
                walk0 = datetime.combine(p.day, time(hh, mm), IST) + timedelta(minutes=20)
                if walk_after[code] and walk0 <= bin_start < walk0 + timedelta(minutes=20):
                    steps = 900 + rng.randint(-120, 120)
            in_workout = False
            if p.workout:
                _, name, _, ws, dur = p.workout
                if ws <= bin_start < ws + timedelta(minutes=dur):
                    in_workout = True
                    steps = {"walking": 1100, "running": 1600, "cycling": 120}[name] + rng.randint(-100, 100)
            steps = int(steps * late_penalty)
            day_bins.append(steps)
            if steps:
                dist = steps * 0.75
                day_steps += steps
                day_distance += dist
                if steps > 300:
                    active_ms += 10 * 60 * 1000
                if export_day:
                    t.add("com.samsung.shealth.tracker.pedometer_step_count", {
                        "start_time": _fmt(bin_start), "end_time": _fmt(bin_start + timedelta(minutes=10)),
                        "time_offset": OFFSET_STR, "count": steps, "distance": round(dist, 1),
                        "calorie": round(steps * 0.04, 2)})
                if use_hc:
                    t.add_hc(p.day, {"type": "Steps", "id": f"steps-{_iso(bin_start)}", "start": _iso(bin_start),
                                     "end": _iso(bin_start + timedelta(minutes=10)), "count": steps,
                                     "zoneOffset": "+05:30"})
            # heart rate every 10 minutes
            resting = 61 + (3 if short_sleep else 0)
            bpm = resting - 4 if asleep else resting + 12 + steps / 40
            if in_workout:
                bpm = 128 + rng.gauss(0, 10)
            bpm = int(max(45, bpm + rng.gauss(0, 4)))
            if export_day:
                uid = _uid("hr", bin_start.isoformat())
                t.add("com.samsung.shealth.tracker.heart_rate", {
                    "start_time": _fmt(bin_start), "end_time": _fmt(bin_start), "time_offset": OFFSET_STR,
                    "heart_rate": bpm, "min": bpm - 2, "max": bpm + 3, "datauuid": uid,
                    "binning_data": _link(uid, "com.samsung.shealth.tracker.heart_rate", "binning_data")})
            if use_hc:
                t.add_hc(p.day, {"type": "HeartRate", "id": f"hr-{_iso(bin_start)}", "time": _iso(bin_start),
                                 "bpm": bpm, "zoneOffset": "+05:30"})
            # stress: one row per waking hour (Samsung only; not shared to Health Connect)
            if b % 6 == 0 and not asleep and 7 <= hour < 23 and export_day:
                stress = 32 + (10 if not p.weekend else 0) + (15 if short_sleep else 0) + rng.gauss(0, 8)
                if not p.weekend and int(hour) in (11, 16):
                    stress += 18                       # planted: weekday call hours
                if breathing_at and breathing_at <= bin_start < breathing_at + timedelta(hours=1, minutes=30):
                    stress -= 15                       # planted: calmer after breathing
                for code, hh, _mm, _k in meals:
                    if walk_after[code] and int(hour) == hh + 1:
                        stress -= 8                    # planted: calmer after an after-meal walk
                sc = int(max(5, min(100, stress)))
                uid = _uid("stress", bin_start.isoformat())
                t.add("com.samsung.shealth.stress", {
                    "start_time": _fmt(bin_start), "end_time": _fmt(bin_start + timedelta(minutes=59)),
                    "time_offset": OFFSET_STR, "score": sc, "min": max(1, sc - 12), "max": min(100, sc + 14),
                    "datauuid": uid,
                    "binning_data": _link(uid, "com.samsung.shealth.stress", "binning_data")})
            # a rare watch alert: high heart rate while resting
            if export_day and b == 90 and p.day.toordinal() % 23 == 0:
                uid = _uid("alert", p.day)
                t.add("com.samsung.shealth.alerted_heart_rate", {
                    "start_time": _fmt(bin_start), "end_time": _fmt(bin_start + timedelta(minutes=10)),
                    "time_offset": OFFSET_STR, "threshold": 120, "heart_rate": 126, "min": 118, "max": 133,
                    "source": 0, "datauuid": uid,
                    "binning_data": _link(uid, "com.samsung.shealth.alerted_heart_rate", "binning_data")})

        if export_day:
            midnight_utc = datetime.combine(p.day, time(0), timezone.utc)
            day_ms = int(midnight_utc.timestamp() * 1000)
            uid = _uid("ped", p.day)
            run = int(day_steps * (0.15 if p.workout and p.workout[1] == "running" else 0.02))
            t.add("com.samsung.shealth.tracker.pedometer_day_summary", {
                "day_time": day_ms, "step_count": day_steps, "walk_step_count": day_steps - run,
                "run_step_count": run, "distance": round(day_distance, 1),
                "calorie": round(day_steps * 0.04, 1), "active_time": active_ms,
                "gait_speed_avg": round(1.25 + rng.gauss(0, 0.05) + 0.0005 * (p.day - start).days, 2),
                "gait_cadence_avg": round(104 + rng.gauss(0, 3), 1),
                "gait_step_length_avg": round(0.72 + rng.gauss(0, 0.02), 3),
                "datauuid": uid,
                "binning_data": _link(uid, "com.samsung.shealth.tracker.pedometer_day_summary", "binning_data"),
                "achievement": _link(uid, "com.samsung.shealth.tracker.pedometer_day_summary", "achievement")})
            moved_hours = len({k // 6 for k, v in enumerate(day_bins) if v > 0 and v >= 40})
            uid = _uid("act", p.day)
            t.add("com.samsung.shealth.activity.day_summary", {
                "day_time": day_ms, "step_count": day_steps, "active_time": active_ms,
                "walk_time": active_ms, "run_time": 0, "distance": round(day_distance, 1),
                "calorie": round(day_steps * 0.04, 1), "move_hourly_count": moved_hours,
                "longest_idle_time": _longest_idle_ms(day_bins), "longest_active_time": 20 * 60_000,
                "score": int(min(100, day_steps / 100)), "exercise_time": (p.workout[4] * 60_000 if p.workout else 0),
                "datauuid": uid,
                "extra_data": _link(uid, "com.samsung.shealth.activity.day_summary", "extra_data")})
            uid = _uid("cal", p.day)
            ex_cal = round(p.workout[2] * p.workout[4], 1) if p.workout else 0
            t.add("com.samsung.shealth.calories_burned.details", {
                "day_time": day_ms, "rest_calorie": 1650, "active_calorie": round(day_steps * 0.04 + ex_cal, 1),
                "tef_calorie": 0, "exercise_calories": ex_cal, "active_calories_goal": 500,
                "datauuid": uid,
                "extra_data": _link(uid, "com.samsung.shealth.calories_burned.details", "extra_data")})
            floors = rng.randint(2, 14)
            uid = _uid("floorsday", p.day)
            t.add("com.samsung.shealth.tracker.floors_day_summary", {
                "day_time": day_ms, "floor_count": floors, "datauuid": uid,
                "binning_data": _link(uid, "com.samsung.shealth.tracker.floors_day_summary", "binning_data")})
            for k in range(min(3, floors // 3)):
                ft = datetime.combine(p.day, time(9 + 4 * k), IST)
                uid = _uid("floor", p.day, k)
                t.add("com.samsung.health.floors_climbed", {
                    "start_time": _fmt(ft), "end_time": _fmt(ft + timedelta(minutes=1)),
                    "time_offset": OFFSET_STR, "floor": 3, "datauuid": uid,
                    "raw_data": _link(uid, "com.samsung.health.floors_climbed", "raw_data")})

        # ---- workouts ---------------------------------------------------
        if p.workout:
            code, name, kcal_min, ws, dur = p.workout
            we = ws + timedelta(minutes=dur)
            cal = round(kcal_min * dur, 1)
            dist = {"walking": 85, "running": 170, "cycling": 350}[name] * dur
            if export_day:
                uid = _uid("ex", p.day)
                speed = dist / (dur * 60)
                t.add("com.samsung.shealth.exercise", {
                    "start_time": _fmt(ws), "end_time": _fmt(we), "time_offset": OFFSET_STR,
                    "exercise_type": code, "duration": dur * 60 * 1000, "calorie": cal, "title": name.title(),
                    "mean_heart_rate": rng.randint(115, 140), "max_heart_rate": rng.randint(145, 172),
                    "min_heart_rate": rng.randint(80, 95), "mean_speed": round(speed, 2),
                    "max_speed": round(speed * 1.3, 2),
                    "mean_cadence": {"walking": 110, "running": 165, "cycling": 80}[name],
                    "vo2_max": round(41 + 0.02 * (p.day - start).days + rng.gauss(0, 0.4), 1) if name == "running" else "",
                    "distance": dist, "datauuid": uid,
                    "live_data": _link(uid, "com.samsung.shealth.exercise", "live_data"),
                    "sensing_status": _link(uid, "com.samsung.shealth.exercise", "sensing_status")})
                if rng.random() < 0.5:
                    t.add("com.samsung.shealth.exercise.weather", {
                        "start_time": _fmt(ws), "time_offset": OFFSET_STR, "exercise_id": uid,
                        "temperature": round(24 + rng.gauss(0, 3)), "humidity": round(60 + rng.gauss(0, 12)),
                        "uv_index": rng.randint(0, 9), "wind_speed": round(abs(rng.gauss(3, 1.5)), 1),
                        "phrase": rng.choice(["Clear", "Cloudy", "Sunny", "Haze"]),
                        "datauuid": _uid("weather", p.day)})
            if use_hc:
                t.add_hc(p.day, {"type": "ExerciseSession", "id": f"ex-{p.day.isoformat()}", "start": _iso(ws),
                                 "end": _iso(we), "exerciseType": {"walking": 79, "running": 56, "cycling": 8}[name],
                                 "title": name, "calories": cal, "distanceM": dist, "zoneOffset": "+05:30"})

        # ---- weight every second day -----------------------------------
        if p.day.toordinal() % 2 == 0:
            weight += rng.gauss(-0.03, 0.25)
            wt = datetime.combine(p.day, time(7, 15), IST)
            if export_day:
                t.add("com.samsung.health.weight", {
                    "start_time": _fmt(wt), "time_offset": OFFSET_STR, "weight": round(weight, 1),
                    "height": 175.0, "body_fat": round(19 + rng.gauss(0, 0.6), 1),
                    "skeletal_muscle_mass": round(weight * 0.43, 1), "muscle_mass": round(weight * 0.75, 1),
                    "basal_metabolic_rate": round(1500 + (weight - 70) * 14),
                    "total_body_water": round(weight * 0.58, 1), "datauuid": _uid("w", p.day)})
            if use_hc:
                t.add_hc(p.day, {"type": "Weight", "id": f"w-{p.day.isoformat()}", "time": _iso(wt),
                                 "kg": round(weight, 1), "zoneOffset": "+05:30"})
    t.add("com.samsung.shealth.sleep_goal", {"bed_time": _ms_of_day(23, 0), "wake_up_time": _ms_of_day(6, 30),
                                             "set_time": _fmt(datetime.combine(start, time(9), IST)),
                                             "datauuid": _uid("sleepgoal")})
    t.add("com.samsung.shealth.food_goal", {"goal_type": 0, "goal_value": 2100,
                                            "set_time": _fmt(datetime.combine(start, time(9), IST)),
                                            "time_offset": OFFSET_STR, "datauuid": _uid("foodgoal")})
    t.add("com.samsung.health.food_info", {"name": "Rice, dal and curd", "calorie": 650, "protein": 22,
                                           "carbohydrate": 95, "total_fat": 18, "datauuid": "food-100002"})
    t.add("com.samsung.shealth.best_records", {"type": 0, "value": 15000,
                                               "date": int(datetime.combine(start, time(0), timezone.utc).timestamp() * 1000),
                                               "datauuid": _uid("best")})
    t.add("com.samsung.shealth.badge", {"key": "step_challenge_10k_daily", "number_of_streak": 3,
                                        "start_time": _fmt(datetime.combine(end, time(20), IST)),
                                        "time_offset": OFFSET_STR, "datauuid": _uid("badge")})
    return t


def _longest_idle_ms(bins: list[int]) -> int:
    """Longest run of 10-minute blocks with no steps between 08:00 and 22:00, in ms."""
    best = cur = 0
    for i, v in enumerate(bins):
        if 48 <= i < 132 and v == 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best * 10 * 60_000


def _prefix_for(data_type: str) -> str:
    """Samsung writes most headers as com.samsung.health.<thing>.<column>."""
    thing = data_type.rsplit(".", 1)[-1]
    return f"com.samsung.health.{thing}."


def write_samsung_export(tables: Tables, out_dir: str) -> list[str]:
    export_dir = os.path.join(out_dir, f"samsunghealth_sample_{STAMP}")
    os.makedirs(export_dir, exist_ok=True)
    paths = []
    for data_type, rows in tables.rows.items():
        cols: list[str] = []
        for r in rows:
            for c in r:
                if c not in cols:
                    cols.append(c)
        prefix = _prefix_for(data_type)
        # summary tables use bare column names in real exports
        bare = data_type.endswith(("day_summary", "step_daily_trend"))
        path = os.path.join(export_dir, f"{data_type}.{STAMP}.csv")
        with open(path, "w", newline="", encoding="utf-8") as fh:
            fh.write(f"{data_type},6313005,1\n")
            w = csv.writer(fh)
            w.writerow([c if bare else prefix + c for c in cols] + [""])  # Samsung adds a trailing comma
            for r in rows:
                w.writerow([r.get(c, "") for c in cols] + [""])
        paths.append(path)
    return paths


def write_health_connect(tables: Tables, out_dir: str) -> list[str]:
    paths = []
    for day, recs in sorted(tables.hc.items()):
        folder = os.path.join(out_dir, day.isoformat())
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"healthconnect_{day.isoformat()}.ndjson")
        with open(path, "w", encoding="utf-8") as fh:
            for r in recs:
                fh.write(json.dumps(r) + "\n")
        paths.append(path)
    return paths


def write_all(out: str, days: int = 120, end: date | None = None, seed: int = 7, hc_days: int = 7) -> dict:
    tables = generate(days=days, end=end, seed=seed, hc_days=hc_days)
    samsung = write_samsung_export(tables, os.path.join(out, "samsung_export"))
    hc = write_health_connect(tables, os.path.join(out, "health_connect"))
    from pulselake.synthetic import jsons

    export_dir = os.path.dirname(samsung[0])
    json_counts = jsons.fill(export_dir)
    return {"samsung_files": samsung, "health_connect_files": hc, "json_files": json_counts}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="data/sample")
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--hc-days", type=int, default=7)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--end", default=None, help="last day, YYYY-MM-DD (default: yesterday)")
    a = ap.parse_args()
    end = date.fromisoformat(a.end) if a.end else None
    result = write_all(a.out, a.days, end, a.seed, a.hc_days)
    print(f"wrote {len(result['samsung_files'])} export files, "
          f"{sum(result['json_files'].values())} synthetic JSON files and "
          f"{len(result['health_connect_files'])} Health Connect files to {a.out}")


if __name__ == "__main__":
    main()
