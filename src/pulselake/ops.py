"""Job run log (Q2): each Python job step records how long it ran, so you can see compute use and
skip optional steps when a day's budget is nearly spent."""
from __future__ import annotations

import datetime as dt
import time
from contextlib import contextmanager

RUNS_SCHEMA = "job string, step string, started_at timestamp, seconds double, status string"


def over_budget(seconds_today: float, cfg) -> bool:
    """True when today's logged job time passes ``ops.daily_minutes_budget`` (0 or unset = no limit)."""
    budget = float(cfg.get("ops.daily_minutes_budget", 0) or 0)
    return bool(budget) and seconds_today / 60 >= budget


@contextmanager
def logged(spark, cfg, job: str, step: str):
    """Time a step and append a row to ``job_runs``, also when the step fails."""
    started, t0, status = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None), time.time(), "ok"
    try:
        yield
    except BaseException:
        status = "failed"
        raise
    finally:
        try:
            row = [(job, step, started, round(time.time() - t0, 1), status)]
            spark.createDataFrame(row, RUNS_SCHEMA).write.mode("append").format("delta").saveAsTable(cfg.table("job_runs"))
        except Exception as exc:  # logging must never fail the job
            print(f"[ops] could not log run: {exc}")
