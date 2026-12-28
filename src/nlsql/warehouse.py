"""Warehouse executor adapter: run a query against the example's backend.

Phase-7 component. Spider 2.0-Lite examples live on three backends. This adapter routes by
`example["platform"]`:

  sqlite     — run locally through the existing executor.py (executor.ExecResult), same as BIRD.
  bigquery   — run via google-cloud-bigquery (optional dependency).
  snowflake  — run via snowflake-connector-python (optional dependency).

The gold results ship as CSVs, so only the predicted query has to run. The SQLite questions need
no warehouse at all, so the warehouse clients are optional and deliberately kept out of
requirements.txt. When a warehouse example is run without the client
library or its credentials, `execute` raises `WarehouseUnavailable` with an actionable message
rather than failing obscurely; the runner records that as the example's error.

Credentials are read from env, following config.py conventions:
  BigQuery  — GOOGLE_CLOUD_PROJECT (+ standard ADC / GOOGLE_APPLICATION_CREDENTIALS).
  Snowflake — SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PASSWORD (+ optional SNOWFLAKE_ROLE).
"""
import os

from . import executor, spider2


# The official Spider2 evaluator sets no time limit on SQLite. Some released gold queries need about
# 30s on a GitHub runner, so BIRD's 30s limit would fail right answers.
SQLITE_TIMEOUT_S = 120.0


class WarehouseUnavailable(RuntimeError):
    """A BigQuery/Snowflake example was run without its client library or credentials."""


def _need(cond, msg: str) -> None:
    if not cond:
        raise WarehouseUnavailable(msg)


def _run_bigquery(sql: str) -> executor.ExecResult:
    try:
        from google.cloud import bigquery
    except ImportError:
        raise WarehouseUnavailable(
            "BigQuery execution needs the optional 'google-cloud-bigquery' package "
            "(pip install google-cloud-bigquery). Until then this question scores 0."
        )
    _need(os.environ.get("GOOGLE_CLOUD_PROJECT"),
          "BigQuery execution needs GOOGLE_CLOUD_PROJECT set (+ ADC credentials).")
    try:
        client = bigquery.Client(project=os.environ["GOOGLE_CLOUD_PROJECT"])
        rows = [tuple(r.values()) for r in client.query(sql).result()]
        return executor.ExecResult(ok=True, rows=rows, error=None)
    except Exception as e:
        return executor.ExecResult(ok=False, rows=None, error=f"{type(e).__name__}: {e}")


def _run_snowflake(sql: str) -> executor.ExecResult:
    try:
        import snowflake.connector
    except ImportError:
        raise WarehouseUnavailable(
            "Snowflake execution needs the optional 'snowflake-connector-python' package "
            "(pip install snowflake-connector-python). Until then this question scores 0."
        )
    for var in ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_PASSWORD"):
        _need(os.environ.get(var), f"Snowflake execution needs {var} set.")
    try:
        con = snowflake.connector.connect(
            account=os.environ["SNOWFLAKE_ACCOUNT"],
            user=os.environ["SNOWFLAKE_USER"],
            password=os.environ["SNOWFLAKE_PASSWORD"],
            role=os.environ.get("SNOWFLAKE_ROLE"),
        )
        try:
            rows = [tuple(r) for r in con.cursor().execute(sql).fetchall()]
        finally:
            con.close()
        return executor.ExecResult(ok=True, rows=rows, error=None)
    except Exception as e:
        return executor.ExecResult(ok=False, rows=None, error=f"{type(e).__name__}: {e}")


def execute(sql: str, example: dict) -> executor.ExecResult:
    """Run `sql` against the example's backend. sqlite runs locally; bigquery/snowflake need
    their optional client + credentials, else raise WarehouseUnavailable."""
    platform = example.get("platform") or spider2.platform_of(example["instance_id"])
    if platform == "sqlite":
        return executor.execute(sql, str(spider2.sqlite_path(example["db"])), SQLITE_TIMEOUT_S)
    if platform == "bigquery":
        return _run_bigquery(sql)
    if platform == "snowflake":
        return _run_snowflake(sql)
    raise WarehouseUnavailable(f"unknown platform {platform!r} for {example.get('instance_id')}")


def _selfcheck():
    import tempfile
    from unittest import mock

    from . import config

    # sqlite path routes through the local executor and returns rows.
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
        config, "SPIDER2_DIR", spider2._fixture(tmp)
    ):
        res = execute("SELECT id FROM orders ORDER BY id", {"instance_id": "local001", "db": "shop"})
        assert res.ok and res.rows == [(1,), (2,)], res

    # bigquery/snowflake without the client lib -> a clear, actionable error (not a crash).
    for platform in ("bigquery", "snowflake"):
        try:
            execute("SELECT 1", {"instance_id": "x", "db": "d", "platform": platform})
            assert False, "expected WarehouseUnavailable"
        except WarehouseUnavailable as e:
            assert "optional" in str(e) or "needs" in str(e), e
    print("warehouse selfcheck ok")


if __name__ == "__main__":
    _selfcheck()
