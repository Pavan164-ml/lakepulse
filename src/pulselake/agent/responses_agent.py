"""Optional: serve the same agent from a Databricks Model Serving endpoint.

By default the agent runs inside the Databricks App (no extra endpoint, which matters on Free Edition,
where serving endpoints are limited). If you later want the agent as an API - for your Personal OS,
a phone shortcut, or Databricks' AI Playground and evaluation tools - log this class with MLflow
(jobs/log_agent.py) and deploy it; then set ``agent.mode: serving`` so the App calls the endpoint.

The class speaks MLflow's ResponsesAgent format, which Databricks Agent tooling understands.
"""
from __future__ import annotations

import os
import uuid

import mlflow
from mlflow.pyfunc import ResponsesAgent
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse


class PulseLakeResponsesAgent(ResponsesAgent):
    def __init__(self):
        self._agent = None

    def _build(self):
        from pulselake.agent.core import HealthAgent
        from pulselake.agent.llm import DatabricksChatModel
        from pulselake.config import Config
        from pulselake.memory import build_store
        from pulselake.sql_client import WarehouseSqlClient

        cfg = Config.load(os.environ.get("PULSELAKE_CONFIG"))
        sql = WarehouseSqlClient(os.environ["PULSELAKE_WAREHOUSE_ID"])
        memory = build_store(cfg, sql)
        return HealthAgent(sql, cfg, memory, DatabricksChatModel.from_config(cfg),
                           user_name=os.environ.get("PULSELAKE_USER_NAME", "the user"))

    def predict(self, request: ResponsesAgentRequest) -> ResponsesAgentResponse:
        if self._agent is None:
            self._agent = self._build()
        msgs = [m.model_dump() if hasattr(m, "model_dump") else dict(m) for m in request.input]
        question = next((m.get("content") for m in reversed(msgs) if m.get("role") == "user"), "")
        if isinstance(question, list):  # content parts
            question = " ".join(p.get("text", "") for p in question if isinstance(p, dict))
        cid = (request.custom_inputs or {}).get("conversation_id")
        result = self._agent.ask(question, conversation_id=cid)
        return ResponsesAgentResponse(
            output=[self.create_text_output_item(result.answer, id=str(uuid.uuid4()))],
            custom_outputs={"conversation_id": result.conversation_id, "charts": result.charts,
                            "steps": result.steps})


mlflow.models.set_model(PulseLakeResponsesAgent())
