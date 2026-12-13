"""Generated habit ticks and evening check-ins in the phone app's NDJSON format (data contract in ROADMAP
Phase 1). Habit names here are generic examples; the real list lives in the volume, never in this repo.
Every event carries ``"synthetic": true`` so it is never shown as real."""
from __future__ import annotations

import json
import os
import random
import uuid
from datetime import date, timedelta

EXAMPLE_HABITS = ["in_bed_by_11", "walk_after_dinner", "no_screens_after_10", "water_3l", "stretch"]


def generate(out_dir: str, days: int = 120, end: date | None = None, seed: int = 7) -> list[str]:
    """Write one file per day under ``out_dir/<date>/``; returns the paths."""
    rng, end = random.Random(seed), end or date.today() - timedelta(days=1)
    paths = []
    for i in range(days):
        day = end - timedelta(days=days - 1 - i)
        lines = []
        for habit in EXAMPLE_HABITS:
            if rng.random() < 0.6:
                lines.append({"type": "habit", "event_id": str(uuid.UUID(int=rng.getrandbits(128))), "habit_id": habit,
                              "local_date": day.isoformat(), "value": 1, "action": "tick", "synthetic": True,
                              "ticked_at": f"{day.isoformat()}T21:{rng.randint(0, 59):02d}:00+05:30"})
        lines.append({"type": "checkin", "event_id": str(uuid.UUID(int=rng.getrandbits(128))), "local_date": day.isoformat(),
                      "mood": rng.randint(2, 5), "energy": rng.randint(1, 5), "tags": [], "synthetic": True,
                      "at": f"{day.isoformat()}T23:00:00+05:30"})
        folder = os.path.join(out_dir, day.isoformat())
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"synthetic-{day:%Y%m%d}.ndjson")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
        paths.append(path)
    return paths
