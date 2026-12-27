# Issue draft: C-07 Currency transaction reporting

*Source: TEMPLATE. Validation: PASSED. All checks passed.*
*Status: pending human review. Evidence hash: eeec9364d42a29285979832f677276ea173e751485486e5fb975c297b97a140c*

### Criteria
Cash transactions of $10,000 or more must have a Currency Transaction Report (CTR) filed.

### Condition
Automated testing of the full population on 2026-11-30 found 8 exceptions out of 48 records tested (16.67%). Estimated financial impact is $154,618.61.

### Cause
To be confirmed by the control owner (BSA/AML Compliance). Working hypothesis: the preventive check that should enforce this policy is missing or can be bypassed in the source system.

### Effect
Missing CTRs are a direct Bank Secrecy Act violation and can lead to civil money penalties. Inherent risk is High; with the control failing, residual risk remains High.

### Recommendation
File late CTRs immediately; add a hard stop in the teller system until the CTR is captured. Re-run control C-07 after remediation to confirm zero exceptions.

