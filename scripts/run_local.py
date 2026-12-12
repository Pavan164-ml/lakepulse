"""Run the whole pipeline on your laptop with local Spark (no Databricks needed).

    python scripts/run_local.py --data data/sample            # sample data (make it first)
    python scripts/run_local.py --data C:/the_fitness_project/data_root

``--data`` is a folder laid out like the raw volume: ``samsung_export/``, ``health_connect/``, ``manual/``.
Tables are written as Parquet under ``.local_warehouse`` in a schema named ``pulselake_local``.
"""
from __future__ import annotations

import argparse
import subprocess
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from pyspark.sql import SparkSession  # noqa: E402

from pulselake.config import Config  # noqa: E402


def local_spark(warehouse: str) -> SparkSession:
    spark = (SparkSession.builder.master("local[2]").appName("pulselake-local")
             .config("spark.sql.session.timeZone", "UTC")
             .config("spark.sql.warehouse.dir", os.path.abspath(warehouse))
             .config("spark.sql.shuffle.partitions", "4")
             .config("spark.ui.enabled", "false")
             .config("spark.driver.memory", "3g")
             # a file-based metastore so tables survive between runs (the app and agent read them later)
             .config("javax.jdo.option.ConnectionURL",
                     f"jdbc:derby:;databaseName={os.path.abspath(warehouse)}/metastore_db;create=true")
             .config("spark.driver.extraJavaOptions", f"-Dderby.system.home={os.path.abspath(warehouse)}")
             .enableHiveSupport()
             .getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def local_config(data_root: str, schema: str = "pulselake_local", config_path: str | None = None) -> Config:
    """Point the raw volume at a local folder and write Parquet tables without a catalog."""
    parent, raw = os.path.split(os.path.abspath(data_root).rstrip("/\\"))
    cfg = Config.load(config_path, overrides={"storage": {"schema": schema, "volume_root": parent,
                                                           "raw_volume": raw, "table_format": "parquet",
                                                           "reports_volume": "reports"}})
    cfg.data["storage"]["catalog"] = ""
    return cfg


DBT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "transform")


def run_dbt(warehouse: str, schema: str, dbt_bin: str, extra: list[str] | None = None) -> None:
    """dbt build against local Spark (the same Derby metastore and warehouse folder)."""
    env = dict(os.environ, PULSELAKE_LOCAL_WAREHOUSE_ABS=os.path.abspath(warehouse), PULSELAKE_SCHEMA=schema,
               DBT_PROFILES_DIR=DBT_DIR)
    cmd = [dbt_bin, "build", "--target", "local", "--project-dir", DBT_DIR, *(extra or [])]
    print("[dbt]", " ".join(cmd), flush=True)
    # dbt opens its own Spark session, and Derby allows one process at a time, so run it on its own
    subprocess.run(cmd, check=True, env=env, cwd=os.path.abspath(warehouse))


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the PulseLake pipeline on a laptop (no Databricks needed).")
    ap.add_argument("--data", help="folder with samsung_export/, health_connect/ and manual/")
    ap.add_argument("--warehouse", default=".local_warehouse")
    ap.add_argument("--schema", default="pulselake_local")
    ap.add_argument("--step", choices=["all", "bronze", "dbt", "analytics"], default="all")
    ap.add_argument("--dbt", default=os.environ.get("PULSELAKE_DBT", "dbt"), help="path to the dbt executable")
    ap.add_argument("--dbt-args", default="", help="extra dbt arguments, e.g. \"--select gold_daily_health+\"")
    ap.add_argument("--skip-analytics", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.warehouse, exist_ok=True)

    if a.step == "all":
        # each step in its own process: the local Derby metastore takes one Spark session at a time
        base = [sys.executable, os.path.abspath(__file__), "--warehouse", a.warehouse, "--schema", a.schema,
                "--dbt", a.dbt, "--dbt-args", a.dbt_args]
        if not a.data:
            ap.error("--data is required")
        subprocess.run([*base, "--data", a.data, "--step", "bronze"], check=True)
        run_dbt(a.warehouse, a.schema, a.dbt, a.dbt_args.split())
        if not a.skip_analytics:
            subprocess.run([*base, "--data", a.data, "--step", "analytics"], check=True)
        return
    if a.step == "dbt":
        run_dbt(a.warehouse, a.schema, a.dbt, a.dbt_args.split())
        return

    spark = local_spark(a.warehouse)
    cfg = local_config(a.data or ".", a.schema)
    spark.sql(f"CREATE DATABASE IF NOT EXISTS {a.schema}")
    if a.step == "bronze":
        from pulselake.pipeline import bronze

        bronze.run(spark, cfg)
    else:
        from pulselake.analytics import jobs as analytics_jobs

        analytics_jobs.run(spark, cfg)


if __name__ == "__main__":
    main()
