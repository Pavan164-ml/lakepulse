"""One-time (and safe to re-run) setup: schema, volumes, folders and memory tables.

    databricks bundle run pulselake_setup
The catalog itself must exist first (create it in Catalog Explorer, or use the built-in ``workspace`` catalog).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0])))
from _bootstrap import add_src  # noqa: E402

add_src()

from pulselake.config import parse_job_args  # noqa: E402
from pulselake.spark_utils import get_spark  # noqa: E402
from pulselake.sql_client import SparkSqlClient  # noqa: E402


def main() -> None:
    cfg, _ = parse_job_args()
    spark = get_spark()
    cat, sch = cfg.catalog, cfg.schema
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {cat}.{sch} COMMENT 'PulseLake: health part of the Personal OS'")
    for vol in (cfg["storage"]["raw_volume"], cfg["storage"]["reports_volume"]):
        spark.sql(f"CREATE VOLUME IF NOT EXISTS {cat}.{sch}.{vol}")
    for key in ("samsung_export_dir", "health_connect_dir", "manual_dir", "habits_dir", "vault_dir"):
        path = cfg.raw_path(key)
        os.makedirs(path, exist_ok=True)  # volumes are mounted as files on serverless
        print("folder ready:", path)
    # The Delta memory tables are always created: they are the fallback when Lakebase is
    # unreachable. The Lakebase tables are created by the app on its first start, because only
    # the app has the Lakebase database attached.
    from pulselake.memory.delta_store import DeltaMemoryStore
    DeltaMemoryStore(SparkSqlClient(spark), cfg).setup()
    print("Delta memory tables ready (fallback). Lakebase tables are created by the app.")
    print(f"Done. Upload your Samsung Health export CSVs to {cfg.raw_path('samsung_export_dir')}")


if __name__ == "__main__":
    main()
