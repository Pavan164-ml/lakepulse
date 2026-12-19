"""Load the vault snapshot into ``vault_notes``, replacing what was there."""
from __future__ import annotations

import json
import os

from pyspark.sql import SparkSession
from pyspark.sql import types as T

from pulselake.config import Config
from pulselake.spark_utils import write_table

COLUMNS = ["path", "folder", "title", "local_date", "properties", "content"]


def load(spark: SparkSession, cfg: Config) -> int:
    snapshot = f"{cfg.raw_path('vault_dir')}/notes.ndjson"
    if not os.path.exists(snapshot):
        return 0
    with open(snapshot, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    if not rows:
        return 0
    schema = T.StructType([T.StructField(c, T.StringType()) for c in COLUMNS])
    write_table(spark.createDataFrame([tuple(r.get(c) for c in COLUMNS) for r in rows], schema),
                cfg, "vault_notes", mode="overwrite")
    return len(rows)
