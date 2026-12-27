"""End-to-end pipeline: simulate -> data quality -> controls -> fraud analytics -> evidence -> BI export.

    python -m controlwatch.pipeline            # reuse existing data if present
    python -m controlwatch.pipeline --fresh    # regenerate the synthetic bank first
"""
from __future__ import annotations

import argparse
import time
from datetime import date

from .config import AS_OF, DB_PATH, EVIDENCE_DIR, EXPORT_DIR, SEED
from .data_quality import run_data_quality
from .db import connect, table_exists
from .evidence import build_evidence
from .fraud import run_fraud_analytics
from .remediation import remediate
from .run_controls import new_run_id, run_controls
from .simulate import simulate

EXPORT_TABLES = ["customers", "accounts", "transactions", "card_statements", "fees", "limit_changes",
                 "employees", "employee_access_log", "employee_relations", "rate_bands", "control_library",
                 "control_runs", "control_exceptions", "dq_results", "fraud_alerts", "employee_risk", "issues"]


def export_for_bi(con, out_dir=EXPORT_DIR) -> None:
    """CSV extracts for Power BI / Tableau and for the SAS versions of the controls."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for t in EXPORT_TABLES:
        if table_exists(con, t):
            con.execute(f"COPY (SELECT * FROM {t}) TO '{(out_dir / f'{t}.csv').as_posix()}' (HEADER, DELIMITER ',')")


def step(label):
    print(f"\n== {label}")
    return time.time()


def run_pipeline(fresh: bool = False, as_of: date = AS_OF, seed: int = SEED, use_llm: bool = True,
                 db_path=DB_PATH, remediate_ids: list[str] | None = None) -> str:
    con = connect(path=db_path)
    try:
        if fresh or not table_exists(con, "transactions"):
            step("1. Generate synthetic bank")
            for t in ["control_runs", "control_exceptions", "dq_results", "dq_failures", "issues"]:
                con.execute(f"DROP TABLE IF EXISTS {t}")
            simulate(con, seed=seed, as_of=as_of)
        if remediate_ids is not None:
            step("1b. Apply remediation")
            remediate(con, remediate_ids or None, as_of)
        run_id = new_run_id(as_of)
        print(f"\nRun id: {run_id}  (business date {as_of})")
        step("2. Data quality checks")
        run_data_quality(con, run_id, as_of)
        step("3. Automated controls (full population)")
        run_controls(con, as_of, run_id)
        step("4. Fraud and conduct analytics")
        run_fraud_analytics(con, run_id)
        step("5. Evidence packs and issue drafts")
        build_evidence(con, run_id, EVIDENCE_DIR, use_llm=use_llm)
        step("6. Export CSVs for BI tools and SAS")
        export_for_bi(con)
        print(f"  Wrote {EXPORT_DIR}")

        s = con.execute("""
            SELECT count(*), sum(CASE WHEN status = 'PASS' THEN 1 ELSE 0 END), sum(exceptions), sum(impact_amount)
            FROM control_runs WHERE run_id = ?""", [run_id]).fetchone()
        print(f"\nDone. {s[0]} controls tested, {s[1]} passed, {s[2]} exceptions, "
              f"${s[3]:,.2f} estimated impact.\nOpen the dashboard: streamlit run app/streamlit_app.py")
        return run_id
    finally:
        con.close()


def main():
    p = argparse.ArgumentParser(description="Run the ControlWatch pipeline.")
    p.add_argument("--fresh", action="store_true", help="regenerate the synthetic bank")
    p.add_argument("--as-of", type=date.fromisoformat, default=AS_OF, help="business date (YYYY-MM-DD)")
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--remediate", nargs="?", const="ALL", default=None,
                   help="apply simulated fixes before the run: ALL or a comma list such as C-01,C-07")
    p.add_argument("--no-llm", action="store_true", help="use template issue drafts even if an API key is set")
    a = p.parse_args()
    ids = None if a.remediate is None else ([] if a.remediate == "ALL" else a.remediate.split(","))
    run_pipeline(fresh=a.fresh, as_of=a.as_of, seed=a.seed, use_llm=not a.no_llm, remediate_ids=ids)


if __name__ == "__main__":
    main()
