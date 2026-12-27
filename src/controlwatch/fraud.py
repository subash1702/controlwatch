"""Fraud and conduct analytics.

1. Insider risk: an Isolation Forest scores every employee on behavioral features
   (after-hours access, data exports, manual payment activity). Unsupervised, because
   confirmed insider cases are rare and labels are rarely available.
2. Fraud rings: a graph links customers to the devices and addresses they use. Any
   connected group of three or more customers sharing these is a potential ring.
3. Mule accounts: internal accounts that receive transfers from several unrelated customers.
"""
from __future__ import annotations

from datetime import datetime

import networkx as nx
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from .db import write_table

EMPLOYEE_FEATURES_SQL = """
WITH acc AS (
    SELECT employee_id,
           count(*) AS accesses,
           count(DISTINCT customer_id) AS distinct_customers,
           avg(CASE WHEN hour(access_ts) >= 20 OR hour(access_ts) < 6 THEN 1 ELSE 0 END) AS after_hours_share,
           sum(CASE WHEN action = 'EXPORT' THEN 1 ELSE 0 END) AS exports
    FROM employee_access_log GROUP BY employee_id),
man AS (
    SELECT created_by_employee AS employee_id,
           count(*) AS manual_txns,
           sum(amount) AS manual_amount,
           avg(CASE WHEN hour(txn_ts) >= 20 OR hour(txn_ts) < 6 THEN 1 ELSE 0 END) AS manual_after_hours_share
    FROM transactions WHERE channel = 'MANUAL' GROUP BY created_by_employee)
SELECT e.employee_id, e.role, e.branch,
       coalesce(acc.accesses, 0) AS accesses,
       coalesce(acc.distinct_customers, 0) AS distinct_customers,
       coalesce(acc.after_hours_share, 0) AS after_hours_share,
       coalesce(acc.exports, 0) AS exports,
       coalesce(man.manual_txns, 0) AS manual_txns,
       coalesce(man.manual_amount, 0) AS manual_amount,
       coalesce(man.manual_after_hours_share, 0) AS manual_after_hours_share
FROM employees e
LEFT JOIN acc ON e.employee_id = acc.employee_id
LEFT JOIN man ON e.employee_id = man.employee_id
ORDER BY e.employee_id
"""
FEATURES = ["accesses", "distinct_customers", "after_hours_share", "exports",
            "manual_txns", "manual_amount", "manual_after_hours_share"]
FEATURE_LABELS = {
    "accesses": "high access volume", "distinct_customers": "many distinct customers viewed",
    "after_hours_share": "after-hours access", "exports": "frequent data exports",
    "manual_txns": "many manual payments", "manual_amount": "large manual payment value",
    "manual_after_hours_share": "after-hours manual payments",
}


def score_employees(con, contamination: float = 0.05, seed: int = 7) -> pd.DataFrame:
    df = con.execute(EMPLOYEE_FEATURES_SQL).fetch_df()
    X = StandardScaler().fit_transform(df[FEATURES].astype(float))
    model = IsolationForest(n_estimators=300, contamination=contamination, random_state=seed).fit(X)
    df["anomaly_score"] = -model.score_samples(X)
    df["flagged"] = model.predict(X) == -1
    z = pd.DataFrame(X, columns=FEATURES)
    df["drivers"] = [", ".join(FEATURE_LABELS[f] for f in row.nlargest(3).index if row[f] > 1.5) or "none"
                     for _, row in z.iterrows()]
    df["risk_rank"] = df["anomaly_score"].rank(ascending=False, method="first").astype(int)
    return df.sort_values("risk_rank")


def detect_rings(con, min_customers: int = 3):
    links = con.execute("""
        SELECT DISTINCT a.customer_id, 'device:' || t.device_id AS node
        FROM transactions t JOIN accounts a ON t.account_id = a.account_id
        WHERE t.device_id IS NOT NULL
        UNION
        SELECT customer_id, 'address:' || address FROM customers
    """).fetch_df()
    g = nx.Graph()
    for cust, node in links.itertuples(index=False):
        g.add_edge("customer:" + cust, node)

    ring_rows, edge_rows = [], []
    ring_no = 0
    for comp in nx.connected_components(g):
        custs = sorted(n for n in comp if n.startswith("customer:"))
        if len(custs) < min_customers:
            continue
        ring_no += 1
        ring_id = f"RING-{ring_no:02d}"
        shared = sorted(n for n in comp if not n.startswith("customer:") and g.degree(n) >= 2)
        for c in custs:
            ring_rows.append({"ring_id": ring_id, "customer_id": c.split(":", 1)[1],
                              "ring_size": len(custs),
                              "shared_links": "; ".join(s.split(":", 1)[1] for s in shared if g.has_edge(c, s))})
            for s in shared:
                if g.has_edge(c, s):
                    edge_rows.append({"ring_id": ring_id, "source": c.split(":", 1)[1],
                                      "target": s.split(":", 1)[1], "link_type": s.split(":", 1)[0]})
    return pd.DataFrame(ring_rows, columns=["ring_id", "customer_id", "ring_size", "shared_links"]), \
        pd.DataFrame(edge_rows, columns=["ring_id", "source", "target", "link_type"])


def detect_mules(con, min_senders: int = 3) -> pd.DataFrame:
    return con.execute(f"""
        SELECT t.counterparty_account AS account_id, r.customer_id AS owner_customer_id,
               r.open_date, count(DISTINCT a.customer_id) AS distinct_senders,
               round(sum(t.amount), 2) AS total_received, min(t.txn_ts) AS first_seen, max(t.txn_ts) AS last_seen
        FROM transactions t
        JOIN accounts a ON t.account_id = a.account_id
        JOIN accounts r ON r.account_id = t.counterparty_account
        WHERE t.direction = 'DEBIT'
        GROUP BY t.counterparty_account, r.customer_id, r.open_date
        HAVING count(DISTINCT a.customer_id) >= {int(min_senders)}
    """).fetch_df()


def run_fraud_analytics(con, run_id: str, verbose: bool = True) -> dict:
    emp = score_employees(con)
    rings, ring_edges = detect_rings(con)
    mules = detect_mules(con)

    # Mule transfers become graph edges too, so the ring picture shows where the money went.
    if len(mules) and len(rings):
        mule_edges = con.execute("""
            SELECT DISTINCT a.customer_id AS source, t.counterparty_account AS target
            FROM transactions t JOIN accounts a ON t.account_id = a.account_id
            WHERE t.direction = 'DEBIT' AND list_contains(?, t.counterparty_account)
        """, [mules.account_id.tolist()]).fetch_df()
        ring_of = dict(zip(rings.customer_id, rings.ring_id))
        mule_edges = mule_edges[mule_edges.source.isin(ring_of)]
        mule_edges.insert(0, "ring_id", mule_edges.source.map(ring_of))
        mule_edges["link_type"] = "transfer"
        ring_edges = pd.concat([ring_edges, mule_edges], ignore_index=True)

    now = datetime.now()
    alerts = []
    for r in emp[emp.flagged].itertuples():
        alerts.append(("EMPLOYEE_ANOMALY", r.employee_id, float(r.anomaly_score),
                       f"Rank {r.risk_rank} of {len(emp)}; drivers: {r.drivers}"))
    for ring_id, grp in rings.groupby("ring_id"):
        alerts.append(("FRAUD_RING", ring_id, float(len(grp)),
                       f"{len(grp)} customers sharing devices/addresses: {', '.join(grp.customer_id)}"))
    for m in mules.itertuples():
        alerts.append(("MULE_ACCOUNT", m.account_id, float(m.distinct_senders),
                       f"Received ${m.total_received:,.2f} from {m.distinct_senders} customers; opened {pd.Timestamp(m.open_date).date()}"))
    alert_df = pd.DataFrame(alerts, columns=["alert_type", "entity_id", "score", "reason"])
    alert_df.insert(0, "alert_id", [f"AL-{i + 1:04d}" for i in range(len(alert_df))])
    alert_df.insert(0, "run_id", run_id)
    alert_df["created_ts"] = now
    alert_df["status"] = "OPEN"

    emp.insert(0, "run_id", run_id)
    write_table(con, "employee_risk", emp)
    write_table(con, "fraud_rings", rings.assign(run_id=run_id))
    write_table(con, "fraud_ring_edges", ring_edges.assign(run_id=run_id))
    write_table(con, "mule_accounts", mules.assign(run_id=run_id))
    write_table(con, "fraud_alerts", alert_df)

    if verbose:
        top = emp.head(3)
        print(f"  Employee anomaly model: {int(emp.flagged.sum())} flagged; top 3 = {', '.join(top.employee_id)}")
        print(f"  Fraud rings: {rings.ring_id.nunique() if len(rings) else 0} ring(s), {len(rings)} customers")
        print(f"  Mule accounts: {len(mules)}")
    return {"flagged_employees": int(emp.flagged.sum()), "rings": int(rings.ring_id.nunique()) if len(rings) else 0,
            "mules": len(mules)}
