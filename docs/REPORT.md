# ControlWatch control testing report

Subash Chakra Varthy · 23 December 2026

## Executive summary

All 12 automated controls failed at baseline, with 106 exceptions and $921,130 in estimated impact across a simulated bank as of 30 November 2026. After two rounds of remediation, 5 of 12 controls pass, exceptions fall to 50, and estimated impact falls to $758,196.

The seven controls still failing carry most of the remaining exposure. Four of them are rated High residual risk:

- **C-12 Manual payment maker-checker:** 7 manual payments worth $363,664 were created and approved by the same employee.
- **C-11 Cash structuring:** 5 customers made 3 or 4 cash deposits of $8,000 to $10,000 within 7 days, totaling $166,414.
- **C-03 Credit limit approval:** 10 increases above $5,000 had no approver, adding $104,500 of credit exposure.
- **C-04 Limit change segregation of duties:** 8 limit changes were self-approved by managers.

Fraud analytics found one six-customer fraud ring sharing two devices and one address, a five-week-old mule account that received $79,501 from all six, and two employees with sharp after-hours access and payment activity.

Every control found exactly the breaches planted in the data, with no false positives and no misses. All 27 automated tests passed.

## Scope and approach

The pipeline tested 100% of records in a synthetic retail bank, with business date 30 November 2026 and a 12-month activity window. No sampling was used.

| Dataset | Records |
| --- | --- |
| Customers | 2,001 |
| Accounts (deposit, card, loan) | 3,657 |
| Transactions | 66,815 |
| Card statements | 13,603 |
| Fees | 2,131 |
| Credit limit changes | 618 |
| Employee access events | 15,603 |

The simulator planted 136 known problems: 106 control breaches, 21 data quality defects, and 9 fraud and conduct cases. These are recorded as ground truth, which is how the controls were validated.

The pipeline ran three times on the same business date:

1. **Baseline** on the data as generated.
2. **After first fixes:** late fees refunded (C-01), duplicate fees reversed (C-02), late CTRs filed (C-07).
3. **After second fixes:** overdue KYC reviews completed (C-05), off-band loans repriced (C-10).

Each run executed 11 data quality checks, 12 controls, the fraud analytics, and evidence generation. Issue drafts used the offline template because no LLM API key was set.

Estimated impact is a control-specific measure, so totals are indicative only. It means fee value for C-01 and C-02, added credit exposure for C-03 and C-04, transaction value for C-06, C-07, C-09, C-11 and C-12, and one year of mispriced interest for C-10.

## Control results

At baseline every control failed. The highest exception rates were C-12 maker-checker at 18.92% and C-07 CTR filing at 16.67%, both on small, high-value populations.

| Control | Owner | Population | Baseline exceptions | Rate | Est. impact ($) | Inherent risk | Final status | Final residual risk |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C-01 Late fee accuracy | Card Operations | 1,377 | 12 | 0.87% | 420 | High | Pass | Medium |
| C-02 Duplicate fee prevention | Card Operations | 2,044 | 9 | 0.44% | 315 | Medium | Pass | Low |
| C-03 Credit limit increase approval | Credit Risk | 238 | 10 | 4.20% | 104,500 | High | Fail | High |
| C-04 Limit change segregation of duties | Credit Risk | 431 | 8 | 1.86% | 41,000 | High | Fail | High |
| C-05 KYC periodic review | KYC Operations | 2,001 | 20 | 1.00% | 0 | High | Pass | Medium |
| C-06 Dormant account reactivation | Deposit Operations | 1,153 | 6 | 0.52% | 80,868 | Medium | Fail | Medium |
| C-07 Currency transaction reporting | BSA/AML Compliance | 48 | 8 | 16.67% | 154,619 | High | Pass | Medium |
| C-08 Employee access to related customers | HR and Conduct Risk | 15,603 | 8 | 0.05% | 0 | Medium | Fail | Medium |
| C-09 Closed account activity | Deposit Operations | 3,573 | 6 | 0.17% | 1,749 | Medium | Fail | Medium |
| C-10 Loan pricing within approved band | Lending | 494 | 7 | 1.42% | 7,581 | Medium | Pass | Low |
| C-11 Cash structuring detection | BSA/AML Compliance | 1,973 | 5 | 0.25% | 166,414 | High | Fail | High |
| C-12 Manual payment maker-checker | Payment Operations | 37 | 7 | 18.92% | 363,664 | High | Fail | High |

Final status and residual risk are from the third run. A passing control lowers residual risk by one level; a failing control leaves it at the inherent level. Populations for C-01 and C-02 fell slightly after remediation (to 1,356 and 2,032) because the erroneous fees were removed.

Examples of what the controls found:

- C-01: a $35 late fee on a statement due 25 September 2026, paid a day early with $218.14 against a $66.62 minimum.
- C-07: a $28,144 cash deposit on 1 May 2026 with no CTR filed.
- C-11: one customer made 4 cash deposits of $8,000 to $10,000 within 7 days, totaling $38,035.
- C-12: an $83,934 manual debit on 20 February 2026 that employee E021 both created and approved.

## Remediation and re-testing

Two rounds of fixes cleared 5 controls and cut exceptions by 53%, from 106 to 50. Each fixed control re-tested at zero exceptions on the next run.

| Run | Change before the run | Controls passing | Exceptions | Est. impact ($) |
| --- | --- | --- | --- | --- |
| 1. Baseline | None | 0 of 12 | 106 | 921,130 |
| 2. First fixes | C-01 fees refunded, C-02 duplicates reversed, C-07 late CTRs filed | 3 of 12 | 77 | 765,776 |
| 3. Second fixes | C-05 KYC reviews completed, C-10 loans repriced | 5 of 12 | 50 | 758,196 |

Impact fell less than exceptions because the fixed controls were mostly low-dollar. C-07 accounted for $154,619 of the $162,934 reduction.

Seven controls remain open:

- **Preventive controls with no fix yet:** C-03, C-04 and C-12. These need retroactive approval and workflow changes from Credit Risk and Payment Operations.
- **Detective controls:** C-06, C-08, C-09 and C-11. Their exceptions become investigation cases rather than data fixes, so they stay open until each case is closed.

## Data quality results

Six of 11 data quality checks failed, affecting 21 records in total. The results were identical across all three runs because remediation targeted controls, not source data.

| Check | Table | Dimension | Rule | Failed rows | Rows checked |
| --- | --- | --- | --- | --- | --- |
| DQ-01 | customers | Completeness | Date of birth is populated | 5 | 2,001 |
| DQ-02 | transactions | Uniqueness | Transaction ids are unique | 2 | 66,815 |
| DQ-03 | transactions | Referential integrity | Every transaction belongs to a known account | 3 | 66,815 |
| DQ-04 | transactions | Validity | Amounts are positive | 4 | 66,815 |
| DQ-05 | transactions | Validity | No transactions dated after the business date | 2 | 66,815 |
| DQ-07 | accounts | Reconciliation | Deposit balance equals opening balance plus net transactions | 5 | 2,001 |

Passing checks: DQ-06 timeliness, DQ-08 customer id uniqueness, DQ-09 product codes, DQ-10 account-to-customer links, and DQ-11 non-negative payments.

The reconciliation breaks (DQ-07) matter most. Five deposit balances do not match their transaction history, which points to a ledger or posting problem that the account owners should investigate before month-end close. The duplicate and orphan transactions (DQ-02, DQ-03) suggest a load process that needs idempotency and referential checks.

## Fraud and conduct analytics

The analytics raised 5 alerts: 3 unusual employees, 1 fraud ring and 1 mule account. Both planted insiders ranked first and second, and the ring and mule account were found exactly.

### Insider risk

An Isolation Forest scored all 60 employees on access volume, customers viewed, after-hours activity, data exports and manual payments. It flagged the top 5% (3 employees).

| Rank | Employee | Role | Anomaly score | Customers viewed | After-hours access | Data exports | Manual payments ($) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | E030 | Operations | 0.818 | 508 | 51% | 158 | 499,527 |
| 2 | E027 | Banker | 0.810 | 491 | 53% | 156 | 339,649 |
| 3 | E040 | Operations | 0.583 | 207 | 0% | 13 | 238,338 |
| Median employee |  |  |  | 236 | 0% | 8 | 32,483 |

E030 and E027 are the planted insiders. Each viewed about twice as many customers as the median employee, did over half of it after hours, and exported data about 20 times as often. E040 is most likely a false positive: no after-hours activity, with a high score driven only by large manual payment value. An analyst should clear it after a short review.

### Fraud ring and mule account

A graph linking customers to devices and addresses found one ring. Six customers (C00078, C00395, C00430, C00508, C01553 and C01891) share two devices, DR-01 and DR-02, and one address, 1990 Summer St, Worcester MA. No other group of three or more customers shares a device or address.

All six sent ACH transfers to account A003657, opened on 11 October 2026. Between 22 October and 24 November it received $79,501 from the six ring members, and it then wired funds to an offshore counterparty. A new account receiving money from several linked customers is a classic mule pattern; the account should be frozen pending review and assessed for a SAR.

## Issues raised and evidence

The baseline run raised 12 issues, one per failing control, and the final run left 7 open. All 12 drafts passed automated validation and are awaiting human review.

Each failing control produced an evidence pack in `evidence/<run id>/<control>/`:

- `exceptions.csv`: every failing record, from a full-population test.
- `query.sql`: the exact population and exception SQL that ran.
- `evidence.json`: run metadata, counts, a row-count check and a SHA-256 hash of the exceptions file.
- `issue_draft.md`: a draft in Criteria, Condition, Cause, Effect and Recommendation form.

Validation confirmed each draft quotes the exact exception and population counts, contains all five sections, and includes no unmasked customer, account or employee ids. Causes are written as hypotheses for the control owner to confirm.

| Issue (baseline run) | Owner | Validation | Status | Evidence hash (first 16) |
| --- | --- | --- | --- | --- |
| C-01 Late fee accuracy | Card Operations | Passed | Pending review | 882e909b6a163381 |
| C-02 Duplicate fee prevention | Card Operations | Passed | Pending review | c7d9ab9c43d82d60 |
| C-03 Credit limit increase approval | Credit Risk | Passed | Pending review | 7ad3d0bb75b3faa1 |
| C-04 Limit change segregation of duties | Credit Risk | Passed | Pending review | 84c82ef7919553d7 |
| C-05 KYC periodic review | KYC Operations | Passed | Pending review | 57d6efaf7f7ae758 |
| C-06 Dormant account reactivation | Deposit Operations | Passed | Pending review | 3f509a4385f4a7a3 |
| C-07 Currency transaction reporting | BSA/AML Compliance | Passed | Pending review | eeec9364d42a2928 |
| C-08 Employee access to related customers | HR and Conduct Risk | Passed | Pending review | 676b19ffbad61d95 |
| C-09 Closed account activity | Deposit Operations | Passed | Pending review | 4696b02b7c9ca27f |
| C-10 Loan pricing within approved band | Lending | Passed | Pending review | c6b8716ab0f61a09 |
| C-11 Cash structuring detection | BSA/AML Compliance | Passed | Pending review | 59ff88022db83a3c |
| C-12 Manual payment maker-checker | Payment Operations | Passed | Pending review | 665cd5a554d9584f |

The issues for C-01, C-02, C-05, C-07 and C-10 can be closed once a reviewer confirms the re-test results.

## Control validation and limitations

Every control and data quality check found exactly its planted breaches: 100% recall and 100% precision. All 27 automated tests passed in 6.8 seconds.

| Test area | Tests | Result |
| --- | --- | --- |
| Each control matches its planted breaches | 12 | Passed |
| Each data quality check matches its planted defects | 6 | Passed |
| Clean checks pass, population covers exceptions, rating logic | 3 | Passed |
| Remediation clears preventive controls only | 1 | Passed |
| Insiders in top 3, ring and mule found exactly | 2 | Passed |
| Evidence packs complete and hashed; ID masking; draft validator | 3 | Passed |

The same exact-match result held across five other random seeds (1, 2, 3, 11 and 99), so it does not depend on one lucky dataset.

Limitations:

- **Synthetic data.** The controls find patterns that were deliberately planted. The method carries over to real data; the specific results do not.
- **Indicative impact.** Impact measures differ by control, so the totals mix fees, exposure and transaction values.
- **Template drafts.** This run used the offline template. LLM drafting was not exercised because no API key was set.
- **SAS programs not run.** The SAS versions of C-01 and C-04 have not been executed here; their parallel-run reconciliation needs a SAS environment.
- **Unsupervised model.** The employee model has no labels, so its false positive rate is not measured. One of three flags (E040) is likely a false positive.

## Recommendations and next steps

The priority is the four High residual risk controls, which hold $675,578 of the $758,196 still open.

| Priority | Action | Control | Owner |
| --- | --- | --- | --- |
| 1 | Recall or confirm the 7 self-approved manual payments; enforce maker-checker in the payment system | C-12 | Payment Operations |
| 2 | Open AML cases for the 5 structuring customers and assess SAR filing | C-11 | BSA/AML Compliance |
| 3 | Freeze mule account A003657, investigate the six-customer ring, and assess a SAR | Fraud analytics | Fraud Operations |
| 4 | Obtain retroactive approval for the 10 unapproved limit increases; make the approver field mandatory above $5,000 | C-03 | Credit Risk |
| 5 | Re-approve the 8 self-approved limit changes; block self-approval in the workflow tool | C-04 | Credit Risk |
| 6 | Investigate insiders E030 and E027; clear E040 after review | Insider risk | HR and Conduct Risk |
| 7 | Verify the 6 dormant-account debits with customers; add hold-and-verify on reactivation | C-06 | Deposit Operations |
| 8 | Review the 8 related-customer accesses; add the relationship register to access control | C-08 | HR and Conduct Risk |
| 9 | Reverse the 6 postings to closed accounts; fix closure status propagation | C-09 | Deposit Operations |
| 10 | Investigate the 5 deposit reconciliation breaks before month-end close | DQ-07 | Finance and Deposit Operations |

For the project itself, the next steps are:

- [ ] Review and approve the 12 drafted issues in the dashboard’s Issue review tab
- [ ] Re-run with `ANTHROPIC_API_KEY` set to test LLM drafting and its validation
- [ ] Run the SAS programs in SAS OnDemand for Academics and confirm zero parallel-run differences
- [ ] Schedule the Prefect flow for daily runs

## Appendix: pipeline console output

Output from `make demo` on 23 December 2026. Data quality lines for runs 2 and 3 are omitted because they match run 1.

### Run 1: baseline

```
== 1. Generate synthetic bank
Simulated bank: customers=2,001, accounts=3,657, transactions=66,815, card_statements=13,603, fees=2,131, limit_changes=618, employee_access_log=15,603, planted_issues=136

Run id: RUN-20261130-144557507  (business date 2026-11-30)

== 2. Data quality checks
  DQ-01 customers        Completeness           failed=  5/2,001   FAIL
  DQ-02 transactions     Uniqueness             failed=  2/66,815  FAIL
  DQ-03 transactions     Referential integrity  failed=  3/66,815  FAIL
  DQ-04 transactions     Validity               failed=  4/66,815  FAIL
  DQ-05 transactions     Validity               failed=  2/66,815  FAIL
  DQ-06 transactions     Timeliness             failed=  0/1       PASS
  DQ-07 accounts         Reconciliation         failed=  5/2,001   FAIL
  DQ-08 customers        Uniqueness             failed=  0/2,001   PASS
  DQ-09 accounts         Validity               failed=  0/3,657   PASS
  DQ-10 accounts         Referential integrity  failed=  0/3,657   PASS
  DQ-11 card_statements  Consistency            failed=  0/13,603  PASS

== 3. Automated controls (full population)
  C-01 Late fee accuracy                        population= 1,377  exceptions= 12  FAIL
  C-02 Duplicate fee prevention                 population= 2,044  exceptions=  9  FAIL
  C-03 Credit limit increase approval           population=   238  exceptions= 10  FAIL
  C-04 Limit change segregation of duties       population=   431  exceptions=  8  FAIL
  C-05 KYC periodic review                      population= 2,001  exceptions= 20  FAIL
  C-06 Dormant account reactivation             population= 1,153  exceptions=  6  FAIL
  C-07 Currency transaction reporting           population=    48  exceptions=  8  FAIL
  C-08 Employee access to related customers     population=15,603  exceptions=  8  FAIL
  C-09 Closed account activity                  population= 3,573  exceptions=  6  FAIL
  C-10 Loan pricing within approved band        population=   494  exceptions=  7  FAIL
  C-11 Cash structuring detection               population= 1,973  exceptions=  5  FAIL
  C-12 Manual payment maker-checker             population=    37  exceptions=  7  FAIL

== 4. Fraud and conduct analytics
  Employee anomaly model: 3 flagged; top 3 = E030, E027, E040
  Fraud rings: 1 ring(s), 6 customers
  Mule accounts: 1

== 5. Evidence packs and issue drafts
  Evidence packs written to evidence/RUN-20261130-144557507  |  issue drafting: template (set ANTHROPIC_API_KEY to enable LLM drafting)

== 6. Export CSVs for BI tools and SAS
  Wrote data/exports

Done. 12 controls tested, 0 passed, 106 exceptions, $921,129.90 estimated impact.
```

### Run 2: after first fixes

```
== 1b. Apply remediation
  C-01: Refund late fees charged on on-time payments
  C-02: Reverse duplicate fees
  C-07: File late CTRs

Run id: RUN-20261130-144600131  (business date 2026-11-30)

== 3. Automated controls (full population)
  C-01 Late fee accuracy                        population= 1,356  exceptions=  0  PASS
  C-02 Duplicate fee prevention                 population= 2,032  exceptions=  0  PASS
  C-03 Credit limit increase approval           population=   238  exceptions= 10  FAIL
  C-04 Limit change segregation of duties       population=   431  exceptions=  8  FAIL
  C-05 KYC periodic review                      population= 2,001  exceptions= 20  FAIL
  C-06 Dormant account reactivation             population= 1,153  exceptions=  6  FAIL
  C-07 Currency transaction reporting           population=    48  exceptions=  0  PASS
  C-08 Employee access to related customers     population=15,603  exceptions=  8  FAIL
  C-09 Closed account activity                  population= 3,573  exceptions=  6  FAIL
  C-10 Loan pricing within approved band        population=   494  exceptions=  7  FAIL
  C-11 Cash structuring detection               population= 1,973  exceptions=  5  FAIL
  C-12 Manual payment maker-checker             population=    37  exceptions=  7  FAIL

Done. 12 controls tested, 3 passed, 77 exceptions, $765,776.29 estimated impact.
```

### Run 3: after second fixes

```
== 1b. Apply remediation
  C-05: Complete overdue KYC reviews
  C-10: Reprice loans to the approved band

Run id: RUN-20261130-144602747  (business date 2026-11-30)

== 3. Automated controls (full population)
  C-01 Late fee accuracy                        population= 1,356  exceptions=  0  PASS
  C-02 Duplicate fee prevention                 population= 2,032  exceptions=  0  PASS
  C-03 Credit limit increase approval           population=   238  exceptions= 10  FAIL
  C-04 Limit change segregation of duties       population=   431  exceptions=  8  FAIL
  C-05 KYC periodic review                      population= 2,001  exceptions=  0  PASS
  C-06 Dormant account reactivation             population= 1,153  exceptions=  6  FAIL
  C-07 Currency transaction reporting           population=    48  exceptions=  0  PASS
  C-08 Employee access to related customers     population=15,603  exceptions=  8  FAIL
  C-09 Closed account activity                  population= 3,573  exceptions=  6  FAIL
  C-10 Loan pricing within approved band        population=   494  exceptions=  0  PASS
  C-11 Cash structuring detection               population= 1,973  exceptions=  5  FAIL
  C-12 Manual payment maker-checker             population=    37  exceptions=  7  FAIL

Done. 12 controls tested, 5 passed, 50 exceptions, $758,195.74 estimated impact.
```

### Tests

```
27 passed in 6.78s
```
