-- Connection: mysql_local.  Step 1 of 2.
-- Select ONE record in MySQL and copy it into the sqlite_prod connection
-- (no --conn on the pragma = the default local target, sqlite_prod).
-- Re-run it and 'created' changes (NOW()): the local table is replaced each time.
-- Step 2: run sql/sqlite_test/05_query_one_record_from_prod.sql on sqlite_prod.
CREATE DATABASE IF NOT EXISTS per_test;
USE per_test;
DROP TABLE IF EXISTS src_person;
CREATE TABLE src_person (id INT, name VARCHAR(30), city VARCHAR(30), created DATETIME);
INSERT INTO src_person VALUES (1, 'Anna', 'Copenhagen', '2026-11-12 14:03:00');
INSERT INTO src_person VALUES (2, 'Bo',   'Aarhus',     NOW());
SELECT id, name, city, created FROM src_person WHERE id = 2;
PRAGMA load_local = 'one_record';
