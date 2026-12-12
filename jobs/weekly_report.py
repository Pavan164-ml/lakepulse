"""Weekly job (Monday morning): build last week's PDF and save it to the reports volume."""
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(globals().get("__file__") or sys.argv[0])))
from _bootstrap import add_src  # noqa: E402

add_src()

from pulselake.agent.llm import DatabricksChatModel  # noqa: E402
from pulselake.config import parse_job_args  # noqa: E402
from pulselake.report.weekly_pdf import build_weekly_report, last_complete_week  # noqa: E402
from pulselake.spark_utils import get_spark  # noqa: E402
from pulselake.sql_client import SparkSqlClient  # noqa: E402

if __name__ == "__main__":
    cfg, extra = parse_job_args()
    today = dt.datetime.now(ZoneInfo(cfg.get("report.timezone", "Asia/Kolkata"))).date()
    week = dt.date.fromisoformat(extra["week_start"]) if extra.get("week_start") else last_complete_week(today)
    os.makedirs(cfg.reports_path, exist_ok=True)
    tmp = f"/tmp/pulselake_week_{week}.pdf"  # build locally, then copy (PDF writers seek, volumes prefer streams)
    llm = DatabricksChatModel.from_config(cfg) if cfg.get("report.use_llm_summary", True) else None
    build_weekly_report(SparkSqlClient(get_spark()), cfg, tmp, week_start=week, llm=llm, today=today,
                        name=extra.get("name", ""))
    out = f"{cfg.reports_path}/pulselake_week_{week}.pdf"
    with open(tmp, "rb") as src, open(out, "wb") as dst:
        dst.write(src.read())
    print("report saved:", out)
