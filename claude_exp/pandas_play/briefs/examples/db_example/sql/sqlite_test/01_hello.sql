-- Connection: sqlite_test (or sqlite_prod). Simplest possible check.
PRAGMA print = 'hello from sqlite';
SELECT sqlite_version() AS version, 1 + 1 AS two, date('now') AS today;

SELECT sqlite_version() AS version, 1 + 2 AS three, date('now') AS today;
SELECT c.period, c.cp_id, i.instrument_id, i.instrument_type, i.amount
FROM counterparties_all c
LEFT JOIN instruments_all i USING (period, cp_id)
ORDER BY c.cp_id, c.period, i.instrument_id;

