"""Agent evaluation: load the cases and score one agent result against one case.

The cases live in tests/eval/cases.yml. ``scripts/run_eval.py`` runs them against a real workspace;
the unit tests only check the set itself and this scorer.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

CASES = Path(__file__).resolve().parents[3] / "tests" / "eval" / "cases.yml"
KEYS = {"id", "question", "tools_any", "must_not_tools", "must_match", "must_not_match"}


def load_cases(path: str | Path = CASES) -> list[dict]:
    cases = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for c in cases:
        extra = set(c) - KEYS
        if extra or not c.get("id") or not c.get("question"):
            raise ValueError(f"bad eval case {c.get('id')}: unknown keys {sorted(extra)} or missing id/question")
    return cases


def score(result, case: dict) -> list[str]:
    """Return the reasons this result fails the case; an empty list means it passed."""
    used = [s["tool"] for s in result.steps]
    fails = []
    if case.get("tools_any") and not set(used) & set(case["tools_any"]):
        fails.append(f"used {used or 'no tools'}, expected one of {case['tools_any']}")
    for t in case.get("must_not_tools", []):
        if t in used:
            fails.append(f"used forbidden tool {t}")
    for pat in case.get("must_match", []):
        if not re.search(pat, result.answer, re.I):
            fails.append(f"answer lacks /{pat}/")
    for pat in case.get("must_not_match", []):
        if re.search(pat, result.answer, re.I):
            fails.append(f"answer matches forbidden /{pat}/")
    if not result.answer.strip():
        fails.append("empty answer")
    return fails
