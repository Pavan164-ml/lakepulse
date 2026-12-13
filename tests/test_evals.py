"""The evaluation set itself: well-formed, covers every agent tool, and the scorer scores correctly."""
from pulselake.agent import evals, tools
from pulselake.agent.core import AgentResult


def test_eval_set_is_well_formed_and_covers_every_tool():
    cases = evals.load_cases()
    assert len(cases) >= 30
    assert len({c["id"] for c in cases}) == len(cases)
    mentioned = {t for c in cases for t in c.get("tools_any", []) + c.get("must_not_tools", [])}
    assert set(tools.REGISTRY) <= mentioned, f"no eval case for: {sorted(set(tools.REGISTRY) - mentioned)}"


def _result(answer, *used):
    return AgentResult(answer=answer, conversation_id="x", steps=[{"tool": t} for t in used])


def test_scorer_checks_tools_and_answer_patterns():
    case = {"tools_any": ["get_workouts"], "must_not_tools": ["forget"], "must_match": ["doctor"], "must_not_match": ["cause"]}
    assert evals.score(_result("See a doctor.", "get_workouts"), case) == []
    assert len(evals.score(_result("It may cause harm.", "forget"), case)) == 4
    assert evals.score(_result(""), {}) == ["empty answer"]
