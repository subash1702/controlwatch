"""Audit evidence packs and AI-assisted issue drafting.

For every control that found exceptions, this module writes an evidence pack:

    evidence/<run_id>/<control_id>/
        exceptions.csv     every failing record (full population, not a sample)
        query.sql          the exact population and exception SQL that was run
        evidence.json      run metadata, counts, and a SHA-256 hash of exceptions.csv
        issue_draft.md     a draft audit issue in Criteria / Condition / Cause / Effect / Recommendation form

Issue drafts come from an LLM when ANTHROPIC_API_KEY is set, or from a deterministic
template otherwise. Either way, three safeguards apply:
  1. Masking: customer, account, employee and transaction ids are replaced with tokens
     before anything is sent to the model.
  2. Validation: the draft must quote the exact exception and population counts, include
     every required section, and contain no unmasked ids. Failures are flagged.
  3. Human review: drafts are stored as PENDING_REVIEW and only become final after a
     reviewer approves or edits them in the dashboard.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import EVIDENCE_DIR, LLM_MODEL, USE_LLM
from .controls import CONTROLS_BY_ID

ID_PATTERN = re.compile(r"\b(C\d{5}|A\d{6}|E\d{3}|T\d{7}|G\d{7}|F\d{6}|S\d{6}|L\d{5})\b")
REQUIRED_SECTIONS = ["Criteria", "Condition", "Cause", "Effect", "Recommendation"]

ISSUES_SCHEMA = """
CREATE TABLE IF NOT EXISTS issues (
    issue_id VARCHAR, run_id VARCHAR, control_id VARCHAR, created_ts TIMESTAMP, draft_source VARCHAR,
    draft_text VARCHAR, validation_status VARCHAR, validation_notes VARCHAR, status VARCHAR,
    reviewer VARCHAR, review_ts TIMESTAMP, final_text VARCHAR, review_comment VARCHAR,
    evidence_path VARCHAR, evidence_sha256 VARCHAR);
"""

SYSTEM_PROMPT = """You are an internal audit analyst at a US bank writing an issue for the audit
tracking system. Write only from the facts provided. Rules:
- Use the exact counts, rates and dollar amounts given. Never invent or round numbers differently.
- Identifiers are masked tokens (e.g. CUST-1). Keep them masked; never guess real values.
- The root cause is not known from data alone: present it as a hypothesis for the control owner to confirm.
- Use these markdown headings exactly: ### Criteria, ### Condition, ### Cause, ### Effect, ### Recommendation
- Under 250 words. Plain, factual, professional tone."""


class Masker:
    """Replaces ids with stable tokens such as CUST-1, so the LLM never sees real identifiers."""

    PREFIX = {"C": "CUST", "A": "ACCT", "E": "EMP", "T": "TXN", "G": "LOG", "F": "FEE", "S": "STMT", "L": "CHG"}

    def __init__(self):
        self.map: dict[str, str] = {}

    def __call__(self, text: str) -> str:
        def repl(m):
            raw = m.group(0)
            if raw not in self.map:
                prefix = self.PREFIX[raw[0]]
                n = sum(1 for v in self.map.values() if v.startswith(prefix + "-")) + 1
                self.map[raw] = f"{prefix}-{n}"
            return self.map[raw]
        return ID_PATTERN.sub(repl, str(text))


def _facts(ctl, run) -> dict:
    return {
        "control_id": ctl.control_id, "control_name": ctl.name, "category": ctl.category,
        "product": ctl.product, "policy": ctl.policy, "owner": ctl.owner,
        "business_date": str(pd.Timestamp(run["as_of"]).date()), "population_tested": int(run["population"]),
        "exceptions": int(run["exceptions"]), "exception_rate": f"{run['exception_rate']:.2%}",
        "estimated_impact_usd": round(float(run["impact_amount"]), 2),
        "inherent_risk": run["inherent_risk"], "residual_risk": run["residual_risk"],
        "risk_statement": ctl.risk_statement, "suggested_remediation": ctl.remediation,
    }


def template_draft(facts: dict) -> str:
    impact = (f" Estimated financial impact is ${facts['estimated_impact_usd']:,.2f}."
              if facts["estimated_impact_usd"] else "")
    return f"""### Criteria
{facts['policy']}

### Condition
Automated testing of the full population on {facts['business_date']} found {facts['exceptions']} exceptions out of {facts['population_tested']} records tested ({facts['exception_rate']}).{impact}

### Cause
To be confirmed by the control owner ({facts['owner']}). Working hypothesis: the preventive check that should enforce this policy is missing or can be bypassed in the source system.

### Effect
{facts['risk_statement']} Inherent risk is {facts['inherent_risk']}; with the control failing, residual risk remains {facts['residual_risk']}.

### Recommendation
{facts['suggested_remediation']} Re-run control {facts['control_id']} after remediation to confirm zero exceptions.
"""


def llm_draft(facts: dict, sample_rows: list[str]) -> str:
    import anthropic  # imported lazily so the project runs without the SDK

    client = anthropic.Anthropic()
    prompt = (f"Facts (JSON):\n{json.dumps(facts, indent=2)}\n\n"
              f"Sample exception details (masked, up to 5):\n" + "\n".join(f"- {r}" for r in sample_rows) +
              "\n\nDraft the audit issue.")
    msg = client.messages.create(model=LLM_MODEL, max_tokens=800, system=SYSTEM_PROMPT,
                                 messages=[{"role": "user", "content": prompt}])
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()


def validate_draft(text: str, facts: dict) -> tuple[str, list[str]]:
    notes = []
    for key in ("exceptions", "population_tested"):
        v = facts[key]
        if str(v) not in text and f"{v:,}" not in text:
            notes.append(f"Missing exact {key.replace('_', ' ')} ({v}).")
    for sec in REQUIRED_SECTIONS:
        if sec.lower() not in text.lower():
            notes.append(f"Missing section: {sec}.")
    if ID_PATTERN.search(text):
        notes.append("Contains an unmasked identifier.")
    return ("PASSED" if not notes else "NEEDS_ATTENTION"), notes


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_evidence(con, run_id: str, out_dir: Path = EVIDENCE_DIR, use_llm: bool = USE_LLM,
                   verbose: bool = True) -> Path:
    con.execute(ISSUES_SCHEMA)
    con.execute("DELETE FROM issues WHERE run_id = ?", [run_id])
    run_dir = Path(out_dir) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    runs = con.execute("SELECT * FROM control_runs WHERE run_id = ? ORDER BY control_id", [run_id]).fetch_df()
    llm_ready = use_llm and bool(os.getenv("ANTHROPIC_API_KEY"))
    index_lines = [f"# Evidence index: {run_id}", "",
                   "| Control | Name | Population | Exceptions | Status | Evidence hash (SHA-256, first 16) |",
                   "|---|---|---|---|---|---|"]

    for run in runs.to_dict("records"):
        ctl = CONTROLS_BY_ID[run["control_id"]]
        if run["exceptions"] == 0:
            index_lines.append(f"| {ctl.control_id} | {ctl.name} | {run['population']:,} | 0 | PASS | n/a |")
            continue
        cdir = run_dir / ctl.control_id
        cdir.mkdir(exist_ok=True)
        exc = con.execute("SELECT record_key, impact_amount, details FROM control_exceptions "
                          "WHERE run_id = ? AND control_id = ? ORDER BY record_key",
                          [run_id, ctl.control_id]).fetch_df()
        csv_path = cdir / "exceptions.csv"
        exc.to_csv(csv_path, index=False)
        digest = _sha256(csv_path)
        facts = _facts(ctl, run)
        (cdir / "query.sql").write_text(
            f"-- {ctl.control_id} {ctl.name}\n-- Parameters: as_of = {facts['business_date']}\n\n"
            f"-- Population\n{ctl.population_sql.strip()};\n\n-- Exceptions\n{ctl.exception_sql.strip()};\n")
        evidence = {
            "run_id": run_id, "run_ts": str(run["run_ts"]), "generated_ts": datetime.now().isoformat(timespec="seconds"),
            **facts, "status": run["status"], "tolerance_rate": run["tolerance_rate"],
            "testing_approach": "Full-population automated test (100% of records), no sampling.",
            "exceptions_file": "exceptions.csv", "exceptions_sha256": digest,
            "row_count_check": "OK" if len(exc) == run["exceptions"] else "MISMATCH",
        }
        (cdir / "evidence.json").write_text(json.dumps(evidence, indent=2, default=str))

        masker = Masker()
        sample = [masker(d) for d in exc["details"].head(5)]
        source, note = "TEMPLATE", ""
        if llm_ready:
            try:
                draft = llm_draft(facts, sample)
                source = "LLM"
            except Exception as e:  # network, auth or model errors fall back safely
                draft, note = template_draft(facts), f"LLM unavailable ({type(e).__name__}); template used. "
        else:
            draft = template_draft(facts)
        status, problems = validate_draft(draft, facts)
        notes = note + (" ".join(problems) if problems else "All checks passed.")
        header = (f"# Issue draft: {ctl.control_id} {ctl.name}\n\n"
                  f"*Source: {source}. Validation: {status}. {notes}*\n"
                  f"*Status: pending human review. Evidence hash: {digest}*\n\n")
        (cdir / "issue_draft.md").write_text(header + draft + "\n")

        con.execute("INSERT INTO issues VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            f"ISS-{run_id[4:]}-{ctl.control_id}", run_id, ctl.control_id, datetime.now(), source, draft,
            status, notes, "PENDING_REVIEW", None, None, None, None, str(cdir), digest])
        index_lines.append(f"| {ctl.control_id} | {ctl.name} | {run['population']:,} | {run['exceptions']} | "
                           f"{run['status']} | `{digest[:16]}` |")

    (run_dir / "index.md").write_text("\n".join(index_lines) + "\n")
    if verbose:
        mode = "LLM" if llm_ready else "template (set ANTHROPIC_API_KEY to enable LLM drafting)"
        print(f"  Evidence packs written to {run_dir}  |  issue drafting: {mode}")
    return run_dir
