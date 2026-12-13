"""Copy phone habit ticks and check-ins into Obsidian daily notes (phone wins, D1/D12).

Only frontmatter keys the phone has an event for are changed; everything else in the note is left
byte-for-byte alone. Notes that don't exist yet are skipped (Templater creates them in Obsidian).
"""
from __future__ import annotations

import json
import re


def latest_state(lines: list[str]) -> dict[str, dict[str, object]]:
    """NDJSON event lines -> {local_date: {habit_id: bool, 'mood': int, 'energy': int}}.

    Latest event per (habit, day) wins, like gold_habits_daily; latest check-in per day wins.
    """
    best: dict[tuple[str, str], tuple[str, object]] = {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        day = e.get("local_date")
        if not isinstance(e, dict) or not day:
            continue
        if e.get("type") == "habit" and e.get("habit_id"):
            items = [(e["habit_id"], e.get("action", "tick") == "tick", e.get("ticked_at", ""))]
        elif e.get("type") == "checkin":
            items = [(k, e[k], e.get("at", "")) for k in ("mood", "energy")
                     if isinstance(e.get(k), int) and 1 <= e[k] <= 5]
        else:
            continue
        for key, val, at in items:
            old = best.get((day, key))
            if old is None or str(at) >= old[0]:
                best[(day, key)] = (str(at), val)
    out: dict[str, dict[str, object]] = {}
    for (day, key), (_, val) in best.items():
        out.setdefault(day, {})[key] = val
    return out


def set_frontmatter(text: str, values: dict[str, object]) -> str:
    """Set top-level scalar keys in a note's YAML frontmatter, editing only those lines."""
    m = re.match(r"---\r?\n(.*?\r?\n)---", text, re.S)
    if not m:
        return text
    nl = "\r\n" if "\r\n" in text[: m.end()] else "\n"
    block = m.group(1)
    for key, val in values.items():
        rendered = "true" if val is True else "false" if val is False else str(val)
        pat = re.compile(rf"^{re.escape(key)}:[^\r\n]*", re.M)  # no $: it does not match before \r
        if pat.search(block):
            block = pat.sub(lambda _: f"{key}: {rendered}", block, count=1)
        else:
            block += f"{key}: {rendered}{nl}"
    return text[: m.start(1)] + block + text[m.end(1):]
