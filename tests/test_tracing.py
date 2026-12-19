"""Tracing is a no-op without an experiment, and records a span per model and tool call with one."""
from pulselake.agent import tracing
from pulselake.agent.core import HealthAgent
from pulselake.memory.local_store import LocalMemoryStore


class OneToolModel:
    calls = 0

    def chat(self, messages, specs=None):
        self.calls += 1
        if self.calls == 1:
            return {"model": "fake", "content": "", "tool_calls": [
                {"id": "1", "type": "function", "function": {"name": "get_goals", "arguments": "{}"}}]}
        return {"model": "fake", "content": "Done."}


def test_no_experiment_means_no_spans(monkeypatch):
    monkeypatch.delenv("MLFLOW_EXPERIMENT_ID", raising=False)
    with tracing.span("x", "TOOL") as current:
        current.set_outputs({})
    assert isinstance(current, tracing._NoSpan)


def test_one_trace_with_model_and_tool_spans(tmp_path, monkeypatch, cfg, fake_sql, today):
    import pytest

    mlflow = pytest.importorskip("mlflow")
    mlflow.set_tracking_uri((tmp_path / "mlruns").as_uri())
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    exp = mlflow.set_experiment("t").experiment_id
    monkeypatch.setenv("MLFLOW_EXPERIMENT_ID", exp)
    agent = HealthAgent(fake_sql({}), cfg, LocalMemoryStore(str(tmp_path / "m.json")), OneToolModel(), user_name="T")
    assert agent.ask("goals?").answer == "Done."
    mlflow.flush_trace_async_logging()
    trace = mlflow.get_trace(mlflow.get_last_active_trace_id())
    assert [s.name for s in trace.data.spans] == ["ask", "model", "get_goals", "model"]
