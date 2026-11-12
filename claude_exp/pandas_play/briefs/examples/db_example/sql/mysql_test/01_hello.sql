-- Connection: mysql_local. Asks for user id / password once per session
-- (per / password_per on the local test container).
PRAGMA print = 'hello from mysql';
SELECT VERSION() AS version, CURRENT_USER() AS mex, NOW() AS now_ts;
