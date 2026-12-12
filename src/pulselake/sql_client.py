"""One small interface for running SQL, with two implementations.

* ``SparkSqlClient``     - inside jobs, notebooks and local tests (uses a SparkSession).
* ``WarehouseSqlClient`` - inside the Databricks App, which has no Spark; it calls the SQL
  warehouse through the Databricks SDK's Statement Execution API.

Both take named parameters written as ``:name`` in the SQL, so the same query text works in both.
"""
from __future__ import annotations

import datetime as dt
import decimal
from typing import Any, Protocol


class SqlClient(Protocol):
    def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict]: ...

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None: ...


def _plain(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        return float(v)
    return v


class SparkSqlClient:
    def __init__(self, spark):
        self.spark = spark

    def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict]:
        rows = self.spark.sql(sql, args=params or None).collect()
        return [{k: _plain(v) for k, v in r.asDict().items()} for r in rows]

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        self.spark.sql(sql, args=params or None)


class WarehouseSqlClient:
    """Runs SQL on a Databricks SQL warehouse. In a Databricks App the SDK picks up the app's identity."""

    def __init__(self, warehouse_id: str, workspace_client=None, wait_timeout: str = "50s"):
        from databricks.sdk import WorkspaceClient

        self.w = workspace_client or WorkspaceClient()
        self.warehouse_id = warehouse_id
        self.wait_timeout = wait_timeout

    @staticmethod
    def _param(name: str, value: Any):
        from databricks.sdk.service.sql import StatementParameterListItem

        if value is None:
            return StatementParameterListItem(name=name, value=None, type="STRING")
        if isinstance(value, bool):
            return StatementParameterListItem(name=name, value=str(value).lower(), type="BOOLEAN")
        if isinstance(value, int):
            return StatementParameterListItem(name=name, value=str(value), type="BIGINT")
        if isinstance(value, float):
            return StatementParameterListItem(name=name, value=str(value), type="DOUBLE")
        if isinstance(value, dt.datetime):
            return StatementParameterListItem(name=name, value=value.isoformat(sep=" "), type="TIMESTAMP")
        if isinstance(value, dt.date):
            return StatementParameterListItem(name=name, value=value.isoformat(), type="DATE")
        return StatementParameterListItem(name=name, value=str(value), type="STRING")

    def _run(self, sql: str, params: dict[str, Any] | None):
        from databricks.sdk.service.sql import Disposition, Format, StatementState

        resp = self.w.statement_execution.execute_statement(
            statement=sql, warehouse_id=self.warehouse_id, wait_timeout=self.wait_timeout,
            parameters=[self._param(k, v) for k, v in (params or {}).items()] or None,
            disposition=Disposition.INLINE, format=Format.JSON_ARRAY)
        while resp.status and resp.status.state in (StatementState.PENDING, StatementState.RUNNING):
            resp = self.w.statement_execution.get_statement(resp.statement_id)
        if resp.status and resp.status.state != StatementState.SUCCEEDED:
            msg = resp.status.error.message if resp.status.error else resp.status.state
            raise RuntimeError(f"SQL failed: {msg}")
        return resp

    def query(self, sql: str, params: dict[str, Any] | None = None) -> list[dict]:
        resp = self._run(sql, params)
        if not resp.manifest or not resp.manifest.schema:
            return []
        cols = [(c.name, (c.type_name.value if c.type_name else "STRING")) for c in resp.manifest.schema.columns]
        rows: list[list] = list(resp.result.data_array or []) if resp.result else []
        chunk = resp.result.next_chunk_index if resp.result else None
        while chunk is not None:
            part = self.w.statement_execution.get_statement_result_chunk_n(resp.statement_id, chunk)
            rows.extend(part.data_array or [])
            chunk = part.next_chunk_index
        return [{name: _convert(v, t) for (name, t), v in zip(cols, r)} for r in rows]

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        self._run(sql, params)


def _convert(v: Any, type_name: str) -> Any:
    """The JSON_ARRAY format returns strings; turn them back into Python values."""
    if v is None:
        return None
    t = type_name.upper()
    try:
        if t in ("INT", "LONG", "SHORT", "BYTE", "BIGINT"):
            return int(v)
        if t in ("DOUBLE", "FLOAT", "DECIMAL"):
            return float(v)
        if t == "BOOLEAN":
            return str(v).lower() == "true"
        if t == "DATE":
            return dt.date.fromisoformat(v)
        if t == "TIMESTAMP":
            return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return v
    return v
