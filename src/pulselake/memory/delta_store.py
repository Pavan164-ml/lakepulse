"""Memory in Delta tables (the default; costs nothing extra on Free Edition).

Both tables are **append-only**: forgetting a memory appends a ``deleted`` event instead of
updating a row. That keeps a full audit trail of what the agent learned and when, and works
the same on local Parquet tables, which can't UPDATE.

    agent_conversations(turn_id, conversation_id, role, content, metadata, created_at)
    agent_memory_events(event_id, memory_id, event, kind, content, source, importance, created_at)
"""
from __future__ import annotations

from pulselake.memory.base import Memory, MemoryStore, Turn, new_id, utcnow


class DeltaMemoryStore(MemoryStore):
    def __init__(self, sql, cfg):
        self.sql = sql
        self.conv = cfg.table("agent_conversations")
        self.events = cfg.table("agent_memory_events")
        self.fmt = (cfg.get("storage.table_format") or "delta").upper()

    def setup(self) -> None:
        self.sql.execute(f"""CREATE TABLE IF NOT EXISTS {self.conv} (
            turn_id STRING, conversation_id STRING, role STRING, content STRING, metadata STRING,
            created_at TIMESTAMP) USING {self.fmt}""")
        self.sql.execute(f"""CREATE TABLE IF NOT EXISTS {self.events} (
            event_id STRING, memory_id STRING, event STRING, kind STRING, content STRING, source STRING,
            importance INT, created_at TIMESTAMP) USING {self.fmt}""")

    # ---- conversations ---------------------------------------------------------------
    def add_turn(self, turn: Turn) -> None:
        self.sql.execute(
            f"INSERT INTO {self.conv} VALUES (:turn_id, :cid, :role, :content, :meta, CAST(:ts AS TIMESTAMP))",
            {"turn_id": turn.turn_id, "cid": turn.conversation_id, "role": turn.role, "content": turn.content,
             "meta": turn.metadata, "ts": turn.created_at.isoformat(sep=" ")})

    def history(self, conversation_id: str, limit: int = 12) -> list[Turn]:
        rows = self.sql.query(
            f"""SELECT * FROM (SELECT turn_id, conversation_id, role, content, metadata, created_at
                FROM {self.conv} WHERE conversation_id = :cid ORDER BY created_at DESC LIMIT {int(limit)})
                ORDER BY created_at""", {"cid": conversation_id})
        return [Turn(**r) for r in rows]

    def conversations(self, limit: int = 20) -> list[dict]:
        return self.sql.query(
            f"""SELECT conversation_id,
                       min_by(content, CASE WHEN role = 'user' THEN created_at END) AS title,
                       min(created_at) AS started_at, max(created_at) AS last_at, count(*) AS turns
                FROM {self.conv} GROUP BY conversation_id ORDER BY last_at DESC LIMIT {int(limit)}""")

    # ---- long-term memories ------------------------------------------------------------
    def _event(self, memory_id: str, event: str, m: Memory | None = None) -> None:
        self.sql.execute(
            f"""INSERT INTO {self.events} VALUES (:eid, :mid, :event, :kind, :content, :source,
                CAST(:imp AS INT), CAST(:ts AS TIMESTAMP))""",
            {"eid": new_id(), "mid": memory_id, "event": event, "kind": m.kind if m else None,
             "content": m.content if m else None, "source": m.source if m else None,
             "imp": m.importance if m else None, "ts": (m.created_at if m else utcnow()).isoformat(sep=" ")})

    def remember(self, memory: Memory) -> str:
        self._event(memory.memory_id, "created", memory)
        return memory.memory_id

    def forget(self, memory_id: str) -> None:
        self._event(memory_id, "deleted")

    def all_memories(self) -> list[Memory]:
        rows = self.sql.query(
            f"""SELECT memory_id, kind, content, source, importance, created_at FROM (
                  SELECT *, row_number() OVER (PARTITION BY memory_id ORDER BY created_at DESC,
                         CASE event WHEN 'deleted' THEN 0 ELSE 1 END) AS rn
                  FROM {self.events}) WHERE rn = 1 AND event <> 'deleted'""")
        return [Memory(**{**r, "importance": int(r["importance"] or 2)}) for r in rows]
