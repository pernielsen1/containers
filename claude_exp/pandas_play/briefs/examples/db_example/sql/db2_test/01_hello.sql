-- Connection: db2_local (edit host / port / database in connections.json first).
-- Prerequisite on the DB2 machine:  pip install ibm_db
-- First run asks for user id / password once (kept in memory for the session).
-- Success shows the server, the user you are connected as, and the time.
-- Failures come back as one line (exit 3), e.g. SQL30082N = bad user/password.
PRAGMA print = 'hello from db2';
SELECT CURRENT SERVER    AS db_name,
       CURRENT USER      AS me,
       CURRENT TIMESTAMP AS now_ts
FROM SYSIBM.SYSDUMMY1;
