-- Connection: sqlite_test (or sqlite_prod). Simplest possible check.
PRAGMA print = 'hello from sqlite';
SELECT sqlite_version() AS version, 1 + 1 AS two, date('now') AS today;

SELECT sqlite_version() AS version, 1 + 2 AS three, date('now') AS today;

