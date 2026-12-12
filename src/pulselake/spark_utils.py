"""Spark helpers shared by the pipeline, the patterns job and tests."""
from __future__ import annotations

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F

from pulselake.config import Config


def get_spark() -> SparkSession:
    """The active Databricks session, or a small local one for tests and laptops."""
    active = SparkSession.getActiveSession()
    if active is not None:
        return active
    try:  # Databricks Connect / serverless notebooks
        from databricks.connect import DatabricksSession  # type: ignore

        return DatabricksSession.builder.serverless().getOrCreate()
    except Exception:  # noqa: BLE001 - fall back to local Spark
        return (SparkSession.builder.master("local[2]").appName("pulselake")
                .config("spark.sql.session.timeZone", "UTC")
                .config("spark.sql.shuffle.partitions", "4")
                .config("spark.ui.enabled", "false")
                .getOrCreate())


def ensure_namespace(spark: SparkSession, cfg: Config) -> None:
    if cfg.catalog:
        spark.sql(f"CREATE SCHEMA IF NOT EXISTS {cfg.catalog}.{cfg.schema}")
    else:
        spark.sql(f"CREATE DATABASE IF NOT EXISTS {cfg.schema}")


def table_exists(spark: SparkSession, full_name: str) -> bool:
    return bool(spark.catalog.tableExists(full_name))


def write_table(df: DataFrame, cfg: Config, name: str, mode: str = "overwrite") -> str:
    full = cfg.table(name)
    fmt = cfg.get("storage.table_format", "delta")
    writer = df.write.mode(mode).format(fmt)
    if fmt == "delta" and mode == "overwrite":
        writer = writer.option("overwriteSchema", "true")
    writer.saveAsTable(full)
    return full


# ---- column helpers ---------------------------------------------------------------
def parse_ts(col: str | Column) -> Column:
    """Epoch milliseconds or a timestamp string (Samsung UTC strings, ISO-8601) -> timestamp (UTC)."""
    c = F.trim(F.col(col) if isinstance(col, str) else col)
    return (F.when(c.rlike(r"^[0-9]{11,}$"), F.timestamp_millis(c.cast("bigint")))
            .otherwise(F.try_to_timestamp(F.regexp_replace(c, "Z$", ""))))


def offset_minutes(col: str | Column) -> Column:
    """``UTC+0530`` / ``+05:30`` / ``-0400`` -> signed minutes. Null when missing or unreadable."""
    c = F.col(col) if isinstance(col, str) else col
    m = F.regexp_extract(c, r"([+-])(\d{2}):?(\d{2})", 0)
    sign = F.when(F.regexp_extract(c, r"([+-])(\d{2}):?(\d{2})", 1) == "-", F.lit(-1)).otherwise(F.lit(1))
    hours = F.regexp_extract(c, r"([+-])(\d{2}):?(\d{2})", 2)
    mins = F.regexp_extract(c, r"([+-])(\d{2}):?(\d{2})", 3)
    value = sign * (hours.cast("int") * 60 + mins.cast("int"))
    return F.when(m == "", F.lit(None).cast("int")).otherwise(value)


def to_local(ts_utc: Column, offset_min: Column, default_tz: str) -> Column:
    """UTC timestamp -> local wall-clock timestamp, using the record's offset or a default zone."""
    shifted = F.timestamp_add("MINUTE", offset_min, ts_utc)
    return F.when(offset_min.isNull(), F.from_utc_timestamp(ts_utc, default_tz)).otherwise(shifted)


def num(c: Column) -> Column:
    """Lenient string -> double (null on bad input, safe with ANSI mode on)."""
    return c.try_cast("double")
