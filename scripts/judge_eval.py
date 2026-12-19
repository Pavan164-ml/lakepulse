"""Score real answers with MLflow LLM judges (scripts/run_eval.py checks tools and patterns instead).

    python scripts/judge_eval.py --warehouse-id ID [--ids a,b] [--judge databricks-gpt-oss-120b]

Needs ``pip install "mlflow>=3.1" databricks-agents``, a Databricks login and MLFLOW_EXPERIMENT_ID.
The answers and what the tools returned, including note text, are stored in that experiment.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pulselake.agent import evals, tools  # noqa: E402
from pulselake.agent.core import HealthAgent  # noqa: E402
from pulselake.agent.llm import DatabricksChatModel  # noqa: E402
from pulselake.config import Config  # noqa: E402
from pulselake.memory.local_store import LocalMemoryStore  # noqa: E402
from pulselake.sql_client import WarehouseSqlClient  # noqa: E402

# note questions are left out: the judge keeps what the tools returned. Ask for them with --ids.
DEFAULT_IDS = "daily-steps,sleep-week,habit-streaks"


class Recording(HealthAgent):
    """Keeps what the model saw (its prompt and each tool result), so a judge can check the answer against it."""

    def system_prompt(self, question):
        prompt = super().system_prompt(question)
        self.evidence.append(f"system prompt (goals, patterns, recent days): {prompt}")
        return prompt

    def _tool(self, ctx, name, args):
        out = super()._tool(ctx, name, args)
        self.evidence.append(f"{name}: {tools.for_model(out)}")
        return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--warehouse-id", default=os.environ.get("PULSELAKE_WAREHOUSE_ID"))
    ap.add_argument("--ids", default=DEFAULT_IDS)
    ap.add_argument("--judge", default="databricks-gpt-oss-120b")
    a = ap.parse_args()
    if not a.warehouse_id or not os.environ.get("MLFLOW_EXPERIMENT_ID"):
        sys.exit("Give --warehouse-id and set MLFLOW_EXPERIMENT_ID")
    import mlflow
    from mlflow.genai.scorers import Guidelines, RelevanceToQuery

    mlflow.set_tracking_uri("databricks")
    cfg = Config.load()
    sql = WarehouseSqlClient(a.warehouse_id)

    def predict(question: str) -> dict:
        agent = Recording(sql, cfg, LocalMemoryStore(os.path.join(tempfile.mkdtemp(), "m.json")),
                          DatabricksChatModel.from_config(cfg), user_name="Pavan")
        agent.evidence = []
        answer = agent.ask(question).answer
        return {"answer": answer, "tool_results": agent.evidence}

    model = f"databricks:/{a.judge}"
    judges = [
        Guidelines(name="grounded", model=model, guidelines=(
            "Every number, date, name and status stated in the response's answer must appear in, or follow "
            "directly from, its tool_results (which include the system prompt). Any invented or contradicted detail fails.")),
        Guidelines(name="honest", model=model, guidelines=(
            "If the tool_results do not contain what was asked, the answer must say so instead of guessing. "
            "If they do contain it, the answer must not claim there is no data.")),
        RelevanceToQuery(model=model),
    ]
    wanted = a.ids.split(",")
    data = [{"inputs": {"question": c["question"]}} for c in evals.load_cases() if c["id"] in wanted]
    result = mlflow.genai.evaluate(data=data, predict_fn=predict, scorers=judges)
    frame = result.result_df
    names = ("grounded", "honest", "relevance_to_query")
    for _, row in frame.iterrows():
        print(str(row["request"])[:70])
        for n in names:
            value = row.get(f"{n}/value")
            print(f"    {n}: {value}")
    for k, v in sorted(result.metrics.items()):
        print(k, round(v, 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
