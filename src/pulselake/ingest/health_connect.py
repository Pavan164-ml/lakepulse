"""Read the daily NDJSON files the PulseLake Android app uploads from Health Connect.

One JSON object per line. The app flattens Health Connect records so every line is one
measurement. Shared fields:

``type``      Steps | HeartRate | SleepSession | SleepStage | OxygenSaturation |
              ExerciseSession | Weight | Height | RestingHeartRate | TotalCalories
``id``        Health Connect record id (plus a sample index for heart-rate samples)
``start`` / ``end`` or ``time``   ISO-8601 instants in UTC, e.g. ``2026-12-11T06:00:00Z``
``zoneOffset``                    e.g. ``+05:30`` (may be missing)
``origin``                        the app that wrote the record, e.g. ``com.sec.android.app.shealth``

Type-specific fields: ``count`` (Steps), ``bpm`` (HeartRate, RestingHeartRate),
``stage`` (SleepStage, Health Connect stage code), ``sessionId`` (SleepStage),
``percentage`` (OxygenSaturation), ``exerciseType``/``title``/``calories``/``distanceM``
(ExerciseSession), ``kg`` (Weight), ``meters`` (Height), ``kcal`` (TotalCalories).

The same format is used for weight typed into the PulseLake app (``origin: "pulselake.manual"``).
"""
from __future__ import annotations

import json
import os
from typing import Iterator

HC_TYPES = {"Steps", "HeartRate", "SleepSession", "SleepStage", "OxygenSaturation", "ExerciseSession",
            "Weight", "Height", "RestingHeartRate", "TotalCalories"}

# Health Connect SleepSessionRecord stage codes -> PulseLake stage names
HC_SLEEP_STAGES = {0: "unknown", 1: "awake", 2: "light", 3: "awake", 4: "light", 5: "deep", 6: "rem", 7: "awake"}


def discover_files(root: str) -> list[str]:
    paths: list[str] = []
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if name.endswith((".json", ".ndjson", ".jsonl")):
                paths.append(os.path.join(dirpath, name))
    return paths


def parse_lines(text: str) -> list[dict]:
    """Parse NDJSON text. Bad lines are skipped, unknown types are kept for the bronze record."""
    out: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("type"):
            out.append(obj)
    return out


def read_file(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return parse_lines(fh.read())


def iter_records(root: str) -> Iterator[tuple[str, dict]]:
    for path in discover_files(root):
        for rec in read_file(path):
            yield path, rec
