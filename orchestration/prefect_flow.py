"""Prefect orchestration (optional).

Runs the same steps as controlwatch.pipeline as separate Prefect tasks, with retries,
logging, and an optional daily schedule.

    pip install prefect
    python orchestration/prefect_flow.py            # run once
    python orchestration/prefect_flow.py --serve    # run every weekday at 06:00
"""
from __future__ import annotations

import sys
from pathlib import Path

from prefect import flow, get_run_logger, task

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from controlwatch.config import AS_OF, EVIDENCE_DIR  # noqa: E402
from controlwatch.data_quality import run_data_quality  # noqa: E402
from controlwatch.db import connect, table_exists  # noqa: E402
from controlwatch.evidence import build_evidence  # noqa: E402
from controlwatch.fraud import run_fraud_analytics  # noqa: E402
from controlwatch.pipeline import export_for_bi  # noqa: E402
from controlwatch.run_controls import new_run_id, run_controls  # noqa: E402
from controlwatch.simulate import simulate  # noqa: E402


@task
def ensure_data():
    with connect() as con:
        if not table_exists(con, "transactions"):
            simulate(con)


@task(retries=2, retry_delay_seconds=30)
def data_quality(run_id):
    with connect() as con:
        run_data_quality(con, run_id, AS_OF)
        failed = con.execute("SELECT count(*) FROM dq_results WHERE run_id = ? AND status = 'FAIL'", [run_id]).fetchone()[0]
    get_run_logger().info("Data quality checks failing: %s", failed)


@task(retries=2, retry_delay_seconds=30)
def controls(run_id):
    with connect() as con:
        run_controls(con, AS_OF, run_id)
        return con.execute("SELECT sum(exceptions) FROM control_runs WHERE run_id = ?", [run_id]).fetchone()[0]


@task
def fraud(run_id):
    with connect() as con:
        return run_fraud_analytics(con, run_id)


@task
def evidence_and_exports(run_id):
    with connect() as con:
        build_evidence(con, run_id, EVIDENCE_DIR)
        export_for_bi(con)


@flow(name="controlwatch-daily")
def controlwatch_daily():
    run_id = new_run_id(AS_OF)
    ensure_data()
    data_quality(run_id)
    exceptions = controls(run_id)
    fraud(run_id)
    evidence_and_exports(run_id)
    get_run_logger().info("Run %s complete with %s exceptions", run_id, exceptions)
    return run_id


if __name__ == "__main__":
    if "--serve" in sys.argv:
        controlwatch_daily.serve(name="weekday-0600", cron="0 6 * * 1-5")
    else:
        controlwatch_daily()
