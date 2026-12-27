"""Control validation against known ground truth.

The simulator plants a known set of breaches. Each control must find every planted
breach (recall = 100%) and nothing else (precision = 100%). This is how you would
validate a new automated control before relying on it for audit evidence.
"""
import pytest

from controlwatch.controls import CONTROLS, residual_risk
from controlwatch.data_quality import DQ_CHECKS, run_data_quality
from controlwatch.remediation import FIXES, remediate
from controlwatch.run_controls import rate_status, run_controls


def planted(con, check_id):
    return {r[0] for r in con.execute("SELECT record_key FROM planted_issues WHERE check_id = ?", [check_id]).fetchall()}


@pytest.fixture(scope="module")
def run_id(con, as_of):
    rid = run_controls(con, as_of, "TEST-RUN", verbose=False)
    run_data_quality(con, rid, as_of, verbose=False)
    return rid


@pytest.mark.parametrize("control", CONTROLS, ids=[c.control_id for c in CONTROLS])
def test_control_finds_exactly_the_planted_breaches(con, run_id, control):
    found = {r[0] for r in con.execute(
        "SELECT record_key FROM control_exceptions WHERE run_id = ? AND control_id = ?",
        [run_id, control.control_id]).fetchall()}
    expected = planted(con, control.control_id)
    assert expected, "every control should have planted breaches to detect"
    assert found - expected == set(), f"false positives: {sorted(found - expected)[:5]}"
    assert expected - found == set(), f"missed breaches: {sorted(expected - found)[:5]}"


def test_population_is_never_smaller_than_exceptions(con, run_id):
    rows = con.execute("SELECT control_id, population, exceptions FROM control_runs WHERE run_id = ?", [run_id]).fetchall()
    assert len(rows) == len(CONTROLS)
    for cid, pop, exc in rows:
        assert pop >= exc > 0, cid


@pytest.mark.parametrize("check", [c for c in DQ_CHECKS if c.sample_sql], ids=lambda c: c.check_id)
def test_data_quality_failures_match_planted(con, run_id, check):
    found = {r[0] for r in con.execute("SELECT record_key FROM dq_failures WHERE run_id = ? AND check_id = ?",
                                       [run_id, check.check_id]).fetchall()}
    assert found == planted(con, check.check_id)


def test_clean_dq_checks_pass(con, run_id):
    planted_checks = {r[0] for r in con.execute("SELECT DISTINCT check_id FROM planted_issues").fetchall()}
    rows = con.execute("SELECT check_id, status FROM dq_results WHERE run_id = ?", [run_id]).fetchall()
    for cid, status in rows:
        assert status == ("FAIL" if cid in planted_checks else "PASS"), cid


def test_rating_logic():
    assert rate_status(0, 100, 0.0) == "PASS"
    assert rate_status(1, 1000, 0.002) == "WARN"
    assert rate_status(5, 1000, 0.002) == "FAIL"
    assert residual_risk("High", "PASS") == "Medium"
    assert residual_risk("High", "FAIL") == "High"
    assert residual_risk("Low", "PASS") == "Low"


def test_remediation_clears_preventive_controls(con, as_of):
    remediate(con, list(FIXES), as_of, verbose=False)
    rid = run_controls(con, as_of, "TEST-AFTER-FIX", verbose=False)
    status = dict(con.execute("SELECT control_id, status FROM control_runs WHERE run_id = ?", [rid]).fetchall())
    for cid in FIXES:
        assert status[cid] == "PASS", cid
    for cid in set(status) - set(FIXES):
        assert status[cid] == "FAIL", cid
