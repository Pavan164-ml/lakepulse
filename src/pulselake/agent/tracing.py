"""MLflow tracing: one trace per question, with a span for each model call and tool call.

Off unless ``MLFLOW_EXPERIMENT_ID`` is set and MLflow is installed, so tests and local runs need neither.
Spans record names, arguments, timings and row counts, not the rows: note text and health rows stay out
of the traces. The question and the final answer are recorded.
"""
from __future__ import annotations

import os
from contextlib import contextmanager


class _NoSpan:
    def set_inputs(self, value) -> None:
        pass

    def set_outputs(self, value) -> None:
        pass


@contextmanager
def span(name: str, kind: str, inputs: dict | None = None):
    mlflow = None
    if os.environ.get("MLFLOW_EXPERIMENT_ID"):
        try:
            import mlflow
        except ImportError:
            mlflow = None
    if mlflow is None:
        yield _NoSpan()
        return
    with mlflow.start_span(name=name, span_type=kind) as current:
        current.set_inputs(inputs or {})
        yield current
