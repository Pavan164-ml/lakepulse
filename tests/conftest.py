"""Shared test helpers. Every test uses generated (synthetic) data only."""
from __future__ import annotations

import datetime as dt
import re

import numpy as np
import pandas as pd
import pytest

from pulselake.config import Config


@pytest.fixture
def cfg() -> Config:
    return Config.load()


@pytest.fixture
def daily() -> pd.DataFrame:
    """90 synthetic days with a planted pattern: short nights -> higher stress next day."""
    rng = np.random.default_rng(3)
    days = pd.date_range("2026-09-01", periods=90, freq="D")
    sleep = rng.normal(7.0, 0.9, len(days)).clip(4, 9.5)
    stress = 40 + (7 - sleep) * 6 + rng.normal(0, 3, len(days))
    weekend = days.day_of_week >= 5
    steps = rng.normal(7000, 1500, len(days)) + weekend * 3000
    workouts = (rng.random(len(days)) < 0.35).astype(int)
    df = pd.DataFrame({
        "local_date": days.date, "steps": steps.round(), "sleep_hours": sleep.round(2),
        "avg_stress": stress.round(1), "resting_hr": rng.normal(60, 2, len(days)).round(),
        "longest_sitting_min": rng.normal(110, 30, len(days)).round(), "active_hours": rng.normal(9, 1.5, len(days)).round(),
        "workouts": workouts, "workout_min": workouts * 40, "bedtime_min": rng.normal(1410, 30, len(days)).round(),
        "weekday": days.strftime("%a"), "is_weekend": weekend, "hr_alerts": 0, "min_spo2": 95.0, "avg_spo2": 97.0,
        "steps_goal_met": steps >= 6000, "sleep_goal_met": sleep >= 7, "sleep_debt_7d_hours": 1.0,
        "synthetic_parts": "", "is_synthetic": False,
    })
    return df


class FakeSql:
    """Answers tool queries with canned rows, chosen by the table name in the SQL."""

    def __init__(self, tables: dict[str, list[dict]]):
        self.tables, self.queries = tables, []

    def query(self, sql: str, params=None) -> list[dict]:
        self.queries.append(sql)
        for name, rows in self.tables.items():
            if re.search(rf"\b{name}\b", sql):
                return rows
        return []

    def execute(self, sql: str, params=None) -> None:
        self.queries.append(sql)


@pytest.fixture
def fake_sql():
    return FakeSql


@pytest.fixture
def today() -> dt.date:
    return dt.date(2026, 11, 29)
