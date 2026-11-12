-- Connection: db2_local.  First check of PRAGMA load_local from DB2: downloads the
-- one-row result into sqlite_test.  Note DB2 returns UPPERCASE column names (DB_NAME,
-- ME, NOW_TS) -- and field_definitions.csv matches names exactly as the source
-- returns them.  Look at it afterwards:  SELECT * FROM db2_hello  (on sqlite_test).
SELECT CURRENT SERVER    AS db_name,
       CURRENT USER      AS me,
       CURRENT TIMESTAMP AS now_ts
FROM SYSIBM.SYSDUMMY1;
PRAGMA load_local = 'db2_hello --conn sqlite_test';
