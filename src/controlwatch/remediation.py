"""Simulated remediation.

Shows the full issue lifecycle: a control fails, the business fixes the root records,
and the next automated run confirms the fix (exceptions drop to zero). Only preventive
controls with a clear data fix are included; detective controls (C-06, C-08, C-09, C-11)
produce cases for investigators and stay open.
"""
from __future__ import annotations

from datetime import date

from .config import AS_OF

FIXES = {
    "C-01": ("Refund late fees charged on on-time payments", """
        DELETE FROM fees WHERE fee_id IN (
          SELECT f.fee_id FROM fees f JOIN card_statements s ON f.statement_id = s.statement_id
          WHERE f.fee_type = 'LATE_FEE' AND s.payment_date IS NOT NULL
            AND s.payment_date <= s.due_date AND s.amount_paid >= s.min_due)"""),
    "C-02": ("Reverse duplicate fees", """
        DELETE FROM fees WHERE fee_id NOT IN (
          SELECT min(fee_id) FROM fees GROUP BY statement_id, fee_type)"""),
    "C-03": ("Obtain retroactive second-level approval", """
        UPDATE limit_changes SET approved_by = (SELECT min(employee_id) FROM employees WHERE role = 'MANAGER')
        WHERE new_limit - old_limit > 5000 AND approved_by IS NULL"""),
    "C-04": ("Re-approve self-approved changes with an independent manager", """
        UPDATE limit_changes l SET approved_by = (
          SELECT min(employee_id) FROM employees WHERE role = 'MANAGER' AND employee_id <> l.requested_by)
        WHERE approved_by = requested_by"""),
    "C-05": ("Complete overdue KYC reviews", """
        UPDATE customers SET kyc_last_review = CAST($as_of AS DATE)
        WHERE date_diff('day', kyc_last_review, CAST($as_of AS DATE)) >
              CASE risk_rating WHEN 'HIGH' THEN 365 WHEN 'MEDIUM' THEN 730 ELSE 1095 END"""),
    "C-07": ("File late CTRs", """
        UPDATE transactions SET ctr_filed = TRUE
        WHERE channel = 'CASH' AND amount >= 10000 AND coalesce(ctr_filed, FALSE) = FALSE"""),
    "C-10": ("Reprice loans to the approved band", """
        UPDATE accounts a SET interest_rate = (
          SELECT CASE WHEN a.interest_rate < b.min_rate THEN b.min_rate ELSE b.max_rate END
          FROM customers c JOIN rate_bands b ON b.segment = c.segment AND b.product = 'LOAN'
          WHERE c.customer_id = a.customer_id)
        WHERE a.product = 'LOAN' AND EXISTS (
          SELECT 1 FROM customers c JOIN rate_bands b ON b.segment = c.segment AND b.product = 'LOAN'
          WHERE c.customer_id = a.customer_id AND (a.interest_rate < b.min_rate OR a.interest_rate > b.max_rate))"""),
    "C-12": ("Independent re-approval of manual payments", """
        UPDATE transactions t SET approved_by_employee = (
          SELECT min(employee_id) FROM employees WHERE role = 'MANAGER' AND employee_id <> t.created_by_employee)
        WHERE channel = 'MANUAL' AND amount > 25000 AND created_by_employee = approved_by_employee"""),
}


def remediate(con, control_ids=None, as_of: date = AS_OF, verbose: bool = True) -> list[str]:
    from .db import run_sql
    done = []
    for cid in control_ids or list(FIXES):
        if cid not in FIXES:
            if verbose:
                print(f"  {cid}: no automated fix (detective control; handled as an investigation case)")
            continue
        label, sql = FIXES[cid]
        run_sql(con, sql, {"as_of": as_of})
        done.append(cid)
        if verbose:
            print(f"  {cid}: {label}")
    return done
