"""Wiring for the Databricks App: config, SQL warehouse, memory and the agent, built once per process."""
from __future__ import annotations

import datetime as dt
import io
import os
import sys
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pulselake.agent.core import AgentResult, HealthAgent  # noqa: E402
from pulselake.agent.llm import DatabricksChatModel  # noqa: E402
from pulselake.config import Config  # noqa: E402
from pulselake.memory import build_store  # noqa: E402


# Local mode: run the app on your laptop against tables made by scripts/run_local.py.
#   PULSELAKE_LOCAL_WAREHOUSE=.local_warehouse PULSELAKE_LOCAL_DATA=data/sample streamlit run app/app.py
LOCAL_WH = os.environ.get("PULSELAKE_LOCAL_WAREHOUSE")


@lru_cache(maxsize=1)
def cfg() -> Config:
    if LOCAL_WH:
        sys.path.insert(0, str(ROOT / "scripts"))
        from run_local import local_config
        c = local_config(os.environ.get("PULSELAKE_LOCAL_DATA", "data/sample"),
                         os.environ.get("PULSELAKE_LOCAL_SCHEMA", "pulselake_local"))
        c.data["memory"]["backend"] = os.environ.get("PULSELAKE_MEMORY_BACKEND", "delta")
        return c
    return Config.load(os.environ.get("PULSELAKE_CONFIG"))


@lru_cache(maxsize=1)
def workspace():
    from databricks.sdk import WorkspaceClient
    return WorkspaceClient()


@lru_cache(maxsize=1)
def sql():
    if LOCAL_WH:
        cfg()  # puts scripts/ on the path
        from run_local import local_spark
        from pulselake.sql_client import SparkSqlClient
        return SparkSqlClient(local_spark(LOCAL_WH))
    from pulselake.sql_client import WarehouseSqlClient
    wid = os.environ.get("PULSELAKE_WAREHOUSE_ID") or os.environ.get("DATABRICKS_WAREHOUSE_ID")
    if not wid:
        raise RuntimeError("Set PULSELAKE_WAREHOUSE_ID (the app.yaml does this from the warehouse resource).")
    return WarehouseSqlClient(wid, workspace())


@lru_cache(maxsize=1)
def memory():
    store = build_store(cfg(), sql(), setup=True)
    sync_learned_rules(store)
    return store


def sync_learned_rules(store) -> dict:
    """Patterns the daily job keeps confirming become 'rule' memories (see pulselake/memory/rules.py).

    Runs when the app starts, because the memory database is attached to the app, not to the job."""
    import pandas as pd

    from pulselake.memory.rules import sync_rules
    try:
        rows = sql().query(f"SELECT * FROM {cfg().table('gold_patterns')}")
    except Exception:
        return {"skipped": "no gold_patterns table yet"}
    try:
        return sync_rules(store, pd.DataFrame(rows), cfg())
    except Exception as exc:  # memory problems must never stop the app from opening
        return {"error": str(exc)}


def user_name() -> str:
    return os.environ.get("PULSELAKE_USER_NAME", "you")


def today() -> dt.date:
    return dt.datetime.now(ZoneInfo(cfg().get("ingest.default_timezone", "Asia/Kolkata"))).date()


class RemoteAgent:
    """Used when agent.mode = serving: the same agent, deployed on a Model Serving endpoint."""

    def __init__(self, endpoint: str):
        self.endpoint = endpoint

    def ask(self, question: str, conversation_id: str | None = None) -> AgentResult:
        body = {"input": [{"role": "user", "content": question}],
                "custom_inputs": {"conversation_id": conversation_id} if conversation_id else {}}
        out = workspace().api_client.do("POST", f"/serving-endpoints/{self.endpoint}/invocations", body=body)
        text = " ".join(c.get("text", "") for item in out.get("output", []) for c in item.get("content", []))
        extra = out.get("custom_outputs") or {}
        return AgentResult(answer=text, conversation_id=extra.get("conversation_id") or conversation_id or "",
                           charts=extra.get("charts", []), steps=extra.get("steps", []), model=self.endpoint)


@lru_cache(maxsize=1)
def agent():
    c = cfg()
    if c.get("agent.mode") == "serving":
        return RemoteAgent(c.get("agent.serving_endpoint"))
    return HealthAgent(sql(), c, memory(), DatabricksChatModel.from_config(c), user_name=user_name())


def save_feedback(conversation_id: str, question: str, answer: str, good: bool) -> None:
    """Keep thumbs up/down in agent_feedback; the thumbs-down questions are candidates for new eval cases."""
    table = cfg().table("agent_feedback")
    fmt = (cfg().get("storage.table_format") or "delta").upper()
    sql().execute(f"CREATE TABLE IF NOT EXISTS {table} (conversation_id STRING, question STRING, answer STRING, "
                  f"good BOOLEAN, created_at TIMESTAMP) USING {fmt}")
    sql().execute(f"INSERT INTO {table} VALUES (:cid, :q, :a, CAST(:good AS BOOLEAN), current_timestamp())",
                  {"cid": conversation_id, "q": question, "a": answer, "good": "true" if good else "false"})


def upload_manual(line: str, name: str) -> str:
    path = f"{cfg().raw_path('manual_dir')}/{name}"
    if LOCAL_WH:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return path
    workspace().files.upload(path, io.BytesIO((line + "\n").encode("utf-8")), overwrite=True)
    return path


def list_reports() -> list[dict]:
    root = cfg().reports_path
    if LOCAL_WH:
        if not os.path.isdir(root):
            return []
        return [{"name": n, "path": os.path.join(root, n), "modified": None}
                for n in sorted(os.listdir(root), reverse=True) if n.endswith(".pdf")]
    try:
        items = list(workspace().files.list_directory_contents(root))
    except Exception:
        return []
    files = [{"name": i.name, "path": i.path, "modified": i.last_modified} for i in items
             if i.name and i.name.endswith(".pdf")]
    return sorted(files, key=lambda f: f["name"], reverse=True)


def download(path: str) -> bytes:
    if LOCAL_WH:
        return open(path, "rb").read()
    return workspace().files.download(path).contents.read()
