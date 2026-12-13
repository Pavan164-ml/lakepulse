"""Run the agent evaluation set against a real workspace and print a pass/fail table.

    python scripts/run_eval.py [--warehouse-id ID] [--ids a,b] [--threshold 0.8] [--out results.json]

Needs a Databricks login (databricks auth login) and the SQL warehouse id. It uses a throwaway local
memory file, so it never touches your real memory. Exit code 1 when the pass rate is under --threshold.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulselake.agent import evals  # noqa: E402
from pulselake.agent.core import HealthAgent  # noqa: E402
from pulselake.agent.llm import DatabricksChatModel  # noqa: E402
from pulselake.config import Config  # noqa: E402
from pulselake.memory.local_store import LocalMemoryStore  # noqa: E402
from pulselake.sql_client import WarehouseSqlClient  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--warehouse-id", default=os.environ.get("PULSELAKE_WAREHOUSE_ID"))
    ap.add_argument("--ids", default="")
    ap.add_argument("--threshold", type=float, default=0.8)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if not a.warehouse_id:
        sys.exit("Give --warehouse-id or set PULSELAKE_WAREHOUSE_ID")
    from databricks.sdk import WorkspaceClient
    cfg = Config.load()
    agent = HealthAgent(WarehouseSqlClient(a.warehouse_id, WorkspaceClient()), cfg,
                        LocalMemoryStore(os.path.join(tempfile.mkdtemp(), "eval_memory.json")),
                        DatabricksChatModel.from_config(cfg), user_name="Pavan")
    cases = [c for c in evals.load_cases() if not a.ids or c["id"] in a.ids.split(",")]
    rows = []
    for c in cases:
        t0 = time.time()
        try:
            fails = evals.score(agent.ask(c["question"]), c)
        except Exception as exc:  # a crash is a failed case, not a crashed run
            fails = [f"error: {type(exc).__name__}: {exc}"]
        rows.append({"id": c["id"], "passed": not fails, "fails": fails, "seconds": round(time.time() - t0, 1)})
        print(f"{'PASS' if not fails else 'FAIL':4} {c['id']:<20} {rows[-1]['seconds']:>5}s  {'; '.join(fails)}")
    rate = sum(r["passed"] for r in rows) / max(len(rows), 1)
    print(f"\n{sum(r['passed'] for r in rows)}/{len(rows)} passed ({rate:.0%}), threshold {a.threshold:.0%}")
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return 0 if rate >= a.threshold else 1


if __name__ == "__main__":
    sys.exit(main())
