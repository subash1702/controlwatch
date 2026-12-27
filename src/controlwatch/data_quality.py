"""Data quality monitoring across six dimensions.

Each check returns (failed_rows, total_rows). Results are stored per run so the
dashboard can show a data quality score per table and its trend over time.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .config import AS_OF
from .db import run_sql


@dataclass(frozen=True)
class DQCheck:
    check_id: str
    table_name: str
    dimension: str
    description: str
    failed_sql: str
    total_sql: str
    sample_sql: str = ""


DQ_CHECKS = [
    DQCheck("DQ-01", "customers", "Completeness", "Date of birth is populated",
            "SELECT count(*) FROM customers WHERE dob IS NULL",
            "SELECT count(*) FROM customers",
            "SELECT customer_id AS record_key FROM customers WHERE dob IS NULL"),
    DQCheck("DQ-02", "transactions", "Uniqueness", "Transaction ids are unique",
            "SELECT count(*) - count(DISTINCT txn_id) FROM transactions",
            "SELECT count(*) FROM transactions",
            "SELECT txn_id AS record_key FROM transactions GROUP BY txn_id HAVING count(*) > 1"),
    DQCheck("DQ-03", "transactions", "Referential integrity", "Every transaction belongs to a known account",
            "SELECT count(*) FROM transactions t LEFT JOIN accounts a ON t.account_id = a.account_id WHERE a.account_id IS NULL",
            "SELECT count(*) FROM transactions",
            "SELECT t.txn_id AS record_key FROM transactions t LEFT JOIN accounts a ON t.account_id = a.account_id WHERE a.account_id IS NULL"),
    DQCheck("DQ-04", "transactions", "Validity", "Transaction amounts are positive",
            "SELECT count(*) FROM transactions WHERE amount <= 0",
            "SELECT count(*) FROM transactions",
            "SELECT txn_id AS record_key FROM transactions WHERE amount <= 0"),
    DQCheck("DQ-05", "transactions", "Validity", "No transactions dated after the business date",
            "SELECT count(*) FROM transactions WHERE CAST(txn_ts AS DATE) > CAST($as_of AS DATE)",
            "SELECT count(*) FROM transactions",
            "SELECT txn_id AS record_key FROM transactions WHERE CAST(txn_ts AS DATE) > CAST($as_of AS DATE)"),
    DQCheck("DQ-06", "transactions", "Timeliness", "Latest transaction load is within 2 days of the business date",
            "SELECT CASE WHEN max(txn_ts) >= CAST($as_of AS DATE) - INTERVAL 2 DAY THEN 0 ELSE 1 END FROM transactions",
            "SELECT 1"),
    DQCheck("DQ-07", "accounts", "Reconciliation", "Deposit balances equal opening balance plus net transactions",
            """
            WITH calc AS (
              SELECT a.account_id, a.balance,
                     a.opening_balance + coalesce(sum(CASE WHEN t.direction = 'CREDIT' THEN t.amount ELSE -t.amount END), 0) AS calc_balance
              FROM accounts a
              LEFT JOIN (SELECT DISTINCT * FROM transactions) t ON a.account_id = t.account_id
              WHERE a.product = 'DEPOSIT' GROUP BY a.account_id, a.balance, a.opening_balance)
            SELECT count(*) FROM calc WHERE abs(balance - calc_balance) > 0.01
            """,
            "SELECT count(*) FROM accounts WHERE product = 'DEPOSIT'",
            """
            WITH calc AS (
              SELECT a.account_id, a.balance,
                     a.opening_balance + coalesce(sum(CASE WHEN t.direction = 'CREDIT' THEN t.amount ELSE -t.amount END), 0) AS calc_balance
              FROM accounts a
              LEFT JOIN (SELECT DISTINCT * FROM transactions) t ON a.account_id = t.account_id
              WHERE a.product = 'DEPOSIT' GROUP BY a.account_id, a.balance, a.opening_balance)
            SELECT account_id AS record_key FROM calc WHERE abs(balance - calc_balance) > 0.01
            """),
    DQCheck("DQ-08", "customers", "Uniqueness", "Customer ids are unique",
            "SELECT count(*) - count(DISTINCT customer_id) FROM customers",
            "SELECT count(*) FROM customers"),
    DQCheck("DQ-09", "accounts", "Validity", "Product codes come from the approved list",
            "SELECT count(*) FROM accounts WHERE product NOT IN ('DEPOSIT', 'CARD', 'LOAN')",
            "SELECT count(*) FROM accounts"),
    DQCheck("DQ-10", "accounts", "Referential integrity", "Every account belongs to a known customer",
            "SELECT count(*) FROM accounts a LEFT JOIN customers c ON a.customer_id = c.customer_id WHERE c.customer_id IS NULL",
            "SELECT count(*) FROM accounts"),
    DQCheck("DQ-11", "card_statements", "Consistency", "Amount paid is never negative",
            "SELECT count(*) FROM card_statements WHERE amount_paid < 0",
            "SELECT count(*) FROM card_statements"),
]

DQ_SCHEMA = """
CREATE TABLE IF NOT EXISTS dq_results (
    run_id VARCHAR, run_ts TIMESTAMP, check_id VARCHAR, table_name VARCHAR, dimension VARCHAR,
    description VARCHAR, failed_rows BIGINT, total_rows BIGINT, pass_rate DOUBLE, status VARCHAR);
CREATE TABLE IF NOT EXISTS dq_failures (run_id VARCHAR, check_id VARCHAR, record_key VARCHAR);
"""


def run_data_quality(con, run_id: str, as_of: date = AS_OF, verbose: bool = True) -> None:
    con.execute(DQ_SCHEMA)
    params = {"as_of": as_of}
    run_ts = datetime.now()
    for chk in DQ_CHECKS:
        failed = int(run_sql(con, chk.failed_sql, params).fetchone()[0])
        total = int(run_sql(con, chk.total_sql, params).fetchone()[0])
        pass_rate = 1 - failed / total if total else 1.0
        status = "PASS" if failed == 0 else "FAIL"
        con.execute("INSERT INTO dq_results VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [run_id, run_ts, chk.check_id, chk.table_name, chk.dimension, chk.description,
                     failed, total, pass_rate, status])
        if failed and chk.sample_sql:
            keys = [r[0] for r in run_sql(con, chk.sample_sql, params).fetchall()]
            con.executemany("INSERT INTO dq_failures VALUES (?,?,?)", [[run_id, chk.check_id, str(k)] for k in keys])
        if verbose:
            print(f"  {chk.check_id} {chk.table_name:<16} {chk.dimension:<22} failed={failed:>3}/{total:<7,} {status}")
