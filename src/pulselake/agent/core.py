"""The agent loop: question in, answer + charts out, with memory.

    agent = HealthAgent(sql, cfg, memory, llm)
    result = agent.ask("How did I sleep this week?", conversation_id="abc")
    result.answer   # text
    result.charts   # [{"title", "type", "x", "y", "color", "data"}] for the UI to draw
    result.steps    # which tools ran, for transparency

It is plain Python with no web framework, so the Databricks App, a notebook, a job or the optional
Model Serving wrapper (responses_agent.py) all reuse it.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import uuid
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from pulselake.agent import guardrails, prompts, tools, tracing
from pulselake.memory.base import Turn


@dataclass
class AgentResult:
    answer: str
    conversation_id: str
    charts: list[dict] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)
    model: str | None = None
    guardrail_hits: list[str] = field(default_factory=list)


_INLINE_CALL = re.compile(r"\{\s*\"(?:name|function)\"\s*:.*\}", re.S)


def _inline_tool_call(content: str) -> dict | None:
    """Some open models write the tool call as JSON text instead of a structured call. Accept that too."""
    m = _INLINE_CALL.search(content or "")
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    name = obj.get("name") or obj.get("function")
    args = obj.get("parameters") or obj.get("arguments") or {}
    if name not in tools.REGISTRY:
        return None
    return {"id": f"inline_{uuid.uuid4().hex[:8]}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args) if isinstance(args, dict) else str(args)}}


class HealthAgent:
    def __init__(self, sql, cfg, memory, llm, user_name: str = "the user"):
        self.sql, self.cfg, self.memory, self.llm = sql, cfg, memory, llm
        self.user_name = user_name
        self.tz = cfg.get("ingest.default_timezone", "Asia/Kolkata")

    # -------------------------------------------------------------- context
    def _today(self) -> dt.date:
        return dt.datetime.now(ZoneInfo(self.tz)).date()

    def _latest_day(self):
        try:
            rows = self.sql.query(f"SELECT max(local_date) AS d FROM {self.cfg.table('gold_daily_health')}")
            return rows[0]["d"] if rows else None
        except Exception:
            return None

    def _patterns(self) -> list[dict]:
        try:
            return self.sql.query(
                f"SELECT statement, suggestion, confidence, times_confirmed FROM {self.cfg.table('gold_patterns')} "
                f"WHERE active AND NOT coalesce(uses_synthetic, false) ORDER BY times_confirmed DESC LIMIT {int(self.cfg.get('agent.patterns_in_context', 10))}")
        except Exception:
            return []

    def _recent_days(self) -> list[dict]:
        try:
            return self.sql.query(
                "SELECT local_date, steps, sleep_hours, resting_hr, avg_stress, workouts, workout_types, walks, "
                f"water_ml, synthetic_parts FROM {self.cfg.table('gold_daily_health')} "
                "ORDER BY local_date DESC LIMIT 3")
        except Exception:
            return []

    def system_prompt(self, question: str) -> str:
        mems = self.memory.recall(question, limit=int(self.cfg.get("agent.memories_in_context", 15)))
        # learned rules always come along, even when the question shares no words with them
        rules = [m for m in self.memory.all_memories() if m.kind == "rule" and m not in mems]
        mems = mems + rules[: int(self.cfg.get("agent.rules_in_context", 8))]
        return prompts.render(self.user_name, self._today(), self._latest_day() or "unknown", self.tz,
                              self.cfg["goals"], mems, self._patterns(), self._recent_days())

    # -------------------------------------------------------------- main loop
    def ask(self, question: str, conversation_id: str | None = None) -> AgentResult:
        on = bool(self.cfg.get("guardrails.enabled", True))
        verdict = guardrails.check_input(question) if on else guardrails.Verdict(question)
        hits = list(verdict.hits)
        with tracing.span("ask", "AGENT", {"question": verdict.text}) as root:
            if verdict.blocked:
                result = AgentResult(answer=verdict.text, conversation_id=conversation_id or uuid.uuid4().hex[:12])
            else:
                result = self._ask(verdict.text, conversation_id, on, hits)
            result.guardrail_hits = hits
            root.set_outputs({"answer": result.answer, "tools": [s["tool"] for s in result.steps],
                              "guardrail_hits": hits, "blocked": verdict.blocked})
            return result

    def _chat(self, messages: list[dict], specs: list[dict] | None) -> dict:
        with tracing.span("model", "CHAT_MODEL", {"messages": len(messages)}) as current:
            reply = self.llm.chat(messages, specs)
            current.set_outputs({"model": reply.get("model"),
                                 "tool_calls": [c["function"]["name"] for c in reply.get("tool_calls") or []]})
            return reply

    def _tool(self, ctx: tools.ToolContext, name: str, args) -> dict:
        with tracing.span(name, "TOOL", {"arguments": args}) as current:
            out = tools.call(ctx, name, args)
            current.set_outputs({"rows": len(out.get("data") or []), "error": out.get("error"),
                                 "note": out.get("note")})
            return out

    def _ask(self, question: str, conversation_id: str | None, guard: bool = False,
             hits: list[str] | None = None) -> AgentResult:
        cid = conversation_id or uuid.uuid4().hex[:12]
        history = self.memory.history(cid, int(self.cfg.get("agent.history_turns", 12)))
        messages: list[dict] = [{"role": "system", "content": self.system_prompt(question)}]
        messages += [{"role": t.role, "content": t.content} for t in history]
        messages.append({"role": "user", "content": question})

        latest = self._latest_day()
        today = latest if isinstance(latest, dt.date) and latest < self._today() else self._today()
        ctx = tools.ToolContext(self.sql, self.cfg, self.memory, today, cid)
        specs = tools.specs()
        result = AgentResult(answer="", conversation_id=cid)

        for _ in range(int(self.cfg.get("llm.max_tool_rounds", 6))):
            reply = self._chat(messages, specs)
            result.model = reply.get("model")
            calls = reply.get("tool_calls") or []
            if not calls:
                inline = _inline_tool_call(reply.get("content", ""))
                calls = [inline] if inline else []
            if not calls:
                result.answer = (reply.get("content") or "").strip()
                break
            messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
            for call in calls:
                name, args = call["function"]["name"], call["function"]["arguments"]
                out = self._tool(ctx, name, args)
                result.steps.append({"tool": name, "arguments": args, "rows": len(out.get("data") or []),
                                     "error": out.get("error")})
                if out.get("chart") and out.get("data"):
                    result.charts.append({**out["chart"], "data": out["data"]})
                content = tools.for_model(out)
                if guard:
                    seen = guardrails.clean_tool_text(content)
                    content = seen.text
                    if hits is not None:
                        hits.extend(seen.hits)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
        else:
            # ran out of tool rounds: ask for a final answer without tools
            reply = self._chat(messages + [{"role": "user", "content":
                                  "Answer now with what you have; say what you couldn't check."}], None)
            result.answer = (reply.get("content") or "").strip()

        if not result.answer:
            result.answer = "I couldn't produce an answer this time. Try asking in a different way."
        self.memory.add_turn(Turn(cid, "user", question))
        if guard:
            out = guardrails.check_output(result.answer)
            result.answer = out.text
            if hits is not None:
                hits.extend(out.hits)
        self.memory.add_turn(Turn(cid, "assistant", result.answer, metadata=json.dumps(
            {"steps": result.steps, "model": result.model, "charts": [
                {k: v for k, v in c.items() if k != "data"} for c in result.charts]}, default=str)))
        return result
