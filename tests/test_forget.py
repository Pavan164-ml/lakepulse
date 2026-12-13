import pytest

from pulselake import forget


def test_statements_cover_dates_metrics_and_skip_what_cannot_apply(cfg):
    tables = {"gold_daily_health": {"local_date", "steps"}, "gold_weekly_health": {"week_start"},
              "bronze_samsung": {"metric", "record"}, "bronze_samsung_json": {"metric", "payload"},
              "dim_other": {"x"}}
    by_range = {n: d for n, _c, d in forget.statements(tables, cfg, "2026-01-01", "2026-01-31")}
    assert set(by_range) == {"bronze_samsung", "gold_daily_health", "gold_weekly_health"}  # JSON and dim skipped
    assert "local_date >= DATE'2026-01-01'" in by_range["gold_daily_health"]
    by_metric = {n: d for n, _c, d in forget.statements(tables, cfg, metric="heart_rate")}
    assert set(by_metric) == {"bronze_samsung", "bronze_samsung_json"}
    assert "metric = 'heart_rate'" in by_metric["bronze_samsung_json"]


def test_statements_reject_injection(cfg):
    with pytest.raises(ValueError):
        forget.statements({"t": {"local_date"}}, cfg, metric="x'; drop table y; --")
    with pytest.raises(ValueError):
        forget.statements({"t": {"local_date"}}, cfg, start="2026-01-01' or 1=1")


def test_over_budget_only_when_a_budget_is_set(cfg):
    from pulselake import ops
    assert not ops.over_budget(10_000, cfg)  # default: no limit
    cfg.data.setdefault("ops", {})["daily_minutes_budget"] = 30
    assert ops.over_budget(31 * 60, cfg) and not ops.over_budget(29 * 60, cfg)
