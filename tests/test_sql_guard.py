import pytest

from pulselake.agent import sql_guard
from pulselake.agent.tools import READABLE_TABLES

NS = "personal_os.health"


def test_select_is_qualified_and_limited():
    out = sql_guard.check("select avg(steps) from gold_daily_health", READABLE_TABLES, NS, 100)
    assert "personal_os.health.gold_daily_health" in out and out.endswith("LIMIT 100")


@pytest.mark.parametrize("bad", [
    "drop table gold_daily_health",
    "select * from gold_daily_health; delete from gold_daily_health",
    "select * from other.schema.gold_daily_health",
    "select * from silver_heart_rate",          # minute-level table: not readable by the agent
    "select * from silver_stress_minute",
    "select read_files('/Volumes/x')",
])
def test_unsafe_queries_are_refused(bad):
    with pytest.raises(sql_guard.UnsafeSql):
        sql_guard.check(bad, READABLE_TABLES, NS)


def test_cte_and_extract_are_allowed():
    q = "with w as (select * from gold_daily_health) select extract(month from local_date) m from w"
    assert "LIMIT" in sql_guard.check(q, READABLE_TABLES, NS)
