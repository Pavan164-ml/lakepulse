"""Deterministic 'what to focus on' cards for the app home page. No LLM call, so it is instant and free."""
from __future__ import annotations

import datetime as dt


def focus_cards(sql, cfg, today: dt.date, limit: int = 4) -> list[dict]:
    """Today's top nudges, recent flags (most severe first) and the strongest active patterns, as short
    cards. Anything built on generated test data is left out."""
    cards: list[dict] = []
    try:
        nudges = sql.query(f"SELECT time_hint, message, reason FROM {cfg.table('gold_nudges')} "
                           "WHERE NOT coalesce(is_synthetic, false) ORDER BY priority, time_hint LIMIT 2")
    except Exception:
        nudges = []
    for n in nudges:
        cards.append({"kind": "nudge", "title": n["message"], "detail": n["reason"],
                      "badge": n["time_hint"] or "today"})
    sev = {"medium": 0, "low": 1, "info": 2}
    try:
        flags = sql.query(
            f"SELECT local_date, flag, severity, message, suggestion FROM {cfg.table('gold_health_flags')} "
            "WHERE local_date BETWEEN :s AND :e AND NOT coalesce(is_synthetic, false)", {"s": today - dt.timedelta(days=6), "e": today})
    except Exception:
        flags = []
    seen = set()
    for f in sorted(flags, key=lambda f: (sev.get(f["severity"], 3), str(f["local_date"])), reverse=False):
        if f["flag"] in seen:
            continue
        seen.add(f["flag"])
        count = sum(1 for x in flags if x["flag"] == f["flag"])
        cards.append({"kind": "flag", "title": f["message"], "detail": f["suggestion"],
                      "badge": f"{count} of the last 7 days" if count > 1 else str(f["local_date"])})
    try:
        pats = sql.query(f"SELECT statement, suggestion, times_confirmed FROM {cfg.table('gold_patterns')} "
                         "WHERE active AND category <> 'goals' AND NOT coalesce(uses_synthetic, false) ORDER BY times_confirmed DESC, samples DESC LIMIT 3")
    except Exception:
        pats = []
    for p in pats:
        cards.append({"kind": "pattern", "title": p["statement"], "detail": p["suggestion"],
                      "badge": f"seen {p['times_confirmed']}x"})
    return cards[:limit]
