"""End to end on generated data: synthetic export -> bronze -> dbt (Spark, local) -> analytics.

Slow (a few minutes) and needs Java plus a Python env with dbt-spark[session] and pyspark 3.5,
so it only runs when you point it at that env:

    PULSELAKE_E2E_PYTHON=/path/to/dbt-env/bin/python PULSELAKE_E2E_DBT=/path/to/dbt-env/bin/dbt pytest tests/test_e2e_local.py
"""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PY, DBT = os.environ.get("PULSELAKE_E2E_PYTHON"), os.environ.get("PULSELAKE_E2E_DBT")


@pytest.mark.skipif(not (PY and DBT), reason="set PULSELAKE_E2E_PYTHON and PULSELAKE_E2E_DBT to run")
def test_pipeline_end_to_end(tmp_path):
    data, wh = tmp_path / "sample", tmp_path / "wh"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    subprocess.run([PY, "-m", "pulselake.synthetic.generate", "--out", str(data), "--days", "60"],
                   check=True, env=env, cwd=ROOT)
    subprocess.run([PY, "scripts/run_local.py", "--data", str(data), "--warehouse", str(wh), "--dbt", DBT],
                   check=True, env=env, cwd=ROOT, timeout=1800)
    out = subprocess.run([PY, "scripts/local_sql.py", "--warehouse", str(wh),
                          "select count(*) n from gold_daily_health",
                          "select count(*) n from gold_patterns",
                          "select count(*) n from gold_wellness_daily where readiness_score is not null"],
                         check=True, env=env, cwd=ROOT, capture_output=True, text=True).stdout
    counts = [int(line.strip("| ")) for line in out.splitlines() if line.strip("| ").isdigit()]
    assert counts[0] >= 55 and counts[1] > 0 and counts[2] > 0
