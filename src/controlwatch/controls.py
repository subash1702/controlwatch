"""Controls library.

Each control is a testable statement of policy. It defines:
  * population_sql: how many records the control applies to (the denominator)
  * exception_sql:  the records that breach the policy, as
                    (record_key, impact_amount, details)

Controls run against 100% of the population rather than a sample, which is the core
value of control automation over manual sample-based testing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

RISK_LEVELS = ["Low", "Medium", "High"]


@dataclass(frozen=True)
class Control:
    control_id: str
    name: str
    category: str
    product: str
    policy: str
    owner: str
    inherent_risk: str
    risk_statement: str
    remediation: str
    population_sql: str
    exception_sql: str
    tolerance_rate: float = 0.0  # exception rate tolerated before the control is rated FAIL
    frequency: str = "Daily"
    key_type: str = field(default="record")


CONTROLS: list[Control] = [
    Control(
        "C-01", "Late fee accuracy", "Fee accuracy", "Cards",
        "A late fee may be charged only when the minimum payment was not received by the due date.",
        "Card Operations", "High",
        "Customers are charged fees they do not owe, creating refund liability and UDAAP/conduct risk.",
        "Refund affected customers; fix the fee engine's payment-date logic and add a pre-posting check.",
        "SELECT count(*) FROM fees WHERE fee_type = 'LATE_FEE'",
        """
        SELECT f.fee_id AS record_key, f.amount AS impact_amount,
               concat('Statement ', s.statement_id, ' due ', s.due_date, ', paid ', s.payment_date,
                      ' ($', s.amount_paid, ' vs minimum $', s.min_due, ')') AS details
        FROM fees f JOIN card_statements s ON f.statement_id = s.statement_id
        WHERE f.fee_type = 'LATE_FEE'
          AND s.payment_date IS NOT NULL
          AND s.payment_date <= s.due_date
          AND s.amount_paid >= s.min_due
        """,
        tolerance_rate=0.001,
    ),
    Control(
        "C-02", "Duplicate fee prevention", "Fee accuracy", "Cards",
        "Each fee type may be charged at most once per statement.",
        "Card Operations", "Medium",
        "Duplicate charges overstate fee income and harm customers.",
        "Reverse duplicate fees and add a uniqueness constraint on (statement, fee type) in the fee engine.",
        "SELECT count(DISTINCT statement_id) FROM fees",
        """
        SELECT statement_id AS record_key, sum(amount) - min(amount) AS impact_amount,
               concat(count(*), ' ', fee_type, ' charges on one statement') AS details
        FROM fees GROUP BY statement_id, fee_type HAVING count(*) > 1
        """,
        tolerance_rate=0.001,
    ),
    Control(
        "C-03", "Credit limit increase approval", "Authorization", "Cards",
        "Credit limit increases above $5,000 require documented second-level approval.",
        "Credit Risk", "High",
        "Unapproved credit exposure may exceed the customer's risk appetite.",
        "Retroactively review the increases; enforce a mandatory approver field for increases above $5,000.",
        "SELECT count(*) FROM limit_changes WHERE new_limit - old_limit > 5000",
        """
        SELECT change_id AS record_key, new_limit - old_limit AS impact_amount,
               concat('Account ', account_id, ': limit ', old_limit, ' -> ', new_limit,
                      ' requested by ', requested_by, ' with no approver') AS details
        FROM limit_changes
        WHERE new_limit - old_limit > 5000 AND approved_by IS NULL
        """,
    ),
    Control(
        "C-04", "Limit change segregation of duties", "Segregation of duties", "Cards",
        "The person who requests a credit limit change may not approve it.",
        "Credit Risk", "High",
        "Self-approval bypasses the four-eyes principle and enables fraud or error.",
        "Block self-approval in the workflow tool and review the affected approvers' access.",
        "SELECT count(*) FROM limit_changes WHERE approved_by IS NOT NULL",
        """
        SELECT change_id AS record_key, new_limit - old_limit AS impact_amount,
               concat('Account ', account_id, ': ', requested_by, ' requested and approved a ',
                      new_limit - old_limit, ' increase') AS details
        FROM limit_changes WHERE approved_by = requested_by
        """,
    ),
    Control(
        "C-05", "KYC periodic review", "KYC / CDD", "All",
        "Customer due diligence must be refreshed every 12 months (high risk), 24 months (medium) or 36 months (low).",
        "KYC Operations", "High",
        "Stale customer information weakens AML monitoring and breaches BSA/CDD expectations.",
        "Prioritize overdue high-risk reviews; add automated reminders 60 days before the due date.",
        "SELECT count(*) FROM customers",
        """
        SELECT customer_id AS record_key, CAST(NULL AS DOUBLE) AS impact_amount,
               concat(risk_rating, ' risk; last review ', kyc_last_review, ' (',
                      date_diff('day', kyc_last_review, CAST($as_of AS DATE)), ' days ago)') AS details
        FROM customers
        WHERE date_diff('day', kyc_last_review, CAST($as_of AS DATE)) >
              CASE risk_rating WHEN 'HIGH' THEN 365 WHEN 'MEDIUM' THEN 730 ELSE 1095 END
        """,
    ),
    Control(
        "C-06", "Dormant account reactivation", "Fraud prevention", "Deposits",
        "Debits above $5,000 on an account inactive for 180+ days require customer verification.",
        "Deposit Operations", "Medium",
        "Dormant accounts are a common target for account takeover and internal fraud.",
        "Add a hold-and-verify step on first large debit after dormancy; review the listed transfers.",
        """
        SELECT count(*) FROM transactions t JOIN accounts a ON t.account_id = a.account_id
        WHERE a.product = 'DEPOSIT' AND t.direction = 'DEBIT' AND t.amount > 5000
        """,
        """
        WITH t AS (
            SELECT t.txn_id, t.account_id, t.txn_ts, t.amount, t.direction,
                   lag(t.txn_ts) OVER (PARTITION BY t.account_id ORDER BY t.txn_ts) AS prev_ts
            FROM transactions t JOIN accounts a ON t.account_id = a.account_id
            WHERE a.product = 'DEPOSIT')
        SELECT txn_id AS record_key, amount AS impact_amount,
               concat('Account ', account_id, ' inactive ', date_diff('day', prev_ts, txn_ts),
                      ' days, then debit on ', CAST(txn_ts AS DATE)) AS details
        FROM t
        WHERE direction = 'DEBIT' AND amount > 5000 AND prev_ts IS NOT NULL
          AND date_diff('day', prev_ts, txn_ts) >= 180
        """,
    ),
    Control(
        "C-07", "Currency transaction reporting", "Regulatory reporting", "Deposits",
        "Cash transactions of $10,000 or more must have a Currency Transaction Report (CTR) filed.",
        "BSA/AML Compliance", "High",
        "Missing CTRs are a direct Bank Secrecy Act violation and can lead to civil money penalties.",
        "File late CTRs immediately; add a hard stop in the teller system until the CTR is captured.",
        "SELECT count(*) FROM transactions WHERE channel = 'CASH' AND amount >= 10000",
        """
        SELECT txn_id AS record_key, amount AS impact_amount,
               concat('Cash ', direction, ' of $', amount, ' on ', CAST(txn_ts AS DATE),
                      ' (account ', account_id, ') without CTR') AS details
        FROM transactions
        WHERE channel = 'CASH' AND amount >= 10000 AND coalesce(ctr_filed, FALSE) = FALSE
        """,
    ),
    Control(
        "C-08", "Employee access to related customers", "Conflict of interest", "All",
        "Employees may not access accounts of customers they are related to.",
        "HR and Conduct Risk", "Medium",
        "Access to relatives' accounts creates insider fraud and privacy risk.",
        "Investigate each access; add the relationship register to the access-control system.",
        "SELECT count(*) FROM employee_access_log",
        """
        SELECT l.log_id AS record_key, CAST(NULL AS DOUBLE) AS impact_amount,
               concat(l.employee_id, ' accessed related customer ', l.customer_id, ' (', r.relation,
                      ') on ', l.access_ts, ' action ', l.action) AS details
        FROM employee_access_log l
        JOIN employee_relations r ON l.employee_id = r.employee_id AND l.customer_id = r.customer_id
        """,
    ),
    Control(
        "C-09", "Closed account activity", "Account lifecycle", "Deposits and Cards",
        "No transactions may post to an account after its closure date.",
        "Deposit Operations", "Medium",
        "Postings to closed accounts indicate broken closure processing or misuse.",
        "Reverse or reroute postings; fix closure status propagation to the posting engine.",
        """
        SELECT count(*) FROM transactions t JOIN accounts a ON t.account_id = a.account_id
        WHERE a.status = 'CLOSED'
        """,
        """
        SELECT t.txn_id AS record_key, t.amount AS impact_amount,
               concat('Account ', a.account_id, ' closed ', a.closed_date, '; ', t.channel,
                      ' transaction on ', CAST(t.txn_ts AS DATE)) AS details
        FROM transactions t JOIN accounts a ON t.account_id = a.account_id
        WHERE a.status = 'CLOSED' AND CAST(t.txn_ts AS DATE) > a.closed_date
        """,
    ),
    Control(
        "C-10", "Loan pricing within approved band", "Pricing", "Loans",
        "Loan interest rates must fall within the approved rate band for the customer segment.",
        "Lending", "Medium",
        "Off-band pricing causes revenue leakage (below band) or fair-lending exposure (above band).",
        "Reprice or document exceptions with approval; lock rate entry to the band in origination.",
        "SELECT count(*) FROM accounts WHERE product = 'LOAN'",
        """
        SELECT a.account_id AS record_key,
               round(a.balance * CASE WHEN a.interest_rate < b.min_rate THEN b.min_rate - a.interest_rate
                                      ELSE a.interest_rate - b.max_rate END / 100, 2) AS impact_amount,
               concat(c.segment, ' loan at ', a.interest_rate, '% vs band ', b.min_rate, '-', b.max_rate,
                      '% on balance $', a.balance) AS details
        FROM accounts a
        JOIN customers c ON a.customer_id = c.customer_id
        JOIN rate_bands b ON b.segment = c.segment AND b.product = 'LOAN'
        WHERE a.product = 'LOAN' AND (a.interest_rate < b.min_rate OR a.interest_rate > b.max_rate)
        """,
    ),
    Control(
        "C-11", "Cash structuring detection", "AML monitoring", "Deposits",
        "Three or more cash deposits between $8,000 and $10,000 within 7 days, totaling over $10,000, must be reviewed for structuring.",
        "BSA/AML Compliance", "High",
        "Structuring to avoid CTR thresholds is a federal crime; unmonitored patterns risk missed SARs.",
        "Open AML cases for the listed customers and assess SAR filing.",
        """
        SELECT count(DISTINCT a.customer_id) FROM transactions t
        JOIN accounts a ON t.account_id = a.account_id WHERE t.channel = 'CASH'
        """,
        """
        WITH cash AS (
            SELECT a.customer_id, t.txn_id, t.txn_ts, t.amount
            FROM transactions t JOIN accounts a ON t.account_id = a.account_id
            WHERE t.channel = 'CASH' AND t.direction = 'CREDIT' AND t.amount >= 8000 AND t.amount < 10000),
        win AS (
            SELECT c1.customer_id, c1.txn_id, count(*) AS n, sum(c2.amount) AS total
            FROM cash c1 JOIN cash c2
              ON c1.customer_id = c2.customer_id
             AND c2.txn_ts BETWEEN c1.txn_ts - INTERVAL 7 DAY AND c1.txn_ts
            GROUP BY c1.customer_id, c1.txn_id)
        SELECT customer_id AS record_key, max(total) AS impact_amount,
               concat(max(n), ' cash deposits of $8k-$10k within 7 days totaling $', round(max(total), 2)) AS details
        FROM win WHERE n >= 3 AND total > 10000 GROUP BY customer_id
        """,
    ),
    Control(
        "C-12", "Manual payment maker-checker", "Segregation of duties", "Payments",
        "Manual payments above $25,000 must be approved by someone other than the creator.",
        "Payment Operations", "High",
        "A single employee can move large sums without independent review.",
        "Recall or confirm the payments; enforce maker-checker in the payment system.",
        "SELECT count(*) FROM transactions WHERE channel = 'MANUAL' AND amount > 25000",
        """
        SELECT txn_id AS record_key, amount AS impact_amount,
               concat('Manual ', direction, ' of $', amount, ' on ', CAST(txn_ts AS DATE),
                      ' created and approved by ', created_by_employee) AS details
        FROM transactions
        WHERE channel = 'MANUAL' AND amount > 25000 AND created_by_employee = approved_by_employee
        """,
    ),
]

CONTROLS_BY_ID = {c.control_id: c for c in CONTROLS}


def residual_risk(inherent: str, status: str) -> str:
    """A control that operates effectively lowers risk by one level; a failing one does not."""
    if status == "PASS":
        return RISK_LEVELS[max(RISK_LEVELS.index(inherent) - 1, 0)]
    return inherent
