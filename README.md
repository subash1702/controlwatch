# ControlWatch

Automated controls testing, data quality monitoring and fraud analytics for a mock retail bank.

ControlWatch replaces manual, sample-based control testing with automated tests that run against **100% of records**. Every failure becomes audit-ready evidence, a drafted issue (optionally written by an LLM, always reviewed by a person), and a line on a control health dashboard.

![Overview](docs/screenshots/overview.png)

**Read the results:** [Control testing report](docs/REPORT.md) covers the findings from a full three-run demo, and [a sample evidence pack](docs/sample_evidence/) shows what each failing control produces.

## Why this project

It is built around what bank analytics teams are hiring for right now:

| What banks ask for | Where it lives in this project |
|---|---|
| Automate manual controls, find control gaps and policy breaches, provide data evidence for audit (Citi control automation) | `controls.py`, `run_controls.py`, `evidence.py` |
| SAS, SQL and Python | SQL controls, Python pipeline, SAS versions of two controls with a parallel-run reconciliation (`sas/`) |
| Banking products: cards, deposits, loans | Simulated card statements and fees, deposit transactions, loan pricing, KYC |
| Inherent and residual risk, audit framework | Each control has an inherent risk; residual risk is derived from the result |
| Data quality and governance tooling (Capital One, JPMorgan) | `data_quality.py`: 11 checks across six dimensions, scored per table |
| Anomaly detection, network and graph analytics for fraud (Wells Fargo) | `fraud.py`: Isolation Forest on employee behavior, graph-based ring and mule detection |
| Fraud metrics and dashboards (Bank of America) | Streamlit dashboard; CSV exports for Tableau or Power BI |
| Use AI to synthesize risk evidence, with validation and data-handling care (JPMorgan) | LLM issue drafting with ID masking, automated validation, and human approval |

## How it works

```
Synthetic bank ──► Data quality checks ──► 12 automated controls ──► Fraud and conduct analytics
 (DuckDB)            (11 checks)            (full population)          (anomaly model + graph)
                                                    │
                                                    ▼
                         Evidence packs + drafted issues ──► Human review ──► Dashboard and BI exports
                         (CSV, SQL, JSON, SHA-256 hash)       (approve/edit)
```

1. **Synthetic bank** (`simulate.py`). About 2,000 customers, 3,600 accounts, 67,000 transactions, 13,600 card statements, fees, credit limit changes and 15,000 employee access events. The simulator plants a known set of breaches and records each one in a `planted_issues` table. That ground truth is what lets the tests prove the controls work.
2. **Data quality** (`data_quality.py`). Completeness, uniqueness, referential integrity, validity, timeliness and a balance reconciliation. Failing records are kept for follow-up.
3. **Controls** (`controls.py`, `run_controls.py`). Twelve controls, each with a policy statement, owner, inherent risk, population query and exception query. Results are rated Pass, Within tolerance, or Fail.
4. **Fraud and conduct analytics** (`fraud.py`). An unsupervised Isolation Forest ranks employees by unusual behavior. A graph links customers to devices and addresses to find rings, and a transfer query finds mule accounts.
5. **Evidence and issues** (`evidence.py`). For every failing control: `exceptions.csv`, the exact `query.sql`, `evidence.json` with counts and a SHA-256 hash, and `issue_draft.md` in Criteria / Condition / Cause / Effect / Recommendation form.
6. **Review and reporting** (`app/streamlit_app.py`). Control health, exception drill-down, data quality, fraud graphs, issue approval, and run-over-run trends. CSV extracts in `data/exports/` feed Tableau, Power BI, or the SAS programs.

## Quick start

Requires Python 3.10+.

```bash
pip install -r requirements.txt
make demo        # three runs: baseline, then two rounds of fixes
make app         # opens the dashboard at http://localhost:8501
make test        # 27 tests, including control validation against ground truth
```

Without `make`:

```bash
export PYTHONPATH=src                       # Windows PowerShell: $env:PYTHONPATH="src"
python -m controlwatch.pipeline --fresh
python -m controlwatch.pipeline --remediate C-01,C-02,C-07
python -m controlwatch.pipeline --remediate C-05,C-10
streamlit run app/streamlit_app.py
```

With Docker:

```bash
docker build -t controlwatch .
docker run -p 8501:8501 controlwatch
```

### Turning on AI-drafted issues

```bash
export ANTHROPIC_API_KEY=your_key
export CW_LLM_MODEL=claude-sonnet-5-6     # optional; any available Claude model id
python -m controlwatch.pipeline
```

Without a key, a deterministic template writes the drafts, so everything runs offline.

## The demo story

`make demo` runs the pipeline three times on the same business date:

| Run | What happens | Controls passing | Exceptions |
|---|---|---|---|
| 1. Baseline | All 12 controls find their planted breaches | 0 of 12 | 106 |
| 2. First fixes | Fees refunded and deduplicated, late CTRs filed | 3 of 12 | 77 |
| 3. More fixes | Overdue KYC reviews completed, off-band loans repriced | 5 of 12 | 50 |

The four detective controls (C-06, C-08, C-09, C-11) stay open because their exceptions become investigation cases, not data fixes. That mirrors how preventive and detective controls behave in practice.

## Controls catalog

| ID | Control | Policy tested | Owner | Inherent risk |
|---|---|---|---|---|
| C-01 | Late fee accuracy | Late fee only when the minimum was not paid by the due date | Card Operations | High |
| C-02 | Duplicate fee prevention | Each fee type at most once per statement | Card Operations | Medium |
| C-03 | Credit limit increase approval | Increases above $5,000 need second-level approval | Credit Risk | High |
| C-04 | Limit change segregation of duties | Requester cannot approve their own change | Credit Risk | High |
| C-05 | KYC periodic review | Reviews every 12 / 24 / 36 months by risk rating | KYC Operations | High |
| C-06 | Dormant account reactivation | Debits above $5,000 after 180+ days of inactivity need verification | Deposit Operations | Medium |
| C-07 | Currency transaction reporting | CTR filed for cash of $10,000 or more | BSA/AML Compliance | High |
| C-08 | Employee access to related customers | No access to relatives' accounts | HR and Conduct Risk | Medium |
| C-09 | Closed account activity | No postings after closure | Deposit Operations | Medium |
| C-10 | Loan pricing within approved band | Rate within the segment's approved band | Lending | Medium |
| C-11 | Cash structuring detection | 3+ cash deposits of $8k–$10k within 7 days, over $10k total | BSA/AML Compliance | High |
| C-12 | Manual payment maker-checker | Manual payments above $25,000 need an independent approver | Payment Operations | High |

## How the controls are validated

A control is only useful as audit evidence if it is right. `tests/test_controls.py` checks every control against the planted ground truth and requires **zero false positives and zero missed breaches**. The same applies to each data quality check, the fraud ring, and the mule account. The normal data is generated to be clean by construction, and the suite was also checked across several random seeds.

The employee anomaly model is unsupervised, so it is held to a looser bar: both planted insiders must rank in the top three. In the default run, the model also flags one legitimate employee with unusually large manual payments, which is a realistic false positive for an analyst to clear.

## Responsible use of AI

The LLM writes first drafts of audit issues. Three safeguards apply:

1. **Masking.** Customer, account, employee and transaction ids are replaced with tokens (`CUST-1`, `ACCT-2`) before anything leaves the machine. Names are never sent.
2. **Validation.** Each draft must quote the exact exception and population counts, contain all five sections, and include no unmasked ids. Failures are flagged in the review screen.
3. **Human approval.** Drafts are stored as `PENDING_REVIEW` and become final only when a named reviewer approves or edits them. The model drafts; it never decides.

## SAS versions

`sas/c01_late_fee_accuracy.sas` and `sas/c04_limit_change_sod.sas` implement two controls in PROC SQL and reconcile their results against the Python run. This "parallel run" is how a control migrated between platforms is validated before go-live. They run in the free SAS OnDemand for Academics: upload the CSVs from `data/exports/` and set `&root`.

## Orchestration

`orchestration/prefect_flow.py` runs the same steps as Prefect tasks with retries and logging, and can be scheduled for weekdays at 06:00:

```bash
pip install -r requirements-orchestration.txt
python orchestration/prefect_flow.py --serve
```

`.github/workflows/ci.yml` runs the tests and the full pipeline on every push.

## Project structure

```
controlwatch/
├── src/controlwatch/
│   ├── simulate.py        synthetic bank with planted breaches and ground truth
│   ├── controls.py        controls library (policy, owner, risk, SQL)
│   ├── run_controls.py    full-population execution and Pass/Within tolerance/Fail rating
│   ├── data_quality.py    11 data quality checks
│   ├── fraud.py           employee anomaly model, ring and mule detection
│   ├── evidence.py        evidence packs, masking, LLM or template drafting, validation
│   ├── remediation.py     simulated fixes for preventive controls
│   ├── pipeline.py        end-to-end CLI and BI exports
│   ├── config.py, db.py
├── app/streamlit_app.py   dashboard and issue review
├── sas/                   SAS versions of C-01 and C-04 with parallel-run reconciliation
├── orchestration/         Prefect flow
├── tests/                 27 tests
├── docs/                  screenshots and a sample evidence pack
└── Makefile, Dockerfile, requirements.txt, pyproject.toml
```

Generated at runtime (not committed): `data/controlwatch.duckdb`, `data/exports/*.csv`, `evidence/<run_id>/`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `CW_AS_OF` | `2026-11-30` | Business date the controls are tested as of |
| `CW_SEED` | `42` | Random seed for the simulator |
| `CW_DB_PATH` | `data/controlwatch.duckdb` | Database file |
| `CW_USE_LLM` | `1` | Set to `0` to always use template drafts |
| `CW_LLM_MODEL` | `claude-sonnet-5-6` | Model for issue drafting |
| `ANTHROPIC_API_KEY` | unset | Enables LLM drafting |

## Limitations

The data is synthetic, so the controls find patterns that were deliberately planted. The value is in the approach: the control design, full-population testing, validation against ground truth, evidence standards and review workflow would carry over to real data. A production version would add role-based access, a ticketing integration (Jira or ServiceNow) instead of the built-in review table, and a warehouse such as Snowflake, Databricks or AWS in place of DuckDB.

## Resume bullets

- Built an automated controls testing framework covering 12 banking controls (fees, credit approvals, KYC, CTR filing, segregation of duties, loan pricing) in SQL, Python and SAS, replacing sample-based testing with full-population testing and generating hashed, audit-ready evidence packs.
- Validated every control against planted ground truth with 100% recall and precision, and reconciled SAS and Python implementations through a parallel run.
- Implemented 11 data quality checks across six dimensions with per-table scoring, including a deposit ledger reconciliation.
- Detected a simulated fraud ring and mule account with graph analytics, and ranked insider-risk employees with an Isolation Forest model.
- Added AI-assisted audit issue drafting with identifier masking, automated validation and mandatory human approval.

## Talking points for interviews

- **Why full population?** Sampling 25 of 1,377 late fees would likely miss all 12 bad ones. Automation tests every record at no extra cost.
- **How do you know a control works?** It finds every planted breach and nothing else, tested automatically on every change.
- **Preventive vs detective.** Fixing data clears preventive controls; detective controls produce cases that need investigation.
- **Inherent vs residual risk.** A failing control leaves residual risk equal to inherent risk.
- **AI governance.** Mask, validate, and keep a human accountable for the final text.
