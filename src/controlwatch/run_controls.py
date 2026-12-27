"""Executes the controls library against the full population and stores results."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime

import pandas as pd

from .config import AS_OF
from .controls import CONTROLS, residual_risk
from .db import run_sql, write_table

RESULT_SCHEMA = """
CREATE TABLE IF NOT EXISTS control_runs (
    run_id VARCHAR, run_ts TIMESTAMP, as_of DATE, control_id VARCHAR, population BIGINT,
    exceptions BIGINT, exception_rate DOUBLE, tolerance_rate DOUBLE, status VARCHAR,
    inherent_risk VARCHAR, residual_risk VARCHAR, impact_amount DOUBLE, runtime_ms DOUBLE);
CREATE TABLE IF NOT EXISTS control_exceptions (
    run_id VARCHAR, control_id VARCHAR, record_key VARCHAR, impact_amount DOUBLE, details VARCHAR);
"""


def new_run_id(as_of: date) -> str:
    return f"RUN-{as_of:%Y%m%d}-{datetime.now():%H%M%S%f}"[:-3]


def publish_library(con) -> None:
    rows = [{k: v for k, v in asdict(c).items()} for c in CONTROLS]
    write_table(con, "control_library", pd.DataFrame(rows))


def rate_status(exceptions: int, population: int, tolerance: float) -> str:
    if exceptions == 0:
        return "PASS"
    rate = exceptions / population if population else 1.0
    return "WARN" if rate <= tolerance else "FAIL"


def run_controls(con, as_of: date = AS_OF, run_id: str | None = None, verbose: bool = True) -> str:
    run_id = run_id or new_run_id(as_of)
    con.execute(RESULT_SCHEMA)
    publish_library(con)
    params = {"as_of": as_of}
    run_ts = datetime.now()
    for c in CONTROLS:
        t0 = datetime.now()
        population = run_sql(con, c.population_sql, params).fetchone()[0]
        exc = run_sql(con, c.exception_sql, params).fetch_df()
        exc["record_key"] = exc["record_key"].astype(str)
        n_exc = len(exc)
        status = rate_status(n_exc, population, c.tolerance_rate)
        impact = float(exc["impact_amount"].fillna(0).sum()) if n_exc else 0.0
        ms = (datetime.now() - t0).total_seconds() * 1000
        con.execute(
            "INSERT INTO control_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [run_id, run_ts, as_of, c.control_id, population, n_exc,
             n_exc / population if population else 0.0, c.tolerance_rate, status,
             c.inherent_risk, residual_risk(c.inherent_risk, status), impact, ms])
        if n_exc:
            exc.insert(0, "control_id", c.control_id)
            exc.insert(0, "run_id", run_id)
            con.register("_exc", exc[["run_id", "control_id", "record_key", "impact_amount", "details"]])
            con.execute("INSERT INTO control_exceptions SELECT * FROM _exc")
            con.unregister("_exc")
        if verbose:
            print(f"  {c.control_id} {c.name:<40} population={population:>6,}  exceptions={n_exc:>3}  {status}")
    return run_id
