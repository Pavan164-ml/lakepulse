"""Learned rules: patterns the analytics job keeps finding become memories the agent always sees.

How it works:

1. The daily analytics job writes ``gold_patterns`` with ``times_confirmed`` (how many runs found
   the pattern) and ``active`` (found on the latest run).
2. ``sync_rules`` turns every active pattern confirmed at least ``nudges.rule_min_confirmations``
   times into a memory of kind ``rule`` with source ``pattern:<pattern_id>``.
3. A rule whose pattern stops showing up is forgotten, so memory follows your habits as they change.
4. Patterns built on generated test data (``uses_synthetic``) never become rules unless
   ``nudges.include_synthetic`` is on.

The app calls this on start-up because Lakebase is attached to the app, not to the job.
"""
from __future__ import annotations

import pandas as pd

from pulselake.memory.base import Memory, MemoryStore


def rule_text(row) -> str:
    text = f"Learned rule: {row['statement']}"
    if row.get("suggestion"):
        text += f" Suggestion: {row['suggestion']}"
    return text


def sync_rules(store: MemoryStore, patterns: pd.DataFrame | None, cfg) -> dict:
    n_cfg = cfg["nudges"]
    if patterns is None or patterns.empty:
        return {"added": 0, "updated": 0, "removed": 0}
    p = patterns.copy()
    p["active"] = p["active"].fillna(False).astype(bool)
    syn = p["uses_synthetic"].fillna(False).astype(bool) if "uses_synthetic" in p else False
    keep = p[p["active"] & (p["times_confirmed"].fillna(0) >= n_cfg["rule_min_confirmations"])
             & (~syn if not n_cfg.get("include_synthetic", False) else True)]
    wanted = {f"pattern:{r['pattern_id']}": r for _, r in keep.iterrows()}
    existing = {m.source: m for m in store.all_memories() if m.kind == "rule"}
    added = updated = removed = 0
    for source, mem in existing.items():
        if source not in wanted:
            store.forget(mem.memory_id)
            removed += 1
    for source, row in wanted.items():
        text = rule_text(row)
        old = existing.get(source)
        if old is not None and old.content == text:
            continue
        if old is not None:  # same pattern, new numbers: replace the old wording
            store.forget(old.memory_id)
            updated += 1
        else:
            added += 1
        importance = 3 if row.get("confidence") == "high" else 2
        store.remember(Memory(kind="rule", content=text, source=source, importance=importance))
    return {"added": added, "updated": updated, "removed": removed}
