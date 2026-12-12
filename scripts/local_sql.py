"""Run SQL against the local warehouse that scripts/run_local.py built.

    python scripts/local_sql.py "select * from gold_daily_health order by local_date desc limit 5"
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_local import local_spark  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("sql", nargs="+")
    ap.add_argument("--warehouse", default=".local_warehouse")
    ap.add_argument("--schema", default="pulselake_local")
    ap.add_argument("--rows", type=int, default=40)
    a = ap.parse_args()
    spark = local_spark(a.warehouse)
    spark.sql(f"USE {a.schema}")
    for q in a.sql:
        print(f"-- {q}")
        spark.sql(q).show(a.rows, truncate=False)
