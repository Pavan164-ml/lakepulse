"""Forget my data (Q3): build the DELETE statements that remove a date range and/or a data type from
bronze, silver, gold and the agent memory tables. Pure functions; ``scripts/forget.py`` runs them.

Limits: bronze JSON rows have no date, so they can only be removed by data type (``metric``). Raw files in
the volume are not touched; delete them yourself (the script prints the reminder).
"""
from __future__ import annotations

DATE_COLUMNS = ("local_date", "week_start", "for_date")
# bronze tables keep rows as a map or a payload; these expressions give each row's date
BRONZE_DATE = {
    "bronze_samsung": "to_date(coalesce(record['start_time'], record['day_time'], record['create_time']))",
    "bronze_health_connect": "to_date(coalesce(get_json_object(payload, '$.start'), get_json_object(payload, '$.time')))",
}
BRONZE_METRIC = {"bronze_samsung": "metric", "bronze_samsung_json": "metric"}
MEMORY_DATE = {"agent_conversations": "to_date(created_at)", "agent_memory_events": "to_date(created_at)"}


def conditions(table: str, columns: set[str], start: str | None, end: str | None, metric: str | None) -> list[str] | None:
    """WHERE parts for one table, or None when this request can't be applied to it (it is skipped)."""
    where: list[str] = []
    if start or end:
        expr = BRONZE_DATE.get(table) or MEMORY_DATE.get(table) or next((c for c in DATE_COLUMNS if c in columns), None)
        if table == "bronze_samsung_json" or not expr:
            return None
        if start:
            where.append(f"{expr} >= DATE'{start}'")
        if end:
            where.append(f"{expr} <= DATE'{end}'")
    if metric:
        col = BRONZE_METRIC.get(table)
        if not col and not (start or end):
            return None
        if col:
            where.append(f"{col} = '{metric}'")
    return where or None


def statements(tables: dict[str, set[str]], cfg, start=None, end=None, metric=None) -> list[tuple[str, str, str]]:
    """(table, count_sql, delete_sql) for every table the request applies to."""
    for v in (start, end):
        if v:
            __import__("datetime").date.fromisoformat(v)  # rejects anything that isn't YYYY-MM-DD
    if metric is not None and not metric.replace("_", "").isalnum():
        raise ValueError("metric must be letters, digits and underscores")
    out = []
    for name, cols in sorted(tables.items()):
        w = conditions(name, cols, start, end, metric)
        if w:
            full = cfg.table(name)
            clause = " AND ".join(w)
            out.append((name, f"SELECT count(*) AS n FROM {full} WHERE {clause}", f"DELETE FROM {full} WHERE {clause}"))
    return out
