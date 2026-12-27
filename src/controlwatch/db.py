"""DuckDB connection helpers."""
from __future__ import annotations

import duckdb
import pandas as pd

from .config import DB_PATH


def connect(read_only: bool = False, path=None) -> duckdb.DuckDBPyConnection:
    db_path = path or DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), read_only=read_only)


def write_table(con, name: str, df: pd.DataFrame, date_cols: tuple[str, ...] = ()) -> None:
    """Create or replace a table from a DataFrame, casting the listed columns to DATE."""
    con.register("_cw_tmp", df)
    if date_cols:
        replace = ", ".join(f"CAST({c} AS DATE) AS {c}" for c in date_cols)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * REPLACE ({replace}) FROM _cw_tmp")
    else:
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _cw_tmp")
    con.unregister("_cw_tmp")


def run_sql(con, sql: str, params: dict | None = None):
    """Execute SQL, passing named parameters only when the query uses them."""
    used = {k: v for k, v in (params or {}).items() if f"${k}" in sql}
    return con.execute(sql, used) if used else con.execute(sql)


def table_exists(con, name: str) -> bool:
    return bool(con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]
    ).fetchone()[0])
