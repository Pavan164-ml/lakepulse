"""Manual entries (weight typed into the app) in the same NDJSON format as the phone sync."""
from __future__ import annotations

import datetime as dt
import json
import uuid
from zoneinfo import ZoneInfo


def weight_line(kg: float, when_local: dt.datetime, tz: str = "Asia/Kolkata", body_fat_pct: float | None = None) -> str:
    if not 20 <= kg <= 300:
        raise ValueError("Weight should be between 20 and 300 kg")
    aware = when_local.replace(tzinfo=ZoneInfo(tz)) if when_local.tzinfo is None else when_local
    offset = aware.strftime("%z")
    rec = {"type": "Weight", "id": f"manual-{uuid.uuid4().hex[:12]}", "kg": round(float(kg), 2),
           "time": aware.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "zoneOffset": f"{offset[:3]}:{offset[3:]}", "origin": "pulselake.manual"}
    if body_fat_pct is not None:
        rec["bodyFatPct"] = round(float(body_fat_pct), 1)
    return json.dumps(rec)


def file_name(now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    return f"manual_{now:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.ndjson"
