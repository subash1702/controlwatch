-- C-07 Currency transaction reporting
-- Parameters: as_of = 2026-11-30

-- Population
SELECT count(*) FROM transactions WHERE channel = 'CASH' AND amount >= 10000;

-- Exceptions
SELECT txn_id AS record_key, amount AS impact_amount,
               concat('Cash ', direction, ' of $', amount, ' on ', CAST(txn_ts AS DATE),
                      ' (account ', account_id, ') without CTR') AS details
        FROM transactions
        WHERE channel = 'CASH' AND amount >= 10000 AND coalesce(ctr_filed, FALSE) = FALSE;
