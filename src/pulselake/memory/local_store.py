"""A JSON-file memory store for tests and offline development."""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime

from pulselake.memory.base import Memory, MemoryStore, Turn


class LocalMemoryStore(MemoryStore):
    def __init__(self, path: str | None = None):
        self.path = path
        self.turns: list[Turn] = []
        self.mems: dict[str, Memory] = {}
        if path and os.path.exists(path):
            data = json.load(open(path, encoding="utf-8"))
            self.turns = [Turn(**{**t, "created_at": datetime.fromisoformat(t["created_at"])}) for t in data["turns"]]
            self.mems = {m["memory_id"]: Memory(**{**m, "created_at": datetime.fromisoformat(m["created_at"])})
                         for m in data["memories"]}

    def _save(self):
        if not self.path:
            return
        enc = lambda o: {**asdict(o), "created_at": o.created_at.isoformat()}  # noqa: E731
        json.dump({"turns": [enc(t) for t in self.turns], "memories": [enc(m) for m in self.mems.values()]},
                  open(self.path, "w", encoding="utf-8"), indent=1)

    def add_turn(self, turn: Turn) -> None:
        self.turns.append(turn)
        self._save()

    def history(self, conversation_id: str, limit: int = 12) -> list[Turn]:
        return [t for t in self.turns if t.conversation_id == conversation_id][-limit:]

    def conversations(self, limit: int = 20) -> list[dict]:
        seen: dict[str, dict] = {}
        for t in self.turns:
            c = seen.setdefault(t.conversation_id, {"conversation_id": t.conversation_id, "title": None,
                                                     "started_at": t.created_at, "turns": 0})
            c["turns"] += 1
            c["last_at"] = t.created_at
            if c["title"] is None and t.role == "user":
                c["title"] = t.content[:80]
        return sorted(seen.values(), key=lambda c: c["last_at"], reverse=True)[:limit]

    def remember(self, memory: Memory) -> str:
        self.mems[memory.memory_id] = memory
        self._save()
        return memory.memory_id

    def forget(self, memory_id: str) -> None:
        self.mems.pop(memory_id, None)
        self._save()

    def all_memories(self) -> list[Memory]:
        return list(self.mems.values())
