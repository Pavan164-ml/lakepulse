import os

import pandas as pd
import pytest

from pulselake.memory.base import Memory, Turn
from pulselake.memory.local_store import LocalMemoryStore
from pulselake.memory.rules import sync_rules


def test_local_store_roundtrip(tmp_path):
    s = LocalMemoryStore(str(tmp_path / "m.json"))
    mid = s.remember(Memory(kind="preference", content="Prefers short answers."))
    s.add_turn(Turn("c1", "user", "hi"))
    assert s.find_duplicate("prefers short answers") is not None
    assert [t.content for t in s.history("c1")] == ["hi"]
    s.forget(mid)
    assert s.all_memories() == []


def test_rules_follow_patterns(tmp_path, cfg):
    s = LocalMemoryStore(str(tmp_path / "m.json"))
    p = pd.DataFrame([
        {"pattern_id": "a", "statement": "You walk more at weekends.", "suggestion": "Walk on Wednesdays.",
         "confidence": "high", "active": True, "times_confirmed": 3, "uses_synthetic": False},
        {"pattern_id": "b", "statement": "test data pattern", "suggestion": "", "confidence": "high",
         "active": True, "times_confirmed": 9, "uses_synthetic": True},
        {"pattern_id": "c", "statement": "too new", "suggestion": "", "confidence": "low",
         "active": True, "times_confirmed": 1, "uses_synthetic": False},
    ])
    assert sync_rules(s, p, cfg) == {"added": 1, "updated": 0, "removed": 0}
    assert s.all_memories()[0].source == "pattern:a"
    p.loc[0, "active"] = False
    assert sync_rules(s, p, cfg)["removed"] == 1


@pytest.mark.skipif(not os.environ.get("PGHOST"), reason="needs a Postgres server (set PGHOST etc.)")
def test_lakebase_store_against_postgres(cfg):
    from pulselake.memory.lakebase_store import LakebaseMemoryStore
    s = LakebaseMemoryStore(schema="pulselake_test")
    s.setup()
    mid = s.remember(Memory(kind="fact", content="Test fact from pytest."))
    assert any(m.memory_id == mid for m in s.all_memories())
    s.forget(mid)
    assert all(m.memory_id != mid for m in s.all_memories())
