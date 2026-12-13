"""The agent loop with a fake model and fake SQL: tools run, charts come back, memory is used."""
import json

from pulselake.agent import tools
from pulselake.agent.core import HealthAgent
from pulselake.memory.base import Memory
from pulselake.memory.local_store import LocalMemoryStore


class FakeModel:
    def __init__(self):
        self.calls = 0
        self.last_messages = None

    def chat(self, messages, specs=None):
        self.calls += 1
        self.last_messages = messages
        if self.calls == 1:
            return {"model": "fake", "content": "", "tool_calls": [
                {"id": "1", "type": "function", "function": {"name": "get_daily_metrics",
                                                             "arguments": json.dumps({"metrics": ["steps"]})}},
                {"id": "2", "type": "function", "function": {"name": "remember", "arguments": json.dumps(
                    {"kind": "preference", "content": "Prefers short answers."})}}]}
        if self.calls == 2:  # some open models write the call as text
            return {"model": "fake", "content": '{"name": "run_sql", "parameters": {"query": "drop table x"}}'}
        return {"model": "fake", "content": "You averaged 8,000 steps."}


def test_agent_runs_tools_and_remembers(tmp_path, cfg, fake_sql, today):
    sql = fake_sql({"gold_daily_health": [{"local_date": today, "steps": 8000, "synthetic_parts": ""}],
                    "gold_patterns": []})
    mem = LocalMemoryStore(str(tmp_path / "m.json"))
    mem.remember(Memory(kind="rule", content="Learned rule: You walk more at weekends.", source="pattern:a"))
    model = FakeModel()
    agent = HealthAgent(sql, cfg, mem, model, user_name="Test")
    res = agent.ask("How many steps did I do?")
    assert res.answer.startswith("You averaged")
    assert [s["tool"] for s in res.steps] == ["get_daily_metrics", "remember", "run_sql"]
    assert res.steps[2]["error"]  # the unsafe SQL was refused, not run
    assert res.charts and res.charts[0]["data"]
    assert any(m.content == "Prefers short answers." for m in mem.all_memories())
    system = model.last_messages[0]["content"]
    assert "Learned rule: You walk more at weekends." in system   # rules always in context
    assert "not a diagnosis" in system and "test data" in system      # guardrails present
    assert f"- {today}: steps 8,000" in system                         # last 3 days in context


def test_synthetic_rows_get_a_note(cfg, fake_sql, today):
    sql = fake_sql({"gold_hourly_summary": [{"hour": 11, "day_type": "workday", "avg_stress": 60, "days": 20,
                                             "is_synthetic": True}]})
    ctx = tools.ToolContext(sql, cfg, None, today)
    out = tools.call(ctx, "get_hourly_pattern", {"metric": "avg_stress"})
    assert "generated test data" in out["note"]
    assert "minute" not in " ".join(sql.queries).lower() or "silver" not in " ".join(sql.queries).lower()


def test_patterns_hide_synthetic_by_default(cfg, fake_sql, today):
    sql = fake_sql({"gold_patterns": []})
    tools.call(tools.ToolContext(sql, cfg, None, today), "get_patterns", {})
    assert "uses_synthetic" in sql.queries[-1] and "NOT coalesce(uses_synthetic" in sql.queries[-1]


def test_every_tool_has_a_spec():
    names = {s["function"]["name"] for s in tools.specs()}
    for spec_tool in ("get_hourly_pattern", "get_workouts", "get_body_trend", "get_nutrition", "get_anomalies",
                      "get_alerts", "replay_day", "get_readiness", "get_nudges"):
        assert spec_tool in names


def test_workouts_exclude_walks_unless_asked(cfg, fake_sql, today):
    sql = fake_sql({"gold_workout_summary": []})
    ctx = tools.ToolContext(sql, cfg, None, today)
    tools.call(ctx, "get_workouts", {})
    assert "exercise <> 'walking'" in sql.queries[-1]
    tools.call(ctx, "get_workouts", {"include_walks": True})
    assert "walking" not in sql.queries[-1]
