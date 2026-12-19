"""Forget a date range and/or a data type everywhere (bronze, silver, gold, memory), with counts as proof.

    python scripts/forget.py --from 2026-01-01 --to 2026-01-31            # dry run: shows counts only
    python scripts/forget.py --metric heart_rate --yes                     # delete one data type everywhere
    python scripts/forget.py --notes --chats --traces                      # dry run for notes, chats, traces
--notes removes the uploaded notes (they return at the next vault sync unless removed or marked private there).
--traces needs MLFLOW_EXPERIMENT_ID. Delta keeps deleted rows in table history until it is vacuumed.
Needs a Databricks login and --warehouse-id. Raw files in the volume are NOT deleted: remove them yourself,
or the next daily run won't reload them (the ingest log remembers) but they stay on disk.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulselake import forget  # noqa: E402
from pulselake.config import Config  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start")
    ap.add_argument("--to", dest="end")
    ap.add_argument("--metric")
    ap.add_argument("--warehouse-id", default=os.environ.get("PULSELAKE_WAREHOUSE_ID"))
    ap.add_argument("--notes", action="store_true", help="the notes table and the uploaded notes file")
    ap.add_argument("--chats", action="store_true", help="chat history, memories and thumbs ratings")
    ap.add_argument("--traces", action="store_true", help="every MLflow trace, including judge runs")
    ap.add_argument("--yes", action="store_true", help="really delete (default is a dry run)")
    a = ap.parse_args()
    whole = [t for t, on in (("vault_notes", a.notes), ("agent_conversations", a.chats),
                             ("agent_memory_events", a.chats), ("agent_feedback", a.chats)) if on]
    ranged = a.start or a.end or a.metric
    if not (ranged or whole or a.traces) or not a.warehouse_id:
        sys.exit("Give --warehouse-id and at least one of --from, --to, --metric, --notes, --chats, --traces")
    from databricks.sdk import WorkspaceClient

    from pulselake.sql_client import WarehouseSqlClient
    cfg, sql = Config.load(), WarehouseSqlClient(a.warehouse_id, WorkspaceClient())
    tables = {}
    for r in sql.query(f"SHOW TABLES IN {cfg.namespace}"):
        tables[r["tableName"]] = {c["col_name"] for c in sql.query(f"DESCRIBE TABLE {cfg.table(r['tableName'])}")}
    todo = forget.statements(tables, cfg, a.start, a.end, a.metric) if ranged else []
    todo += [(t, f"SELECT count(*) AS n FROM {cfg.table(t)}", f"DELETE FROM {cfg.table(t)}")
             for t in whole if t in tables]
    total = 0
    for name, count_sql, delete_sql in todo:
        n = int(sql.query(count_sql)[0]["n"])
        total += n
        if n and a.yes:
            sql.execute(delete_sql)
            n_after = int(sql.query(count_sql)[0]["n"])
            print(f"{name:<28} {n:>8} rows deleted, {n_after} left")
        elif n:
            print(f"{name:<28} {n:>8} rows would be deleted")
    if a.notes:
        path = f"{cfg.raw_path('vault_dir')}/notes.ndjson"
        if a.yes:
            try:
                WorkspaceClient().files.delete(path)
                print(f"deleted {path}")
            except Exception as exc:  # already gone is fine; say what happened either way
                print(f"could not delete {path}: {exc}")
        else:
            print(f"would delete {path}")
    if a.traces:
        import mlflow

        mlflow.set_tracking_uri("databricks")
        experiment = os.environ.get("MLFLOW_EXPERIMENT_ID") or sys.exit("Set MLFLOW_EXPERIMENT_ID for --traces")
        ids = [t.info.trace_id for t in mlflow.search_traces(locations=[experiment], return_type="list")]
        if ids and a.yes:
            for i in range(0, len(ids), 100):
                mlflow.MlflowClient().delete_traces(experiment_id=experiment, trace_ids=ids[i:i + 100])
        print(f"{'traces':<28} {len(ids):>8} {'deleted' if a.yes else 'would be deleted'}")
    print(f"\n{total} rows {'deleted' if a.yes else 'would be deleted (dry run, add --yes)'}. "
          "Raw files are untouched; delete them in the volume too.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
