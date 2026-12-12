"""Optional: log the agent to MLflow / Unity Catalog so it can run on a Model Serving endpoint.

Only needed if you set ``agent.mode: serving``. Free Edition limits serving endpoints, which is
why the App runs the agent itself by default. This job registers ``<catalog>.<schema>.pulselake_agent``;
then create a serving endpoint for it (UI: Serving > Create, or databricks.agents.deploy).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0]))
sys.path.insert(0, HERE)
from _bootstrap import add_src  # noqa: E402

add_src()

import mlflow  # noqa: E402
from mlflow.models.resources import DatabricksServingEndpoint, DatabricksSQLWarehouse  # noqa: E402

from pulselake.config import parse_job_args  # noqa: E402

if __name__ == "__main__":
    cfg, extra = parse_job_args()
    root = os.path.abspath(os.path.join(HERE, ".."))
    mlflow.set_registry_uri("databricks-uc")
    resources = [DatabricksServingEndpoint(endpoint_name=cfg["llm"]["endpoint"])]
    if cfg["llm"].get("fallback_endpoint"):
        resources.append(DatabricksServingEndpoint(endpoint_name=cfg["llm"]["fallback_endpoint"]))
    if extra.get("warehouse_id"):
        resources.append(DatabricksSQLWarehouse(warehouse_id=extra["warehouse_id"]))
    with mlflow.start_run(run_name="pulselake_agent"):
        info = mlflow.pyfunc.log_model(
            name="agent",
            python_model=os.path.join(root, "src", "pulselake", "agent", "responses_agent.py"),
            code_paths=[os.path.join(root, "src", "pulselake")],
            artifacts={"config": os.path.join(root, "conf", "config.yml")},
            pip_requirements=["databricks-sdk", "openai", "pyyaml", "pandas", "mlflow>=3.1"],
            resources=resources,
            registered_model_name=cfg.table("pulselake_agent"))
    print("registered:", cfg.table("pulselake_agent"), info.model_uri)
