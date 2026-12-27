/*--------------------------------------------------------------------------------
  C-04 Limit change segregation of duties (SAS version)

  Policy: the person who requests a credit limit change may not approve it.
  Upload limit_changes.csv and control_exceptions.csv from data/exports.
--------------------------------------------------------------------------------*/
%let root = ~/controlwatch/exports;

proc import datafile="&root./limit_changes.csv" out=work.limit_changes dbms=csv replace;
  guessingrows=max;
run;

proc sql noprint;
  select count(*) into :population trimmed
  from work.limit_changes where not missing(approved_by);

  create table work.c04_exceptions as
  select change_id as record_key length=20,
         new_limit - old_limit as impact_amount,
         account_id, requested_by, approved_by, change_date
  from work.limit_changes
  where approved_by = requested_by
  order by record_key;

  select count(*) into :exceptions trimmed from work.c04_exceptions;
quit;

/* Summarize self-approvals by approver: useful for access reviews */
proc sql;
  title "C-04 self-approvals by approver (&exceptions of &population approved changes)";
  select approved_by, count(*) as self_approvals, sum(impact_amount) as total_increase format=dollar12.
  from work.c04_exceptions
  group by approved_by
  order by self_approvals desc;
quit;
title;

/* Parallel run against the Python result */
proc import datafile="&root./control_exceptions.csv" out=work.py_exc dbms=csv replace;
  guessingrows=max;
run;
proc sql noprint;
  select max(run_id) into :latest_run trimmed from work.py_exc;
  create table work.c04_recon as
  select coalesce(a.record_key, b.record_key) as record_key length=20,
         case when a.record_key is null then 'Python only'
              when b.record_key is null then 'SAS only'
              else 'Both' end as found_in
  from work.c04_exceptions a
  full join (select record_key from work.py_exc
             where control_id = 'C-04' and run_id = "&latest_run") b
    on a.record_key = b.record_key;
  select count(*) into :breaks trimmed from work.c04_recon where found_in ne 'Both';
quit;

%put NOTE: C-04 population=&population exceptions=&exceptions;
%put NOTE: Parallel run against &latest_run: &breaks differences (0 means SAS and Python agree);
