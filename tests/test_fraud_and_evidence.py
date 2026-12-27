import json

import duckdb
import pytest

from controlwatch.evidence import Masker, build_evidence, validate_draft
from controlwatch.fraud import run_fraud_analytics
from controlwatch.run_controls import run_controls
from controlwatch.simulate import simulate


@pytest.fixture(scope="module")
def fresh(as_of):
    c = duckdb.connect(":memory:")
    simulate(c, verbose=False)
    rid = run_controls(c, as_of, "EV-RUN", verbose=False)
    run_fraud_analytics(c, rid, verbose=False)
    yield c, rid
    c.close()


def planted(con, check_id):
    return {r[0] for r in con.execute("SELECT record_key FROM planted_issues WHERE check_id = ?", [check_id]).fetchall()}


def test_planted_insiders_rank_at_the_top(fresh):
    con, rid = fresh
    top = {r[0] for r in con.execute("SELECT employee_id FROM employee_risk WHERE risk_rank <= 3").fetchall()}
    assert planted(con, "FRAUD_EMP") <= top


def test_fraud_ring_and_mule_detected_exactly(fresh):
    con, _ = fresh
    ring = {r[0] for r in con.execute("SELECT customer_id FROM fraud_rings").fetchall()}
    assert ring == planted(con, "FRAUD_RING")
    mules = {r[0] for r in con.execute("SELECT account_id FROM mule_accounts").fetchall()}
    assert mules == planted(con, "MULE")


def test_evidence_packs_are_complete_and_hashed(fresh, tmp_path):
    con, rid = fresh
    run_dir = build_evidence(con, rid, tmp_path, use_llm=False, verbose=False)
    failing = [r[0] for r in con.execute("SELECT control_id FROM control_runs WHERE run_id = ? AND exceptions > 0", [rid]).fetchall()]
    assert (run_dir / "index.md").exists()
    for cid in failing:
        d = run_dir / cid
        for f in ["exceptions.csv", "query.sql", "evidence.json", "issue_draft.md"]:
            assert (d / f).exists(), (cid, f)
        ev = json.loads((d / "evidence.json").read_text())
        assert ev["row_count_check"] == "OK"
        assert len(ev["exceptions_sha256"]) == 64
    statuses = {r[0] for r in con.execute("SELECT DISTINCT validation_status FROM issues WHERE run_id = ?", [rid]).fetchall()}
    assert statuses == {"PASSED"}
    assert con.execute("SELECT count(*) FROM issues WHERE status <> 'PENDING_REVIEW'").fetchone()[0] == 0


def test_masker_hides_identifiers():
    m = Masker()
    out = m("Account A000123 of customer C00042 approved by E007; again C00042")
    assert "A000123" not in out and "C00042" not in out and "E007" not in out
    assert out.count("CUST-1") == 2


def test_validator_catches_bad_drafts():
    facts = {"exceptions": 12, "population_tested": 1377}
    good = "### Criteria x ### Condition 12 of 1,377 ### Cause ### Effect ### Recommendation"
    assert validate_draft(good, facts)[0] == "PASSED"
    status, notes = validate_draft("### Condition 11 of 1377 for C00001", facts)
    assert status == "NEEDS_ATTENTION"
    assert any("unmasked" in n for n in notes) and any("exceptions" in n for n in notes)
