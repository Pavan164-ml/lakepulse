"""Print thumbs-down questions as draft eval cases. Review them before adding: they are your real questions.

    python scripts/feedback_cases.py --warehouse-id ID
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulselake.config import Config  # noqa: E402
from pulselake.sql_client import WarehouseSqlClient  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--warehouse-id", required=True)
a = ap.parse_args()
rows = WarehouseSqlClient(a.warehouse_id).query(
    f"SELECT DISTINCT question FROM {Config.load().table('agent_feedback')} WHERE NOT good")
for n, r in enumerate(rows, 1):
    print(f"- {{id: feedback-{n}, question: {json.dumps(r['question'])}}}")
print(f"{len(rows)} thumbs-down question(s).", file=sys.stderr)
