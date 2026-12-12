"""Safety checks for the agent's free-form SQL tool.

The model can write its own SELECT when no ready-made tool fits. Before running it we check:
one statement, read-only, and only PulseLake's own tables. The warehouse runs it under the app's
identity, which should also have read-only grants (defence in depth).
"""
from __future__ import annotations

import re

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|drop|create|alter|truncate|grant|revoke|call|copy|optimize|vacuum|"
    r"refresh|restore|msck|set|reset|use|put|get|remove|list|describe\s+history|attach|install|load|"
    r"read_files|http_request|ai_query|secret)\b", re.I)
TABLE_REF = re.compile(r"\b(?:from|join)\s+([`\w.]+)", re.I)


class UnsafeSql(ValueError):
    pass


def _strip(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)  # ignore words inside string literals
    # FROM inside functions is not a table: EXTRACT(DAY FROM x), TRIM(BOTH FROM x), SUBSTRING(x FROM 2)
    return re.sub(r"\b(extract|trim|substring|position|overlay)\s*\(([^()]*?)\bfrom\b", r"\1(\2 ", sql, flags=re.I)


def check(sql: str, allowed_tables: set[str], namespace: str, row_limit: int = 500) -> str:
    """Return a safe, row-limited version of ``sql`` or raise UnsafeSql with a reason the model can read.

    Short table names (``gold_daily_health``) are qualified with the namespace so the query runs the
    same in the App (no default schema) and in a job.
    """
    body = sql.strip().rstrip(";").strip()
    bare = _strip(body)
    if ";" in bare:
        raise UnsafeSql("Only one statement is allowed.")
    if not re.match(r"^\s*(select|with)\b", bare, re.I):
        raise UnsafeSql("Only SELECT (or WITH ... SELECT) queries are allowed.")
    bad = FORBIDDEN.search(bare)
    if bad:
        raise UnsafeSql(f"Keyword not allowed: {bad.group(0)}")
    ctes = {m.lower() for m in re.findall(r"\b(\w+)\s+as\s*\(", bare, re.I)}
    ns = namespace.lower()
    for ref in TABLE_REF.findall(bare):
        name = ref.replace("`", "").lower()
        if name in ctes or name.startswith("("):
            continue
        short = name.split(".")[-1]
        prefix = name[: -len(short) - 1] if "." in name else ""
        if short not in allowed_tables or (prefix and prefix != ns):
            raise UnsafeSql(f"Table not allowed: {ref}. Use one of: {', '.join(sorted(allowed_tables))}")
    def qualify(m: re.Match) -> str:
        name = m.group(1).replace("`", "")
        if "." in name or name.lower() in ctes or name.lower() not in allowed_tables:
            return m.group(0)
        return m.group(0)[: m.start(1) - m.start(0)] + f"{namespace}.{name}"

    body = TABLE_REF.sub(qualify, body)
    return f"SELECT * FROM ({body}) AS q LIMIT {int(row_limit)}"
