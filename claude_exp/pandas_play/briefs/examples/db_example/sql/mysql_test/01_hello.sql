-- Connection: mysql_local. Asks for user id / password once per session
-- (per / password_per on the local test container).
PRAGMA print = 'hello from mysql';
-- SELECT VERSION() AS version, CURRENT_USER() AS mex, NOW() AS now_ts;

select * from accounts_all;
SELECT name, type
FROM sqlite_master
WHERE type IN ('table', 'view')
  AND name LIKE 'accounts%'
ORDER BY name;

select * from accounts_all;
select * from accounts_first_last;