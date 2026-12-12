"""The memory interface every backend implements.

Two kinds of memory:

* **Conversation turns** - what you asked and what the agent answered, per conversation.
  The agent reloads the last few turns so a follow-up like "and last week?" makes sense.
* **Long-term memories** - short facts the agent decides are worth keeping, with a kind:
  ``preference`` (how you like answers), ``goal`` (what you're working toward), ``fact``
  (about you, e.g. "knee injury in 2025, avoids running"), ``observation`` (something it
  noticed in your data that you confirmed), ``rule`` (a pattern the analytics job has confirmed
  on several runs; see ``memory/rules.py``). These are loaded into every conversation.

Learned *patterns* from your data live in ``gold_patterns`` (written by the analytics job),
not here; the agent reads both.
"""
from __future__ import annotations

import abc
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

KINDS = ("preference", "goal", "fact", "observation", "rule")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id() -> str:
    return uuid.uuid4().hex[:16]


@dataclass
class Turn:
    conversation_id: str
    role: str  # user | assistant
    content: str
    created_at: datetime = field(default_factory=utcnow)
    turn_id: str = field(default_factory=new_id)
    metadata: str | None = None  # JSON: tools used, chart specs, model


@dataclass
class Memory:
    kind: str
    content: str
    source: str = "agent"  # agent | user | pattern:<pattern_id>
    created_at: datetime = field(default_factory=utcnow)
    memory_id: str = field(default_factory=new_id)
    importance: int = 2  # 1 low, 2 normal, 3 high


_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("a an the and or of to in on for is are was were i my me you your it this that with at by be "
            "how what when do does did have has had".split())


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall((text or "").lower()) if w not in _STOP and len(w) > 2}


def rank_memories(memories: list[Memory], query: str | None, limit: int) -> list[Memory]:
    """Keyword overlap + importance + recency. Small and explainable; swap in vector search later."""
    q = _words(query or "")
    newest = max((m.created_at for m in memories), default=utcnow())

    def score(m: Memory) -> float:
        overlap = len(q & _words(m.content)) if q else 0
        age_days = max((newest - m.created_at).total_seconds() / 86400, 0)
        pinned = 1.5 if m.kind in ("preference", "goal") else 0
        return overlap * 3 + m.importance + pinned - min(age_days / 60, 2)

    return sorted(memories, key=score, reverse=True)[:limit]


class MemoryStore(abc.ABC):
    """Backends: LakebaseMemoryStore (default, Postgres), DeltaMemoryStore (fallback),
    LocalMemoryStore (tests and laptop runs)."""

    backend_name: str = ""
    fallback_reason: str = ""

    def setup(self) -> None:
        """Create tables if needed."""

    def ping(self) -> None:
        """Raise if the backend can't be reached. Cheap check used before falling back."""

    # conversations
    @abc.abstractmethod
    def add_turn(self, turn: Turn) -> None: ...

    @abc.abstractmethod
    def history(self, conversation_id: str, limit: int = 12) -> list[Turn]: ...

    @abc.abstractmethod
    def conversations(self, limit: int = 20) -> list[dict]: ...

    # long-term memories
    @abc.abstractmethod
    def remember(self, memory: Memory) -> str: ...

    @abc.abstractmethod
    def forget(self, memory_id: str) -> None: ...

    @abc.abstractmethod
    def all_memories(self) -> list[Memory]: ...

    def recall(self, query: str | None = None, kinds: list[str] | None = None, limit: int = 15) -> list[Memory]:
        mems = [m for m in self.all_memories() if not kinds or m.kind in kinds]
        return rank_memories(mems, query, limit)

    def find_duplicate(self, content: str) -> Memory | None:
        """A memory with (almost) the same words, so the agent doesn't save the same thing twice."""
        new = _words(content)
        if not new:
            return None
        for m in self.all_memories():
            old = _words(m.content)
            if old and len(new & old) / len(new | old) >= 0.8:
                return m
        return None
