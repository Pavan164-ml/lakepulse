"""Memory in Lakebase Postgres (managed Postgres in Databricks). The default backend.

Why Lakebase: a chat app does many small single-row reads and writes (save a turn, load the
last 12 turns, list memories). Postgres answers those in milliseconds and doesn't need the SQL
warehouse to be running. Free Edition includes one Lakebase project that scales to zero, so it
costs nothing within the fair-usage quota. If Lakebase can't be reached, ``build_store`` falls
back to the Delta tables (``memory.fallback``) so the app keeps working.

Connection, inside a Databricks App with the Lakebase database attached as a resource:
- the platform sets PGHOST, PGPORT, PGDATABASE, PGUSER (the app's service principal) and PGSSLMODE;
- the password is a short-lived OAuth token (about 1 hour). For Lakebase Autoscaling projects it
  comes from ``w.postgres.generate_database_credential(endpoint=...)``; set ENDPOINT_NAME (or
  ``memory.lakebase.endpoint``) to ``projects/<project>/branches/<branch>/endpoints/<endpoint>``.
  Without an endpoint name it uses the workspace OAuth token, which works for older
  "Provisioned" instances;
- PGPASSWORD, when set, wins. That is how the tests run against a plain local Postgres.
"""
from __future__ import annotations

import os
import time

from pulselake.memory.base import Memory, MemoryStore, Turn

_TOKEN_CACHE: dict = {}
_TOKEN_TTL_S = 45 * 60  # tokens last about an hour; refresh early


def _password(endpoint: str | None) -> str:
    if os.environ.get("PGPASSWORD"):
        return os.environ["PGPASSWORD"]
    cached = _TOKEN_CACHE.get(endpoint)
    if cached and time.time() - cached[1] < _TOKEN_TTL_S:
        return cached[0]
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    if endpoint:
        token = w.postgres.generate_database_credential(endpoint=endpoint).token
    else:
        token = w.config.oauth_token().access_token
    _TOKEN_CACHE[endpoint] = (token, time.time())
    return token


class LakebaseMemoryStore(MemoryStore):
    def __init__(self, schema: str = "pulselake", connect=None, endpoint: str | None = None):
        self.schema = schema
        self.endpoint = endpoint
        self._connect = connect or self._default_connect

    @classmethod
    def from_config(cls, cfg) -> "LakebaseMemoryStore":
        endpoint = os.environ.get("ENDPOINT_NAME") or cfg.get("memory.lakebase.endpoint") or None
        return cls(schema=cfg.get("memory.lakebase.schema") or "pulselake", endpoint=endpoint)

    def _default_connect(self):
        import psycopg

        if not os.environ.get("PGHOST"):
            raise RuntimeError("PGHOST is not set: attach the Lakebase database to the app")
        return psycopg.connect(host=os.environ["PGHOST"], port=int(os.environ.get("PGPORT", 5432)),
                               dbname=os.environ.get("PGDATABASE", "databricks_postgres"),
                               user=os.environ["PGUSER"], password=_password(self.endpoint),
                               sslmode=os.environ.get("PGSSLMODE", "require"), connect_timeout=10)

    def ping(self) -> None:
        self._run("SELECT 1", fetch=True)

    def _run(self, sql: str, params: tuple = (), fetch: bool = False):
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            if fetch:
                cols = [d[0] for d in cur.description]
                return [dict(zip(cols, r)) for r in cur.fetchall()]
            return None

    def setup(self) -> None:
        s = self.schema
        self._run(f"CREATE SCHEMA IF NOT EXISTS {s}")
        self._run(f"""CREATE TABLE IF NOT EXISTS {s}.agent_conversations (
            turn_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, role TEXT, content TEXT,
            metadata TEXT, created_at TIMESTAMP)""")
        self._run(f"CREATE INDEX IF NOT EXISTS conv_idx ON {s}.agent_conversations (conversation_id, created_at)")
        self._run(f"""CREATE TABLE IF NOT EXISTS {s}.agent_memories (
            memory_id TEXT PRIMARY KEY, kind TEXT, content TEXT, source TEXT, importance INT,
            created_at TIMESTAMP, deleted_at TIMESTAMP)""")

    def add_turn(self, t: Turn) -> None:
        self._run(f"INSERT INTO {self.schema}.agent_conversations (turn_id, conversation_id, role, content, metadata, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                  (t.turn_id, t.conversation_id, t.role, t.content, t.metadata, t.created_at))

    def history(self, conversation_id: str, limit: int = 12) -> list[Turn]:
        rows = self._run(f"""SELECT turn_id, conversation_id, role, content, metadata, created_at
                             FROM {self.schema}.agent_conversations WHERE conversation_id = %s
                             ORDER BY created_at DESC LIMIT %s""", (conversation_id, limit), fetch=True)
        return [Turn(**r) for r in reversed(rows)]

    def conversations(self, limit: int = 20) -> list[dict]:
        return self._run(f"""SELECT conversation_id,
                (array_agg(content ORDER BY created_at) FILTER (WHERE role = 'user'))[1] AS title,
                min(created_at) AS started_at, max(created_at) AS last_at, count(*) AS turns
                FROM {self.schema}.agent_conversations GROUP BY conversation_id
                ORDER BY last_at DESC LIMIT %s""", (limit,), fetch=True)

    def remember(self, m: Memory) -> str:
        self._run(f"INSERT INTO {self.schema}.agent_memories (memory_id, kind, content, source, importance, created_at) VALUES (%s,%s,%s,%s,%s,%s)",
                  (m.memory_id, m.kind, m.content, m.source, m.importance, m.created_at))
        return m.memory_id

    def forget(self, memory_id: str) -> None:
        self._run(f"UPDATE {self.schema}.agent_memories SET deleted_at = now() WHERE memory_id = %s", (memory_id,))

    def all_memories(self) -> list[Memory]:
        rows = self._run(f"""SELECT memory_id, kind, content, source, importance, created_at
                             FROM {self.schema}.agent_memories WHERE deleted_at IS NULL""", fetch=True)
        return [Memory(**r) for r in rows]
