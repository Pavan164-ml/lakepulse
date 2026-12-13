"""Monthly backup (Q3): copy every gold table and the agent memory tables to the raw volume as Parquet.

Keeps the newest ``--keep`` backups (default 6). Bronze is not copied: it can be rebuilt from the raw files.
"""
import datetime as dt
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0])))
from _bootstrap import add_src  # noqa: E402

add_src()

from pulselake.config import parse_job_args  # noqa: E402
from pulselake.spark_utils import get_spark  # noqa: E402

MEMORY_TABLES = ["agent_conversations", "agent_memory_events"]

if __name__ == "__main__":
    cfg, extra = parse_job_args()
    spark = get_spark()
    root = cfg.volume_path("raw_volume", "backups")
    out = f"{root}/{dt.date.today():%Y-%m-%d}"
    names = [r["tableName"] for r in spark.sql(f"SHOW TABLES IN {cfg.namespace}").collect()]
    todo = [n for n in names if n.startswith("gold_") or n in MEMORY_TABLES]
    for n in todo:
        spark.table(cfg.table(n)).write.mode("overwrite").parquet(f"{out}/{n}")
        print(f"[backup] {n}")
    old = sorted(d for d in os.listdir(root) if len(d) == 10)[: -int(extra.get("keep", 6))]
    for d in old:
        shutil.rmtree(f"{root}/{d}", ignore_errors=True)
    print(f"backed up {len(todo)} tables to {out}; removed {len(old)} old backups")
