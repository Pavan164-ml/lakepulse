"""Talking to a Databricks-hosted model.

Databricks Foundation Model APIs speak the OpenAI chat-completions format, so we use the
``openai`` Python client pointed at your workspace. No outside AI provider is involved:
requests go to ``https://<your-workspace>/serving-endpoints`` and are billed (or free-tier
metered) by Databricks. Switch models by changing ``llm.endpoint`` in conf/config.yml.
"""
from __future__ import annotations

import logging
from typing import Any, Protocol

log = logging.getLogger(__name__)


class ChatModel(Protocol):
    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict: ...


class DatabricksChatModel:
    """Calls a serving endpoint; falls back to a second endpoint if the first one fails."""

    def __init__(self, endpoint: str, fallback_endpoint: str | None = None, temperature: float = 0.2,
                 max_tokens: int = 1500, client=None):
        self.endpoint = endpoint
        self.fallback_endpoint = fallback_endpoint
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._client = client

    @classmethod
    def from_config(cls, cfg) -> "DatabricksChatModel":
        llm = cfg["llm"]
        return cls(llm["endpoint"], llm.get("fallback_endpoint"), llm.get("temperature", 0.2),
                   llm.get("max_tokens", 1500))

    @property
    def client(self):
        if self._client is None:
            from databricks.sdk import WorkspaceClient

            # Uses the app's / job's / your CLI profile's Databricks identity. No API key to manage.
            self._client = WorkspaceClient().serving_endpoints.get_open_ai_client()
        return self._client

    def _call(self, endpoint: str, messages: list[dict], tools: list[dict] | None) -> dict:
        kwargs: dict[str, Any] = {"model": endpoint, "messages": messages, "temperature": self.temperature,
                                  "max_tokens": self.max_tokens}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        resp = self.client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        out: dict[str, Any] = {"role": "assistant", "content": msg.content or "", "model": endpoint}
        if getattr(msg, "tool_calls", None):
            out["tool_calls"] = [{"id": tc.id, "type": "function",
                                  "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}}
                                 for tc in msg.tool_calls]
        return out

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        try:
            return self._call(self.endpoint, messages, tools)
        except Exception as exc:  # endpoint missing, rate limited, quota reached...
            if not self.fallback_endpoint:
                raise
            log.warning("LLM endpoint %s failed (%s); trying %s", self.endpoint, exc, self.fallback_endpoint)
            return self._call(self.fallback_endpoint, messages, tools)
