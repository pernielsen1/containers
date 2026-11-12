-- Connection: mysql_local.  Same download, but WITHOUT --conn: the target is the
-- default local connection, sqlite_prod (the prod sqlite db in your temp dir).
-- Only the table dl_customers is touched.  Two loads in one script are fine --
-- each uses the latest result set before it.
CREATE DATABASE IF NOT EXISTS per_test;
USE per_test;
SELECT id, name, amount, born, created, note FROM src_customers ORDER BY id;
PRAGMA load_local = 'dl_customers';
SELECT id, name FROM src_customers WHERE id <= 2 ORDER BY id;
PRAGMA load_local = 'dl_customers_top2';
