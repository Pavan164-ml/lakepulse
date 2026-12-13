"""Bronze: land raw files from the volume as-is, once each.

* ``bronze_samsung``        one row per CSV row of a Samsung Health export, kept as a string map
* ``bronze_health_connect`` one row per NDJSON line from the phone app (or manual entries)
* ``bronze_samsung_json``   one row per JSON time-series file linked from a CSV row (minute heart
                            rate, stress, SpO2, 10-minute steps, hourly activity, workout tracks...)
* ``bronze_ingest_log``     which files were already loaded, so re-runs never double-load

Private columns (GPS, device names, free-text comments, mood notes) are dropped before anything is
written, so they never reach a table.

Nothing is typed or cleaned here; if Samsung changes its columns, bronze still loads and only
the silver mapping needs a change.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.sql import types as T

from pulselake.config import Config
from pulselake.ingest import health_connect, samsung
from pulselake.spark_utils import ensure_namespace, table_exists, write_table

LOG_SCHEMA = T.StructType([
    T.StructField("source", T.StringType()),
    T.StructField("path", T.StringType()),
    T.StructField("file_size", T.LongType()),
    T.StructField("rows", T.LongType()),
    T.StructField("ingested_at", T.TimestampType()),
])
SAMSUNG_SCHEMA = T.StructType([
    T.StructField("source", T.StringType()),
    T.StructField("source_file", T.StringType()),
    T.StructField("data_type", T.StringType()),
    T.StructField("metric", T.StringType()),
    T.StructField("record", T.MapType(T.StringType(), T.StringType())),
    T.StructField("ingested_at", T.TimestampType()),
])
JSON_SCHEMA = T.StructType([
    T.StructField("source", T.StringType()),
    T.StructField("source_file", T.StringType()),
    T.StructField("data_type", T.StringType()),
    T.StructField("metric", T.StringType()),
    T.StructField("link_column", T.StringType()),
    T.StructField("parent_datauuid", T.StringType()),
    T.StructField("time_offset", T.StringType()),
    T.StructField("json_file", T.StringType()),
    T.StructField("payload", T.StringType()),
    T.StructField("is_synthetic", T.BooleanType()),
    T.StructField("ingested_at", T.TimestampType()),
])
HC_SCHEMA = T.StructType([
    T.StructField("source", T.StringType()),
    T.StructField("source_file", T.StringType()),
    T.StructField("record_type", T.StringType()),
    T.StructField("payload", T.StringType()),
    T.StructField("ingested_at", T.TimestampType()),
])


def _already_loaded(spark: SparkSession, cfg: Config) -> set[tuple[str, int]]:
    name = cfg.table("bronze_ingest_log")
    if not table_exists(spark, name):
        return set()
    return {(r["path"], r["file_size"]) for r in spark.table(name).select("path", "file_size").collect()}


def _log(spark: SparkSession, cfg: Config, entries: list[tuple]) -> None:
    if entries:
        write_table(spark.createDataFrame(entries, LOG_SCHEMA), cfg, "bronze_ingest_log", mode="append")


def ingest_samsung_export(spark: SparkSession, cfg: Config, root: str | None = None) -> int:
    """Load every not-yet-loaded export CSV under the raw volume's export folder."""
    ensure_namespace(spark, cfg)
    root = root or cfg.raw_path("samsung_export_dir")
    if not os.path.isdir(root):
        print(f"[bronze] no Samsung export folder at {root}")
        return 0
    done = _already_loaded(spark, cfg)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    total = 0
    for f in samsung.discover_files(root):
        size = os.path.getsize(f.path)
        if (f.path, size) in done or f.metric is None:
            continue
        rows = samsung.read_file(f.path, keep_mood_text=bool(cfg.get("privacy.keep_mood_free_text")))
        if rows:
            data = [("samsung_export", f.path, f.data_type, f.metric, r, now) for r in rows]
            write_table(spark.createDataFrame(data, SAMSUNG_SCHEMA), cfg, "bronze_samsung", mode="append")
        _log(spark, cfg, [("samsung_export", f.path, size, len(rows), now)])
        total += len(rows)
        print(f"[bronze] {f.metric:<16} {len(rows):>8} rows  {os.path.basename(f.path)}")
    return total


def _export_root(csv_path: str) -> str:
    return os.path.dirname(csv_path)


def ingest_samsung_json(spark: SparkSession, cfg: Config, root: str | None = None,
                        batch_rows: int = 2000) -> int:
    """Load the JSON time series that CSV rows point to.

    Tracked per CSV file in the ingest log (source ``samsung_json``), separately from the CSV
    itself, so adding the ``jsons/`` folder later still loads it. Missing files are counted and
    reported, not fatal: the catalogue lists "does every link resolve?" as an open question.
    """
    ensure_namespace(spark, cfg)
    root = root or cfg.raw_path("samsung_export_dir")
    if not os.path.isdir(root):
        return 0
    done = _already_loaded(spark, cfg)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    total = 0
    for f in samsung.discover_files(root):
        links = samsung.JSON_LINKS.get(f.data_type)
        if not links or f.metric is None:
            continue
        export_dir = _export_root(f.path)
        jroot = os.path.join(export_dir, "jsons", f.data_type)
        if not os.path.isdir(jroot):
            continue
        key = f.path + "#jsons"
        n_files = sum(len(fs) for _r, _d, fs in os.walk(jroot))
        if (key, n_files) in done:
            continue
        synthetic = samsung.is_synthetic_export(export_dir)
        batch, loaded, missing = [], 0, 0
        for row in samsung.read_file(f.path):
            for col in links:
                name = row.get(col)
                if not name or not name.endswith(".json"):
                    continue
                text = samsung.read_json_text(samsung.json_path(export_dir, f.data_type, name))
                if text is None:
                    missing += 1
                    continue
                batch.append(("samsung_export", f.path, f.data_type, f.metric, col, row.get("datauuid"),
                              row.get("time_offset"), name, text, synthetic, now))
                if len(batch) >= batch_rows:
                    write_table(spark.createDataFrame(batch, JSON_SCHEMA), cfg, "bronze_samsung_json", "append")
                    loaded += len(batch)
                    batch = []
        if batch:
            write_table(spark.createDataFrame(batch, JSON_SCHEMA), cfg, "bronze_samsung_json", "append")
            loaded += len(batch)
        _log(spark, cfg, [("samsung_json", key, n_files, loaded, now)])
        total += loaded
        tag = " (synthetic)" if synthetic else ""
        print(f"[bronze] json {f.metric:<14} {loaded:>7} files, {missing} missing{tag}")
    return total


def ingest_ndjson(spark: SparkSession, cfg: Config, root: str, source: str) -> int:
    """Load phone-sync (``health_connect``) or manual-entry (``manual``) NDJSON files."""
    ensure_namespace(spark, cfg)
    if not os.path.isdir(root):
        print(f"[bronze] no {source} folder at {root}")
        return 0
    done = _already_loaded(spark, cfg)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    total = 0
    for path in health_connect.discover_files(root):
        size = os.path.getsize(path)
        if (path, size) in done:
            continue
        recs = health_connect.read_file(path)
        if recs:
            data = [(source, path, r["type"], json.dumps(r), now) for r in recs]
            write_table(spark.createDataFrame(data, HC_SCHEMA), cfg, "bronze_health_connect", mode="append")
        _log(spark, cfg, [(source, path, size, len(recs), now)])
        total += len(recs)
    print(f"[bronze] {source}: {total} new records")
    return total


def ensure_tables(spark: SparkSession, cfg: Config) -> None:
    """Create empty bronze tables on a first run, so dbt always finds its sources."""
    ensure_namespace(spark, cfg)
    for name, schema in (("bronze_samsung", SAMSUNG_SCHEMA), ("bronze_samsung_json", JSON_SCHEMA),
                         ("bronze_health_connect", HC_SCHEMA), ("bronze_ingest_log", LOG_SCHEMA)):
        if not table_exists(spark, cfg.table(name)):
            write_table(spark.createDataFrame([], schema), cfg, name, mode="append")


def run(spark: SparkSession, cfg: Config) -> dict:
    ensure_tables(spark, cfg)
    return {
        "samsung_export": ingest_samsung_export(spark, cfg),
        "samsung_json": ingest_samsung_json(spark, cfg),
        "health_connect": ingest_ndjson(spark, cfg, cfg.raw_path("health_connect_dir"), "health_connect"),
        "manual": ingest_ndjson(spark, cfg, cfg.raw_path("manual_dir"), "manual"),
        "habits": ingest_ndjson(spark, cfg, cfg.raw_path("habits_dir"), "habits"),
    }
