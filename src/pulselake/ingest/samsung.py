"""Read a Samsung Health personal-data export.

Samsung Health (Settings > Download personal data) produces a folder of CSV files named like
``com.samsung.shealth.tracker.heart_rate.20261212093015.csv``. Each file usually has:

* line 1: metadata, e.g. ``com.samsung.shealth.tracker.heart_rate,6313005,10``
* line 2: a header whose names carry a prefix, e.g. ``com.samsung.health.heart_rate.start_time``
* data rows, sometimes with a trailing comma

Times are either ``2026-12-01 01:30:00.000`` strings in UTC or epoch milliseconds, with a
``time_offset`` column such as ``UTC+0530``. The layout has changed between app versions, so this
module keeps raw rows as string maps and leaves typing to the silver layer.
"""
from __future__ import annotations

import csv
import io
import os
import re
from dataclasses import dataclass
from typing import Iterator

# logical metric -> Samsung data types that carry it (newest names first).
# Tier A and B sources from the data catalogue (docs/data_catalogue.md). Types not listed here are
# never loaded, which is how the private ones (user_profile, social.*, photos, food_image) stay out.
SAMSUNG_TYPES: dict[str, list[str]] = {
    # heart
    "heart_rate": ["com.samsung.shealth.tracker.heart_rate", "com.samsung.health.heart_rate"],
    "hr_alert": ["com.samsung.shealth.alerted_heart_rate"],
    # sleep
    "sleep": ["com.samsung.shealth.sleep", "com.samsung.health.sleep"],
    "sleep_stage": ["com.samsung.health.sleep_stage", "com.samsung.shealth.sleep_stage"],
    "sleep_goal": ["com.samsung.shealth.sleep_goal"],
    "breathing": ["com.samsung.shealth.breathing"],
    # stress and mind
    "stress": ["com.samsung.shealth.stress"],
    "mood": ["com.samsung.shealth.mood"],
    "spo2": ["com.samsung.shealth.tracker.oxygen_saturation", "com.samsung.health.oxygen_saturation"],
    # activity
    "steps": ["com.samsung.shealth.tracker.pedometer_step_count"],
    "daily_activity": ["com.samsung.shealth.tracker.pedometer_day_summary",
                       "com.samsung.shealth.step_daily_trend"],
    "activity_summary": ["com.samsung.shealth.activity.day_summary"],
    "calories": ["com.samsung.shealth.calories_burned.details"],
    "floors": ["com.samsung.health.floors_climbed"],
    "floors_day": ["com.samsung.shealth.tracker.floors_day_summary"],
    # exercise
    "exercise": ["com.samsung.shealth.exercise", "com.samsung.health.exercise"],
    "exercise_weather": ["com.samsung.shealth.exercise.weather"],
    "badge": ["com.samsung.shealth.badge"],
    "best_record": ["com.samsung.shealth.best_records"],
    # body
    "weight": ["com.samsung.health.weight"],
    "height": ["com.samsung.health.height"],
    # nutrition and hydration
    "food_intake": ["com.samsung.health.food_intake"],
    "food_info": ["com.samsung.health.food_info"],
    "nutrition": ["com.samsung.health.nutrition"],
    "food_goal": ["com.samsung.shealth.food_goal"],
    "water": ["com.samsung.health.water_intake"],
}

# CSV columns whose value is the name of a JSON file holding that row's time series.
# The file lives at <export>/jsons/<data type>/<first character of the file name>/<file name>.
JSON_LINKS: dict[str, list[str]] = {
    "com.samsung.shealth.tracker.heart_rate": ["binning_data"],
    "com.samsung.shealth.stress": ["binning_data"],
    "com.samsung.shealth.tracker.oxygen_saturation": ["binning"],
    "com.samsung.shealth.tracker.pedometer_day_summary": ["binning_data", "achievement"],
    "com.samsung.shealth.activity.day_summary": ["extra_data"],
    "com.samsung.shealth.calories_burned.details": ["extra_data"],
    "com.samsung.shealth.exercise": ["live_data", "sensing_status"],
    "com.samsung.shealth.alerted_heart_rate": ["binning_data"],
    "com.samsung.health.floors_climbed": ["raw_data"],
    "com.samsung.shealth.tracker.floors_day_summary": ["binning_data"],
}

# Never stored, never shown (privacy rules in the data catalogue): GPS, device names, free text.
PRIVATE_COLUMNS = {"start_latitude", "start_longitude", "latitude", "longitude", "location_data",
                   "location_data_internal", "fixed_name", "comment", "image", "meal_image"}
# Free text the user writes in mood entries: local analysis only, so off unless switched on.
MOOD_FREE_TEXT = {"notes", "place", "company"}
# Profile fields inside calories_burned extra_data JSON: dropped before storing.
PRIVATE_JSON_KEYS = {"age", "gender", "height", "weight"}

TYPE_TO_METRIC = {t: metric for metric, types in SAMSUNG_TYPES.items() for t in types}

_FILE_RE = re.compile(r"^(?P<type>[a-z0-9_.]+?)\.(?P<stamp>\d{8,})\.csv$", re.IGNORECASE)


@dataclass
class SamsungFile:
    path: str
    data_type: str
    metric: str | None


def data_type_from_filename(filename: str) -> str | None:
    match = _FILE_RE.match(os.path.basename(filename))
    return match.group("type").lower() if match else None


def discover_files(export_dir: str) -> list[SamsungFile]:
    """All export CSVs under ``export_dir`` (recursively), with their data type."""
    found: list[SamsungFile] = []
    for root, dirs, files in os.walk(export_dir):
        dirs[:] = [d for d in dirs if d != "jsons"]  # JSON time series are read via their CSV row
        for name in sorted(files):
            data_type = data_type_from_filename(name)
            if data_type:
                found.append(SamsungFile(os.path.join(root, name), data_type, TYPE_TO_METRIC.get(data_type)))
    return found


def clean_column(name: str) -> str:
    """``com.samsung.health.heart_rate.start_time`` -> ``start_time``."""
    name = name.strip().strip('"')
    return name.rsplit(".", 1)[-1] if "." in name else name


def _is_metadata_line(first: list[str], second: list[str] | None) -> bool:
    if not first:
        return True
    looks_like_type = bool(re.match(r"^com\.samsung\.", first[0].strip()))
    return looks_like_type and len(first) <= 3 and (second is None or len(second) > len(first))


def parse_csv_text(text: str) -> list[dict[str, str]]:
    """Parse one export CSV into rows of ``{clean_column: value}``. Empty values are dropped."""
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        return []
    if _is_metadata_line(rows[0], rows[1] if len(rows) > 1 else None):
        rows = rows[1:]
    if not rows:
        return []
    header = [clean_column(h) for h in rows[0]]
    out: list[dict[str, str]] = []
    for raw in rows[1:]:
        record: dict[str, str] = {}
        for col, value in zip(header, raw):  # zip drops a trailing extra cell
            value = value.strip()
            if col and value != "" and col not in record:
                record[col] = value
        if record:
            out.append(record)
    return out


def read_file(path: str, keep_mood_text: bool = False) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        rows = parse_csv_text(fh.read())
    drop = PRIVATE_COLUMNS if keep_mood_text else PRIVATE_COLUMNS | MOOD_FREE_TEXT
    return [{k: v for k, v in r.items() if k not in drop} for r in rows]


def json_path(export_dir: str, data_type: str, file_name: str) -> str:
    """Where Samsung puts the JSON for a CSV link value."""
    return os.path.join(export_dir, "jsons", data_type, file_name[:1], file_name)


def is_synthetic_export(export_dir: str) -> bool:
    """Synthetic data generated by pulselake.synthetic carries a marker file, so it is never
    mistaken for real readings (silver and gold keep an ``is_synthetic`` flag)."""
    return os.path.exists(os.path.join(export_dir, "jsons", "_SYNTHETIC")) or \
        os.path.exists(os.path.join(export_dir, "_SYNTHETIC"))


def read_json_text(path: str) -> str | None:
    """The JSON file as text, with private profile keys removed. None if missing or broken."""
    import json

    try:
        with open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and PRIVATE_JSON_KEYS & data.keys():
        data = {k: v for k, v in data.items() if k not in PRIVATE_JSON_KEYS}
    return json.dumps(data, separators=(",", ":"))


def iter_records(export_dir: str, metrics: set[str] | None = None) -> Iterator[tuple[SamsungFile, dict]]:
    for f in discover_files(export_dir):
        if f.metric is None or (metrics and f.metric not in metrics):
            continue
        for row in read_file(f.path):
            yield f, row
