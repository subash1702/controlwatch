/*--------------------------------------------------------------------------------
  C-01 Late fee accuracy (SAS version)

  Same test as C-01 in src/controlwatch/controls.py, written in SAS PROC SQL for teams
  that run controls in SAS. It then reconciles its result against the Python run
  ("parallel run"), which is how a migrated control is validated before go-live.

  How to run (SAS OnDemand for Academics is free):
    1. Run the Python pipeline so data/exports/*.csv exists.
    2. Upload fees.csv, card_statements.csv and control_exceptions.csv.
    3. Set &root below to the upload folder and submit.
--------------------------------------------------------------------------------*/
%let root = ~/controlwatch/exports;

proc import datafile="&root./fees.csv" out=work.fees dbms=csv replace;
  guessingrows=max;
run;
proc import datafile="&root./card_statements.csv" out=work.stmts dbms=csv replace;
  guessingrows=max;
run;

proc sql noprint;
  /* Population: every late fee charged */
  select count(*) into :population trimmed
  from work.fees where fee_type = 'LATE_FEE';

  /* Exceptions: late fee charged although the minimum was paid on or before the due date */
  create table work.c01_exceptions as
  select f.fee_id        as record_key length=20,
         f.amount        as impact_amount,
         s.statement_id, s.due_date, s.payment_date, s.amount_paid, s.min_due
  from work.fees f
  inner join work.stmts s on f.statement_id = s.statement_id
  where f.fee_type = 'LATE_FEE'
    and not missing(s.payment_date)
    and s.payment_date <= s.due_date
    and s.amount_paid  >= s.min_due
  order by record_key;

  select count(*), sum(impact_amount) into :exceptions trimmed, :impact trimmed
  from work.c01_exceptions;
quit;

%put NOTE: C-01 population=&population exceptions=&exceptions impact=&impact;

/* ---- Parallel run: compare with the latest Python result for C-01 ---- */
proc import datafile="&root./control_exceptions.csv" out=work.py_exc dbms=csv replace;
  guessingrows=max;
run;

proc sql noprint;
  select max(run_id) into :latest_run trimmed from work.py_exc;
  create table work.c01_recon as
  select coalesce(a.record_key, b.record_key) as record_key length=20,
         case when a.record_key is null then 'Python only'
              when b.record_key is null then 'SAS only'
              else 'Both' end as found_in
  from work.c01_exceptions a
  full join (select record_key from work.py_exc
             where control_id = 'C-01' and run_id = "&latest_run") b
    on a.record_key = b.record_key;
  select count(*) into :breaks trimmed from work.c01_recon where found_in ne 'Both';
quit;

%put NOTE: Parallel run against &latest_run: &breaks differences (0 means SAS and Python agree);

title "C-01 Late fee accuracy: &exceptions exceptions out of &population late fees";
proc print data=work.c01_exceptions noobs; run;
title "SAS vs Python reconciliation";
proc freq data=work.c01_recon; tables found_in / nocum; run;
title;
