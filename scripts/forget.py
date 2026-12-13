"""Forget a date range and/or a data type everywhere (bronze, silver, gold, memory), with counts as proof.

    python scripts/forget.py --from 2026-01-01 --to 2026-01-31            # dry run: shows counts only
    python scripts/forget.py --metric heart_rate --yes                     # delete one data type everywhere
Needs a Databricks login and --warehouse-id. Raw files in the volume are NOT deleted: remove them yourself,
or the next daily run won't reload them (the ingest log remembers) but they stay on disk.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulselake import forget  # noqa: E402
from pulselake.config import Config  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start")
    ap.add_argument("--to", dest="end")
    ap.add_argument("--metric")
    ap.add_argument("--warehouse-id", default=os.environ.get("PULSELAKE_WAREHOUSE_ID"))
    ap.add_argument("--yes", action="store_true", help="really delete (default is a dry run)")
    a = ap.parse_args()
    if not (a.start or a.end or a.metric) or not a.warehouse_id:
        sys.exit("Give --warehouse-id and at least one of --from, --to, --metric")
    from databricks.sdk import WorkspaceClient

    from pulselake.sql_client import WarehouseSqlClient
    cfg, sql = Config.load(), WarehouseSqlClient(a.warehouse_id, WorkspaceClient())
    tables = {}
    for r in sql.query(f"SHOW TABLES IN {cfg.namespace}"):
        tables[r["tableName"]] = {c["col_name"] for c in sql.query(f"DESCRIBE TABLE {cfg.table(r['tableName'])}")}
    todo = forget.statements(tables, cfg, a.start, a.end, a.metric)
    total = 0
    for name, count_sql, delete_sql in todo:
        n = int(sql.query(count_sql)[0]["n"])
        total += n
        if n and a.yes:
            sql.execute(delete_sql)
            n_after = int(sql.query(count_sql)[0]["n"])
            print(f"{name:<28} {n:>8} rows deleted, {n_after} left")
        elif n:
            print(f"{name:<28} {n:>8} rows would be deleted")
    print(f"\n{total} rows {'deleted' if a.yes else 'would be deleted (dry run, add --yes)'}. "
          "Raw files are untouched; delete them in the volume too.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
