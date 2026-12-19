"""Python steps of the daily pipeline.

The full daily run is three steps (see ``resources/jobs.yml``):

1. ``ingest``    - new files in the raw volume -> bronze tables (this module, PySpark).
2. ``transform`` - bronze -> silver -> gold with dbt on the SQL warehouse (``transform/``).
3. ``analytics`` - gold -> health flags, learned patterns, nudges, correlations (this module).

Silver and gold are SQL models in the dbt project, so this package no longer builds them.
"""
from __future__ import annotations

from pyspark.sql import SparkSession

from pulselake.config import Config
from pulselake.pipeline import bronze


def ingest(spark: SparkSession, cfg: Config) -> dict:
    spark.conf.set("spark.sql.session.timeZone", "UTC")  # all parsing assumes UTC; local time is derived
    from pulselake.ingest import vault

    return {**bronze.run(spark, cfg), "vault_notes": vault.load(spark, cfg)}


def analytics(spark: SparkSession, cfg: Config) -> dict:
    from pulselake.analytics import jobs as analytics_jobs

    return analytics_jobs.run(spark, cfg)
