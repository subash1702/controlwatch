"""ControlWatch dashboard.

    streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from controlwatch.config import DB_PATH  # noqa: E402
from controlwatch.controls import CONTROLS_BY_ID  # noqa: E402
from controlwatch.db import connect, table_exists  # noqa: E402

STATUS_COLORS = {"PASS": "#2E7D6B", "WARN": "#C08A1E", "FAIL": "#B3402E"}

st.set_page_config(page_title="ControlWatch", layout="wide")


def q(sql: str, params=None) -> pd.DataFrame:
    con = connect()
    try:
        return con.execute(sql, params or []).fetch_df()
    finally:
        con.close()


def execute(sql: str, params) -> None:
    con = connect()
    try:
        con.execute(sql, params)
    finally:
        con.close()


def has_table(name: str) -> bool:
    con = connect()
    try:
        return table_exists(con, name)
    finally:
        con.close()


def status_chip(s: str) -> str:
    return {"PASS": "Pass", "WARN": "Within tolerance", "FAIL": "Fail"}.get(s, s)


# ------------------------------------------------------------------ guard: data present?
if not DB_PATH.exists():
    st.title("ControlWatch")
    st.info("No results yet. Run the pipeline first:\n\n`python -m controlwatch.pipeline --fresh`")
    st.stop()
if not has_table("control_runs"):
    st.info("The database exists but no control run has been recorded. Run `python -m controlwatch.pipeline`.")
    st.stop()

runs = q("SELECT run_id, min(run_ts) AS run_ts, min(as_of) AS as_of FROM control_runs GROUP BY run_id ORDER BY run_ts DESC")

with st.sidebar:
    st.header("ControlWatch")
    run_id = st.selectbox("Control run", runs.run_id, format_func=lambda r: f"{r}")
    sel = runs[runs.run_id == run_id].iloc[0]
    st.caption(f"Business date {pd.Timestamp(sel.as_of):%d %b %Y}  \nRun at {pd.Timestamp(sel.run_ts):%d %b %Y %H:%M}")
    st.divider()
    st.caption("Every control tests 100% of records. Pass means zero exceptions; "
               "Within tolerance means the exception rate is below the control's tolerance.")

cr = q("""SELECT r.*, l.name, l.category, l.product, l.owner, l.policy
          FROM control_runs r JOIN control_library l USING (control_id)
          WHERE run_id = ? ORDER BY control_id""", [run_id])
dq = q("SELECT * FROM dq_results WHERE run_id = ? ORDER BY check_id", [run_id]) \
    if has_table("dq_results") else pd.DataFrame()
issues = q("SELECT * FROM issues WHERE run_id = ? ORDER BY control_id", [run_id])
alerts = q("SELECT * FROM fraud_alerts WHERE run_id = ?", [run_id])

st.title("Control health")
st.caption(f"Run {run_id}")

tab_over, tab_ctl, tab_dq, tab_fraud, tab_review, tab_hist = st.tabs(
    ["Overview", "Controls", "Data quality", "Fraud and conduct", "Issue review", "Run history"])

# ------------------------------------------------------------------ overview
with tab_over:
    passing = int((cr.status == "PASS").sum())
    dq_pass = int((dq.status == "PASS").sum()) if len(dq) else 0
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Controls passing", f"{passing} of {len(cr)}")
    c2.metric("Exceptions found", f"{int(cr.exceptions.sum()):,}")
    c3.metric("Estimated impact", f"${cr.impact_amount.sum():,.0f}")
    c4.metric("Data quality checks passing", f"{dq_pass} of {len(dq)}" if len(dq) else "n/a")
    c5.metric("Issues awaiting review", int((issues.status == "PENDING_REVIEW").sum()) if len(issues) else 0)

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Exceptions by control")
        base = alt.Chart(cr).transform_calculate(
            label="datum.control_id + '  ' + datum.name",
            tag="datum.exceptions == 0 ? 'Pass' : format(datum.exceptions, ',')")
        y = alt.Y("label:N", sort=None, title=None, axis=alt.Axis(labelLimit=320))
        bars = base.mark_bar(size=16).encode(
            x=alt.X("exceptions:Q", title="Exceptions", axis=alt.Axis(tickMinStep=1, format="d")), y=y,
            color=alt.Color("status:N", scale=alt.Scale(domain=list(STATUS_COLORS), range=list(STATUS_COLORS.values())),
                            legend=None),
            tooltip=["control_id", "name", "population", "exceptions",
                     alt.Tooltip("exception_rate:Q", format=".2%"), alt.Tooltip("impact_amount:Q", format="$,.0f")])
        tags = base.mark_text(align="left", dx=6, fontSize=12).encode(
            x=alt.X("exceptions:Q", title="Exceptions", axis=alt.Axis(tickMinStep=1, format="d")), y=y, text="tag:N",
            color=alt.Color("status:N", scale=alt.Scale(domain=list(STATUS_COLORS), range=list(STATUS_COLORS.values())),
                            legend=None))
        chart = (bars + tags).properties(height=30 * len(cr))
        st.altair_chart(chart, width="stretch")
    with right:
        st.subheader("Risk after controls")
        rr = cr.groupby(["inherent_risk", "residual_risk"]).size().reset_index(name="controls")
        st.dataframe(rr, hide_index=True, width="stretch",
                     column_config={"inherent_risk": "Inherent risk", "residual_risk": "Residual risk",
                                    "controls": "Controls"})
        st.caption("A control that passes lowers residual risk by one level. A failing control leaves "
                   "residual risk equal to inherent risk.")
        st.subheader("Open fraud and conduct alerts")
        if len(alerts):
            names = {"EMPLOYEE_ANOMALY": "Unusual employee behavior", "FRAUD_RING": "Possible fraud ring",
                     "MULE_ACCOUNT": "Possible mule account"}
            counts = alerts.assign(kind=alerts.alert_type.map(names)).groupby("kind").size().reset_index(name="alerts")
            st.dataframe(counts, hide_index=True, width="stretch",
                         column_config={"kind": "Alert", "alerts": "Open"})

    st.subheader("Control results")
    view = cr.assign(Status=cr.status.map(status_chip))[
        ["control_id", "name", "category", "owner", "population", "exceptions", "exception_rate",
         "impact_amount", "Status", "residual_risk"]]
    st.dataframe(view, hide_index=True, width="stretch", height=35 * (len(view) + 1) + 3, column_config={
        "control_id": "Control", "name": "Name", "category": "Category", "owner": "Owner",
        "population": st.column_config.NumberColumn("Population", format="localized"),
        "exceptions": "Exceptions",
        "exception_rate": st.column_config.NumberColumn("Rate", format="percent"),
        "impact_amount": st.column_config.NumberColumn("Impact", format="dollar"),
        "residual_risk": "Residual risk"})

# ------------------------------------------------------------------ control detail
with tab_ctl:
    cid = st.selectbox("Control", cr.control_id, format_func=lambda c: f"{c}  {CONTROLS_BY_ID[c].name}")
    ctl = CONTROLS_BY_ID[cid]
    row = cr[cr.control_id == cid].iloc[0]
    st.markdown(f"**Policy.** {ctl.policy}")
    a, b, c, d = st.columns(4)
    a.metric("Result", status_chip(row.status))
    b.metric("Population tested", f"{int(row.population):,}")
    c.metric("Exceptions", f"{int(row.exceptions):,}", help=f"Rate {row.exception_rate:.2%}")
    d.metric("Estimated impact", f"${row.impact_amount:,.0f}")
    st.caption(f"Owner: {ctl.owner}  |  Product: {ctl.product}  |  Inherent risk: {ctl.inherent_risk}  |  "
               f"Residual risk: {row.residual_risk}  |  Frequency: {ctl.frequency}")
    exc = q("SELECT record_key, impact_amount, details FROM control_exceptions WHERE run_id = ? AND control_id = ? "
            "ORDER BY record_key", [run_id, cid])
    if len(exc):
        st.subheader("Exceptions")
        st.dataframe(exc, hide_index=True, width="stretch", column_config={
            "record_key": "Record", "impact_amount": st.column_config.NumberColumn("Impact", format="dollar"),
            "details": "Details"})
        st.download_button("Download exceptions (CSV)", exc.to_csv(index=False), f"{run_id}_{cid}_exceptions.csv",
                           "text/csv")
    else:
        st.success("No exceptions. The control operated effectively for the whole population.")
    st.markdown(f"**Why it matters.** {ctl.risk_statement}")
    st.markdown(f"**Remediation.** {ctl.remediation}")
    with st.expander("Test logic (SQL)"):
        st.code(ctl.population_sql.strip(), language="sql")
        st.code(ctl.exception_sql.strip(), language="sql")
    iss = issues[issues.control_id == cid]
    if len(iss):
        st.caption(f"Evidence pack: {iss.iloc[0].evidence_path}  \nSHA-256: {iss.iloc[0].evidence_sha256}")

# ------------------------------------------------------------------ data quality
with tab_dq:
    if not len(dq):
        st.info("No data quality results for this run.")
    else:
        by_table = dq.groupby("table_name").agg(checks=("check_id", "count"),
                                                failing=("status", lambda s: int((s == "FAIL").sum())),
                                                score=("pass_rate", "mean")).reset_index()
        st.subheader("Score by table")
        st.dataframe(by_table, hide_index=True, width="stretch", column_config={
            "table_name": "Table", "checks": "Checks", "failing": "Failing",
            "score": st.column_config.ProgressColumn("Score", format="percent", min_value=0.99, max_value=1.0)})
        st.subheader("Checks")
        st.dataframe(dq[["check_id", "table_name", "dimension", "description", "failed_rows", "total_rows", "status"]],
                     hide_index=True, width="stretch", column_config={
                         "check_id": "Check", "table_name": "Table", "dimension": "Dimension",
                         "description": "Rule", "failed_rows": "Failed rows", "total_rows": "Rows", "status": "Status"})
        fails = q("SELECT check_id, record_key FROM dq_failures WHERE run_id = ? ORDER BY check_id", [run_id])
        if len(fails):
            with st.expander(f"Failing records ({len(fails)})"):
                st.dataframe(fails, hide_index=True, width="stretch")

# ------------------------------------------------------------------ fraud and conduct
with tab_fraud:
    emp = q("SELECT * FROM employee_risk WHERE run_id = ? ORDER BY risk_rank", [run_id])
    st.subheader("Insider risk: employee anomaly scores")
    st.caption("Isolation Forest over access and manual-payment behavior. Higher score means more unusual.")
    if len(emp):
        scatter = alt.Chart(emp).mark_circle(opacity=.8).encode(
            x=alt.X("after_hours_share:Q", title="Share of access after hours", axis=alt.Axis(format="%", tickCount=6)),
            y=alt.Y("manual_amount:Q", title="Manual payment value ($)"),
            size=alt.Size("anomaly_score:Q", legend=None),
            color=alt.Color("flagged:N", scale=alt.Scale(domain=[False, True], range=["#8A94A6", "#B3402E"]),
                            legend=alt.Legend(title="Flagged", orient="bottom")),
            tooltip=["employee_id", "role", "branch", "accesses", "exports", "manual_txns",
                     alt.Tooltip("anomaly_score:Q", format=".3f"), "drivers"],
        ).properties(height=320)
        st.altair_chart(scatter, width="stretch")
        st.dataframe(emp.head(10)[["risk_rank", "employee_id", "role", "branch", "anomaly_score", "flagged", "drivers"]],
                     hide_index=True, width="stretch", column_config={
                         "risk_rank": "Rank", "employee_id": "Employee", "role": "Role", "branch": "Branch",
                         "anomaly_score": st.column_config.NumberColumn("Score", format="%.3f"),
                         "flagged": "Flagged", "drivers": "Main drivers"})

    st.subheader("Fraud rings and mule accounts")
    edges = q("SELECT * FROM fraud_ring_edges WHERE run_id = ?", [run_id])
    if len(edges):
        for ring_id, grp in edges.groupby("ring_id"):
            lines = ['graph G {', 'rankdir=LR; bgcolor="transparent";',
                     'node [fontname="Helvetica", fontsize=10, style=filled, color="#3A4A5E", fontcolor="#1C2633"];']
            shapes = {"device": ("box", "#E3E8EF"), "address": ("note", "#F1E9D8"), "transfer": ("doubleoctagon", "#F2D3CC")}
            for cust in grp.source.unique():
                lines.append(f'"{cust}" [shape=ellipse, fillcolor="#D7E7E2"];')
            for _, e in grp.drop_duplicates("target").iterrows():
                shape, fill = shapes.get(e.link_type, ("box", "#EEEEEE"))
                lines.append(f'"{e.target}" [shape={shape}, fillcolor="{fill}"];')
            for _, e in grp.iterrows():
                style = 'color="#B3402E", penwidth=1.6' if e.link_type == "transfer" else 'color="#6B7A8F"'
                lines.append(f'"{e.source}" -- "{e.target}" [{style}];')
            lines.append("}")
            st.markdown(f"**{ring_id}**: {grp.source.nunique()} customers linked by shared devices and address; "
                        "red edges are transfers into the mule account.")
            st.graphviz_chart("\n".join(lines))
    else:
        st.success("No customer groups share devices or addresses.")
    mules = q("SELECT * EXCLUDE (run_id) FROM mule_accounts WHERE run_id = ?", [run_id])
    if len(mules):
        st.dataframe(mules, hide_index=True, width="stretch")
    st.subheader("All alerts")
    st.dataframe(alerts[["alert_id", "alert_type", "entity_id", "score", "reason", "status"]],
                 hide_index=True, width="stretch")

# ------------------------------------------------------------------ human review of drafted issues
with tab_review:
    st.caption("Each failing control produces a drafted audit issue. Drafts are never final until a person "
               "reviews them. Validation checks confirm the draft quotes the exact counts, has every section, "
               "and contains no unmasked identifiers.")
    if not len(issues):
        st.success("No issues for this run.")
    else:
        summary = issues[["issue_id", "control_id", "draft_source", "validation_status", "status", "reviewer"]]
        st.dataframe(summary, hide_index=True, width="stretch", column_config={
            "issue_id": "Issue", "control_id": "Control", "draft_source": "Drafted by",
            "validation_status": "Validation", "status": "Status", "reviewer": "Reviewer"})
        iid = st.selectbox("Issue", issues.issue_id)
        it = issues[issues.issue_id == iid].iloc[0]
        if it.validation_status != "PASSED":
            st.warning(f"Validation needs attention: {it.validation_notes}")
        else:
            st.caption(f"Validation passed. Drafted by {it.draft_source}.")
        current = it.final_text if isinstance(it.final_text, str) and it.final_text else it.draft_text
        text = st.text_area("Issue text", current, height=380, key=f"text_{iid}")
        reviewer = st.text_input("Reviewer name", key=f"rev_{iid}")
        comment = st.text_input("Review comment (optional)", key=f"com_{iid}")
        b1, b2, _ = st.columns([1, 1, 4])
        if b1.button("Approve issue", type="primary", key=f"ok_{iid}"):
            if not reviewer.strip():
                st.error("Enter a reviewer name to approve.")
            else:
                execute("UPDATE issues SET status = 'APPROVED', reviewer = ?, review_ts = ?, final_text = ?, "
                        "review_comment = ? WHERE issue_id = ?", [reviewer.strip(), datetime.now(), text, comment, iid])
                st.success("Issue approved.")
                st.rerun()
        if b2.button("Reject draft", key=f"no_{iid}"):
            if not reviewer.strip():
                st.error("Enter a reviewer name to reject.")
            else:
                execute("UPDATE issues SET status = 'REJECTED', reviewer = ?, review_ts = ?, review_comment = ? "
                        "WHERE issue_id = ?", [reviewer.strip(), datetime.now(), comment, iid])
                st.info("Draft rejected.")
                st.rerun()

# ------------------------------------------------------------------ history
with tab_hist:
    hist = q("""SELECT run_id, min(run_ts) AS run_ts, sum(exceptions) AS exceptions,
                       sum(CASE WHEN status = 'PASS' THEN 1 ELSE 0 END) AS passing, count(*) AS controls,
                       sum(impact_amount) AS impact
                FROM control_runs GROUP BY run_id ORDER BY run_ts""")
    if len(hist) < 2:
        st.info("Run the pipeline again (for example with --remediate) to see how results change over time.")
    st.altair_chart(alt.Chart(hist).mark_line(point=True, color="#2E7D6B").encode(
        x=alt.X("run_ts:T", title="Run"), y=alt.Y("exceptions:Q", title="Total exceptions"),
        tooltip=["run_id", "exceptions", "passing", alt.Tooltip("impact:Q", format="$,.0f")]).properties(height=280),
        width="stretch")
    st.dataframe(hist, hide_index=True, width="stretch", column_config={
        "impact": st.column_config.NumberColumn("Impact", format="dollar")})
    per = q("SELECT run_id, control_id, exceptions FROM control_runs ORDER BY control_id")
    pivot = per.pivot(index="control_id", columns="run_id", values="exceptions")
    pivot = pivot[[r for r in hist.run_id if r in pivot.columns]]
    st.caption("Exceptions per control across runs")
    st.dataframe(pivot, width="stretch")
