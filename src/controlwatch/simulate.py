"""Synthetic bank generator.

Builds a small retail bank (customers, deposit / card / loan accounts, transactions,
card statements, fees, credit limit changes, employee access logs) and deliberately
plants a known number of control failures, data quality defects and fraud patterns.

Every planted problem is recorded in the ``planted_issues`` table. That gives the
project a ground truth: the tests prove each automated control finds exactly what was
planted, no more and no less (full-population testing with known recall and precision).

Normal data is generated so that it is clean *by construction* for every rule, which is
why some ranges below look deliberately bounded (e.g. normal cash deposits stay under
$7,500 so they can never look like structuring).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from .config import AS_OF, SEED
from .db import write_table

FIRST = ["Ava", "Liam", "Maya", "Noah", "Priya", "Ethan", "Sofia", "Omar", "Grace", "Lucas",
         "Aisha", "Daniel", "Chloe", "Mateo", "Hannah", "Ravi", "Emma", "Jamal", "Nina", "Owen",
         "Leah", "Arjun", "Zoe", "Samuel", "Mei", "Isaac", "Fatima", "Caleb", "Ines", "Tomas"]
LAST = ["Patel", "Nguyen", "Smith", "Garcia", "Kim", "Johnson", "Brown", "Lopez", "Chen", "Davis",
        "Okafor", "Miller", "Singh", "Wilson", "Rossi", "Murphy", "Khan", "Silva", "Cohen", "Ward"]
STREETS = ["Maple St", "Harbor Ave", "Elm Rd", "Beacon St", "Cedar Ln", "Summer St", "Park Dr",
           "Union Ave", "Hill Rd", "Bay St", "Mill Ln", "Washington St"]
CITIES = ["Boston MA", "Cambridge MA", "Quincy MA", "Newton MA", "Somerville MA", "Worcester MA"]
BRANCHES = ["Back Bay", "Downtown", "Cambridge", "Quincy", "Newton", "Operations Center"]

KYC_LIMIT_DAYS = {"HIGH": 365, "MEDIUM": 730, "LOW": 1095}
RATE_BANDS = [("RETAIL", "LOAN", 6.5, 14.0), ("PREMIER", "LOAN", 5.0, 9.5),
              ("SMALL_BUSINESS", "LOAN", 7.0, 16.0)]
LATE_FEE = 35.0


class _Pool:
    """Hands out items without replacement so planted scenarios never overlap."""

    def __init__(self, items, rng):
        self.items = list(rng.permutation(list(items)))

    def take(self, k):
        out, self.items = self.items[:k], self.items[k:]
        if len(out) < k:
            raise ValueError("Pool exhausted; increase the number of customers.")
        return out


def simulate(con, n_customers: int = 2000, n_employees: int = 60, seed: int = SEED,
             as_of: date = AS_OF, verbose: bool = True) -> dict:
    rng = np.random.default_rng(seed)
    start = as_of - timedelta(days=364)
    planted: list[tuple[str, str, str]] = []

    def plant(check_id, key, note):
        planted.append((check_id, str(key), note))

    def name():
        return f"{rng.choice(FIRST)} {rng.choice(LAST)}"

    def ts(d: date, lo_h: float = 0, hi_h: float = 24) -> datetime:
        secs = int(rng.integers(int(lo_h * 3600), int(hi_h * 3600)))
        return datetime.combine(d, time()) + timedelta(seconds=secs)

    def stratified_days(d0: date, d1: date, n: int) -> list[date]:
        """n dates spread evenly across [d0, d1] with jitter, so gaps stay short."""
        span = max((d1 - d0).days, 1)
        return [d0 + timedelta(days=int(span * (k + rng.random()) / n)) for k in range(n)]

    # ------------------------------------------------------------------ employees
    roles = rng.choice(["TELLER", "BANKER", "OPS", "MANAGER"], n_employees, p=[.35, .3, .2, .15])
    roles[:6] = "MANAGER"  # guarantee enough approvers
    roles[6:12] = "OPS"
    employees = pd.DataFrame({
        "employee_id": [f"E{i:03d}" for i in range(1, n_employees + 1)],
        "name": [name() for _ in range(n_employees)],
        "role": roles,
        "branch": rng.choice(BRANCHES, n_employees),
    })
    emp_ids = employees.employee_id.tolist()
    managers = employees.loc[employees.role == "MANAGER", "employee_id"].tolist()
    makers = employees.loc[employees.role.isin(["OPS", "BANKER"]), "employee_id"].tolist()
    requesters = employees.loc[employees.role != "MANAGER", "employee_id"].tolist()

    def approver_for(requester):
        return str(rng.choice([m for m in managers if m != requester]))

    # ------------------------------------------------------------------ customers
    n = n_customers
    cust_ids = [f"C{i:05d}" for i in range(1, n + 1)]
    risk = rng.choice(["LOW", "MEDIUM", "HIGH"], n, p=[.6, .3, .1])
    segment = rng.choice(["RETAIL", "PREMIER", "SMALL_BUSINESS"], n, p=[.7, .2, .1])
    kyc_days = np.array([int(rng.integers(0, KYC_LIMIT_DAYS[r] - 30)) for r in risk])
    created_days = rng.integers(400, 4000, n)
    customers = pd.DataFrame({
        "customer_id": cust_ids,
        "name": [name() for _ in range(n)],
        "dob": [as_of - timedelta(days=int(d)) for d in rng.integers(18 * 365, 85 * 365, n)],
        "segment": segment,
        "risk_rating": risk,
        "address": [f"{100 + i} {rng.choice(STREETS)}, {rng.choice(CITIES)}" for i in range(n)],
        "created_at": [as_of - timedelta(days=int(d)) for d in created_days],
    })

    cpool = _Pool(range(n), rng)
    ring_idx = cpool.take(6)
    struct_idx = cpool.take(5)
    dormant_idx = cpool.take(6)
    special = set(ring_idx) | set(struct_idx) | set(dormant_idx)

    # C-05 KYC refresh overdue
    for r, k in [("HIGH", 12), ("MEDIUM", 8)]:
        for i in rng.choice(np.where(risk == r)[0], k, replace=False):
            kyc_days[i] = KYC_LIMIT_DAYS[r] + int(rng.integers(15, 300))
            plant("C-05", cust_ids[i], f"{r} risk customer, review {kyc_days[i]} days old")
    customers["kyc_last_review"] = [as_of - timedelta(days=int(d)) for d in kyc_days]

    # ------------------------------------------------------------------ accounts
    band = {s: (lo, hi) for s, _, lo, hi in RATE_BANDS}
    acc_rows = []
    acc_counter = 0

    def new_account(ci, product, open_date, status="OPEN", closed_date=None, **kw):
        nonlocal acc_counter
        acc_counter += 1
        aid = f"A{acc_counter:06d}"
        acc_rows.append({
            "account_id": aid, "customer_id": cust_ids[ci] if isinstance(ci, (int, np.integer)) else ci,
            "product": product, "open_date": open_date, "status": status, "closed_date": closed_date,
            "credit_limit": kw.get("credit_limit"), "interest_rate": kw.get("interest_rate"),
            "opening_balance": kw.get("opening_balance"), "balance": kw.get("balance"),
        })
        return aid

    deposit_of, cards, loans = {}, [], []
    for i in range(n):
        created = customers.at[i, "created_at"]
        latest_open = start - timedelta(days=30)
        open_span = max((latest_open - created).days, 1)
        for product in ["DEPOSIT", "CARD", "LOAN"]:
            if product == "CARD" and rng.random() > .6:
                continue
            if product == "LOAN" and rng.random() > .25:
                continue
            od = created + timedelta(days=int(rng.integers(0, open_span)))
            status, cd = "OPEN", None
            if product != "LOAN" and i not in special and rng.random() < .05:
                status, cd = "CLOSED", start + timedelta(days=int(rng.integers(120, 330)))
            kw = {}
            if product == "DEPOSIT":
                kw["opening_balance"] = round(float(rng.uniform(500, 50000)), 2)
            elif product == "CARD":
                kw["credit_limit"] = float(rng.choice([1000, 2500, 5000, 7500, 10000, 15000, 20000]))
                kw["balance"] = round(float(rng.uniform(0, .6)) * kw["credit_limit"], 2)
            else:
                lo, hi = band[segment[i]]
                kw["interest_rate"] = round(float(rng.uniform(lo, hi)), 2)
                kw["balance"] = round(float(rng.uniform(5000, 80000)), 2)
            aid = new_account(i, product, od, status, cd, **kw)
            if product == "DEPOSIT":
                deposit_of[i] = aid
            elif product == "CARD":
                cards.append((aid, i, status, cd))
            else:
                loans.append((aid, i))

    # C-10 loan rate outside approved band
    acc_index = {r["account_id"]: r for r in acc_rows}
    for li in rng.choice(len(loans), 7, replace=False):
        aid, ci = loans[li]
        lo, hi = band[segment[ci]]
        rate = round(lo - float(rng.uniform(.5, 2)), 2) if rng.random() < .5 else round(hi + float(rng.uniform(.5, 3)), 2)
        acc_index[aid]["interest_rate"] = rate
        plant("C-10", aid, f"{segment[ci]} loan priced at {rate}% vs band {lo}-{hi}%")

    # ------------------------------------------------------------------ transactions
    txn_rows = []
    txn_counter = 0

    def add_txn(aid, when, amount, direction, channel, cp=None, device=None, ctr=False,
                created=None, approved=None):
        nonlocal txn_counter
        txn_counter += 1
        tid = f"T{txn_counter:07d}"
        txn_rows.append({
            "txn_id": tid, "account_id": aid, "txn_ts": when, "amount": round(float(amount), 2),
            "direction": direction, "channel": channel, "counterparty_account": cp,
            "device_id": device, "ctr_filed": ctr, "created_by_employee": created,
            "approved_by_employee": approved,
        })
        return tid

    def own_device(ci):
        return f"D{ci:05d}-{int(rng.integers(0, 2))}"

    def normal_deposit_txn(aid, ci, d):
        ch = rng.choice(["ACH", "CARD", "CASH", "WIRE"], p=[.5, .28, .17, .05])
        if ch == "CASH":
            amt = min(float(rng.lognormal(5.5, .9)), 7500)
            add_txn(aid, ts(d, 9, 17), amt, str(rng.choice(["CREDIT", "DEBIT"])), "CASH")
        elif ch == "CARD":
            add_txn(aid, ts(d), rng.uniform(5, 300), "DEBIT", "CARD", device=own_device(ci))
        elif ch == "ACH":
            credit = rng.random() < .4
            amt = rng.uniform(1500, 6000) if credit else min(float(rng.lognormal(5.5, 1)), 15000)
            add_txn(aid, ts(d), amt, "CREDIT" if credit else "DEBIT", "ACH",
                    cp=f"EXT{ci:05d}-{int(rng.integers(0, 3))}", device=own_device(ci))
        else:
            add_txn(aid, ts(d, 9, 17), rng.uniform(1000, 20000), str(rng.choice(["CREDIT", "DEBIT"])),
                    "WIRE", cp=f"EXT{ci:05d}-{int(rng.integers(0, 3))}", device=own_device(ci))

    acc_df_tmp = {r["account_id"]: r for r in acc_rows}
    for ci, aid in deposit_of.items():
        if ci in dormant_idx:
            continue
        acc = acc_df_tmp[aid]
        end = acc["closed_date"] - timedelta(days=1) if acc["status"] == "CLOSED" else as_of
        for d in stratified_days(start, end, 15 + int(rng.poisson(10))):
            normal_deposit_txn(aid, ci, d)

    for aid, ci, status, cd in cards:
        end = cd - timedelta(days=1) if status == "CLOSED" else as_of
        for d in stratified_days(start, end, 8 + int(rng.poisson(6))):
            add_txn(aid, ts(d), rng.uniform(5, 400), "DEBIT", "CARD",
                    device=own_device(ci) if rng.random() < .5 else None)

    open_plain_deposits = [aid for ci, aid in deposit_of.items()
                           if ci not in special and acc_df_tmp[aid]["status"] == "OPEN"]
    dpool = _Pool(open_plain_deposits, rng)

    def random_day(lo_offset=0, hi_offset=364):
        return start + timedelta(days=int(rng.integers(lo_offset, hi_offset)))

    # Large cash with CTR filed (population for C-07) and C-07 failures
    for aid in dpool.take(40):
        add_txn(aid, ts(random_day(), 9, 17), rng.uniform(10000, 30000), "CREDIT", "CASH", ctr=True)
    for aid in dpool.take(8):
        tid = add_txn(aid, ts(random_day(), 9, 17), rng.uniform(10000, 30000), "CREDIT", "CASH", ctr=False)
        plant("C-07", tid, "Cash transaction >= $10,000 with no CTR filed")

    # Manual (maker-checker) transactions: normal, large normal, and C-12 failures
    manual_accounts = dpool.take(120)
    for _ in range(300):
        maker = str(rng.choice(makers))
        add_txn(str(rng.choice(manual_accounts)), ts(random_day(), 9, 17),
                min(float(rng.lognormal(8.3, .9)), 24000), str(rng.choice(["CREDIT", "DEBIT"])),
                "MANUAL", created=maker, approved=approver_for(maker))
    for _ in range(30):
        maker = str(rng.choice(makers))
        add_txn(str(rng.choice(manual_accounts)), ts(random_day(), 9, 17), rng.uniform(25001, 120000),
                str(rng.choice(["CREDIT", "DEBIT"])), "MANUAL", created=maker, approved=approver_for(maker))
    for _ in range(7):
        maker = str(rng.choice(makers))
        tid = add_txn(str(rng.choice(manual_accounts)), ts(random_day(), 9, 17), rng.uniform(26000, 90000),
                      "DEBIT", "MANUAL", created=maker, approved=maker)
        plant("C-12", tid, f"Manual transfer created and approved by {maker}")

    # Insider-risk employees: after-hours manual activity (detected by the anomaly model)
    bad_emps = [str(e) for e in rng.choice([m for m in makers], 2, replace=False)]
    for e in bad_emps:
        plant("FRAUD_EMP", e, "Planted insider: after-hours access spike and manual transfers")
        for _ in range(25):
            add_txn(str(rng.choice(manual_accounts)), ts(random_day(200, 364), 21, 27),
                    rng.uniform(3000, 20000), "DEBIT", "MANUAL", created=e, approved=approver_for(e))

    # C-11 structuring
    for ci in struct_idx:
        aid = deposit_of[ci]
        base = random_day(10, 350)
        k = int(rng.choice([3, 4]))
        for off in [0, 2, 4, 6][:k]:
            add_txn(aid, ts(base + timedelta(days=off), 9, 17), rng.uniform(8000, 9900), "CREDIT", "CASH")
        plant("C-11", cust_ids[ci], f"{k} cash deposits of $8k-$10k within 7 days")

    # C-06 dormant account reactivation
    for ci in dormant_idx:
        aid = deposit_of[ci]
        for d in stratified_days(start, start + timedelta(days=60), 10):
            normal_deposit_txn(aid, ci, d)
        tid = add_txn(aid, ts(as_of - timedelta(days=int(rng.integers(3, 30))), 9, 17),
                      rng.uniform(8000, 25000), "DEBIT", "WIRE", cp=f"EXT{ci:05d}-9", device=own_device(ci))
        plant("C-06", tid, "Large wire out of an account dormant for 180+ days")

    # Fraud ring + mule account (graph analytics)
    mule_ci = n
    mule_cust = f"C{n + 1:05d}"
    customers.loc[len(customers)] = {
        "customer_id": mule_cust, "name": name(), "dob": as_of - timedelta(days=9000),
        "segment": "RETAIL", "risk_rating": "LOW", "address": f"{100 + n} Bay St, Boston MA",
        "created_at": as_of - timedelta(days=60), "kyc_last_review": as_of - timedelta(days=55),
    }
    cust_ids.append(mule_cust)
    mule_acc = new_account(mule_ci, "DEPOSIT", as_of - timedelta(days=50), opening_balance=100.0)
    for d in stratified_days(as_of - timedelta(days=45), as_of, 8):
        add_txn(mule_acc, ts(d), rng.uniform(5, 200), "DEBIT", "CARD", device=f"D{mule_ci:05d}-0")
    plant("MULE", mule_acc, "New account receiving transfers from a ring of customers")

    shared_address = customers.at[ring_idx[0], "address"]
    for ci in ring_idx:
        customers.at[ci, "address"] = shared_address
        plant("FRAUD_RING", cust_ids[ci], "Shares devices and an address with other ring members")
        for _ in range(int(rng.integers(3, 6))):
            when = ts(as_of - timedelta(days=int(rng.integers(5, 40))))
            amt = rng.uniform(1500, 4500)
            dev = str(rng.choice(["DR-01", "DR-02"]))
            add_txn(deposit_of[ci], when, amt, "DEBIT", "ACH", cp=mule_acc, device=dev)
            add_txn(mule_acc, when + timedelta(minutes=2), amt, "CREDIT", "ACH", cp=deposit_of[ci])
    for _ in range(2):
        add_txn(mule_acc, ts(as_of - timedelta(days=int(rng.integers(1, 4)))), rng.uniform(6000, 9000),
                "DEBIT", "WIRE", cp="EXT-OFFSHORE-1", device=f"D{mule_ci:05d}-0")

    # C-09 activity on closed accounts
    closed = [r for r in acc_rows if r["status"] == "CLOSED"]
    for r in [closed[i] for i in rng.choice(len(closed), 6, replace=False)]:
        d = min(r["closed_date"] + timedelta(days=int(rng.integers(1, 40))), as_of)
        tid = add_txn(r["account_id"], ts(d), rng.uniform(20, 800), "DEBIT", "CARD")
        plant("C-09", tid, f"Transaction after account closed on {r['closed_date']}")

    # ------------------------------------------------------------------ data quality defects
    open_cards = [aid for aid, ci, st, _ in cards if st == "OPEN" and ci not in special]
    qpool = _Pool(open_cards, rng)
    for aid in qpool.take(4):
        tid = add_txn(aid, ts(random_day()), -rng.uniform(10, 200), "DEBIT", "CARD")
        plant("DQ-04", tid, "Negative transaction amount")
    for aid in qpool.take(2):
        tid = add_txn(aid, ts(as_of + timedelta(days=int(rng.integers(3, 10)))), rng.uniform(10, 200), "DEBIT", "CARD")
        plant("DQ-05", tid, "Transaction dated in the future")
    for k in range(3):
        tid = add_txn(f"A99999{k}", ts(random_day()), rng.uniform(10, 200), "DEBIT", "CARD")
        plant("DQ-03", tid, "Transaction references an account that does not exist")

    transactions = pd.DataFrame(txn_rows)
    card_txn_ids = transactions.loc[(transactions.channel == "CARD") &
                                    transactions.account_id.isin(qpool.take(2)), "txn_id"]
    dup_ids = card_txn_ids.head(2).tolist()
    transactions = pd.concat([transactions, transactions[transactions.txn_id.isin(dup_ids)]], ignore_index=True)
    for tid in dup_ids:
        plant("DQ-02", tid, "Duplicate transaction id loaded twice")

    for ci in cpool.take(5):
        customers.at[ci, "dob"] = None
        plant("DQ-01", cust_ids[ci], "Missing date of birth")

    # Deposit balances reconcile to opening balance + net transactions, except planted breaks
    accounts = pd.DataFrame(acc_rows)
    tx = transactions.drop_duplicates("txn_id")
    signed = np.where(tx.direction == "CREDIT", tx.amount, -tx.amount)
    net = pd.Series(signed, index=tx.index).groupby(tx.account_id).sum()
    is_dep = accounts["product"] == "DEPOSIT"
    accounts.loc[is_dep, "balance"] = (
        accounts.loc[is_dep, "opening_balance"] + accounts.loc[is_dep, "account_id"].map(net).fillna(0)
    ).round(2)
    for aid in dpool.take(5):
        diff = round(float(rng.uniform(50, 500)), 2)
        accounts.loc[accounts.account_id == aid, "balance"] += diff
        plant("DQ-07", aid, f"Ledger balance off by ${diff}")

    # ------------------------------------------------------------------ card statements and fees
    stmt_rows, fee_rows = [], []
    fee_counter = 0

    def add_fee(aid, sid, ftype, amount, charged):
        nonlocal fee_counter
        fee_counter += 1
        fid = f"F{fee_counter:06d}"
        fee_rows.append({"fee_id": fid, "account_id": aid, "statement_id": sid, "fee_type": ftype,
                         "amount": amount, "charged_date": charged})
        return fid

    due_dates = []
    d = date(start.year, start.month, 25)
    while d <= as_of - timedelta(days=5):
        if d > start:
            due_dates.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 25)

    on_time_stmts, late_stmts = [], []
    s_counter = 0
    for aid, ci, status, cd in cards:
        for due in due_dates:
            if status == "CLOSED" and due >= cd:
                break
            s_counter += 1
            sid = f"S{s_counter:06d}"
            min_due = round(float(rng.uniform(25, 300)), 2)
            u = rng.random()
            if u < .9:
                pay_date, paid, late = due - timedelta(days=int(rng.integers(0, 10))), min_due + round(float(rng.uniform(0, 500)), 2), False
            elif u < .95:
                pay_date, paid, late = due + timedelta(days=int(rng.integers(1, 20))), min_due, True
            elif u < .98:
                pay_date, paid, late = due - timedelta(days=1), round(min_due * float(rng.uniform(.2, .9)), 2), True
            else:
                pay_date, paid, late = None, 0.0, True
            stmt_rows.append({"statement_id": sid, "account_id": aid, "due_date": due, "min_due": min_due,
                              "payment_date": pay_date, "amount_paid": round(paid, 2)})
            if late:
                add_fee(aid, sid, "LATE_FEE", LATE_FEE, due + timedelta(days=1))
                late_stmts.append((aid, sid, due))
            else:
                on_time_stmts.append((aid, sid, due))
            if rng.random() < .05:
                add_fee(aid, sid, "CASH_ADVANCE", 10.0, due - timedelta(days=10))

    for i in rng.choice(len(on_time_stmts), 12, replace=False):
        aid, sid, due = on_time_stmts[i]
        fid = add_fee(aid, sid, "LATE_FEE", LATE_FEE, due + timedelta(days=1))
        plant("C-01", fid, "Late fee charged although payment was on time")
    for i in rng.choice(len(late_stmts), 9, replace=False):
        aid, sid, due = late_stmts[i]
        add_fee(aid, sid, "LATE_FEE", LATE_FEE, due + timedelta(days=1))
        plant("C-02", sid, "Late fee charged twice on one statement")

    # ------------------------------------------------------------------ credit limit changes
    lim_rows = []
    lc = 0

    def add_limit_change(aid, delta, requested, approved):
        nonlocal lc
        lc += 1
        cid = f"L{lc:05d}"
        old = acc_index[aid]["credit_limit"]
        lim_rows.append({"change_id": cid, "account_id": aid, "old_limit": old, "new_limit": old + delta,
                         "requested_by": requested, "approved_by": approved, "change_date": random_day()})
        return cid

    open_card_ids = [aid for aid, _, st, _ in cards if st == "OPEN"]
    for _ in range(600):
        aid = str(rng.choice(open_card_ids))
        delta = float(rng.choice([500, 1000, 2000, 3000, 5000, 6000, 7500, 10000]))
        req = str(rng.choice(requesters))
        appr = approver_for(req) if (delta > 5000 or rng.random() < .5) else None
        add_limit_change(aid, delta, req, appr)
    for _ in range(10):
        cid = add_limit_change(str(rng.choice(open_card_ids)), float(rng.choice([6000, 7500, 10000, 15000])),
                               str(rng.choice(requesters)), None)
        plant("C-03", cid, "Limit increase above $5,000 with no approver")
    for _ in range(8):
        m = str(rng.choice(managers))
        cid = add_limit_change(str(rng.choice(open_card_ids)), float(rng.choice([2000, 5000, 7500])), m, m)
        plant("C-04", cid, f"Limit change requested and approved by {m}")

    # ------------------------------------------------------------------ employee access and relationships
    rel_emps = rng.choice(emp_ids, 20, replace=False)
    rel_custs = cpool.take(20)
    relations = pd.DataFrame({
        "employee_id": rel_emps, "customer_id": [cust_ids[c] for c in rel_custs],
        "relation": rng.choice(["SPOUSE", "PARENT", "SIBLING", "CHILD"], 20),
    })
    rel_pairs = set(zip(relations.employee_id, relations.customer_id))

    log_rows = []
    lg = 0

    def add_log(emp, cust, when, action):
        nonlocal lg
        lg += 1
        lid = f"G{lg:07d}"
        log_rows.append({"log_id": lid, "employee_id": emp, "customer_id": cust, "access_ts": when, "action": action})
        return lid

    for _ in range(15000):
        e, c = str(rng.choice(emp_ids)), cust_ids[int(rng.integers(0, n))]
        if (e, c) in rel_pairs:
            continue
        add_log(e, c, ts(random_day(), 8, 18), str(rng.choice(["VIEW", "UPDATE", "EXPORT"], p=[.8, .17, .03])))
    for e in bad_emps:
        for _ in range(300):
            c = cust_ids[int(rng.integers(0, n))]
            if (e, c) in rel_pairs:
                continue
            add_log(e, c, ts(random_day(200, 364), 21, 27), str(rng.choice(["VIEW", "EXPORT"], p=[.5, .5])))
    for idx in rng.choice(len(relations), 8, replace=False):
        e, c, rel = relations.iloc[idx]
        lid = add_log(e, c, ts(random_day(), 8, 18), "VIEW")
        plant("C-08", lid, f"Employee viewed related customer ({rel})")

    # ------------------------------------------------------------------ write everything
    write_table(con, "employees", employees)
    write_table(con, "customers", customers, ("dob", "kyc_last_review", "created_at"))
    write_table(con, "accounts", accounts, ("open_date", "closed_date"))
    write_table(con, "transactions", transactions)
    write_table(con, "card_statements", pd.DataFrame(stmt_rows), ("due_date", "payment_date"))
    write_table(con, "fees", pd.DataFrame(fee_rows), ("charged_date",))
    write_table(con, "limit_changes", pd.DataFrame(lim_rows), ("change_date",))
    write_table(con, "employee_relations", relations)
    write_table(con, "employee_access_log", pd.DataFrame(log_rows))
    write_table(con, "rate_bands", pd.DataFrame(RATE_BANDS, columns=["segment", "product", "min_rate", "max_rate"]))
    write_table(con, "planted_issues", pd.DataFrame(planted, columns=["check_id", "record_key", "note"]))

    summary = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in
               ["customers", "accounts", "transactions", "card_statements", "fees", "limit_changes",
                "employee_access_log", "planted_issues"]}
    if verbose:
        print("Simulated bank:", ", ".join(f"{k}={v:,}" for k, v in summary.items()))
    return summary
