"""Daily job steps that run in Python: ``--step ingest`` (raw files -> bronze) and
``--step analytics`` (gold -> flags, patterns, nudges). The dbt task runs between them."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0])))
from _bootstrap import add_src  # noqa: E402

add_src()

from pulselake.config import parse_job_args  # noqa: E402
from pulselake.pipeline import run_all  # noqa: E402
from pulselake.spark_utils import get_spark  # noqa: E402

if __name__ == "__main__":
    cfg, extra = parse_job_args()
    step = str(extra.get("step", "ingest")).lower()
    spark = get_spark()
    if step == "ingest":
        print(run_all.ingest(spark, cfg))
    elif step == "analytics":
        print(run_all.analytics(spark, cfg))
    else:
        raise SystemExit(f"unknown --step {step!r}; use ingest or analytics")
