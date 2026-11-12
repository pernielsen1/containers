-- Connection: mysql_local.  PRAGMA load_local: download the LATEST result set into a
-- local sqlite table (replaced on every run).  Target here: sqlite_test.
-- Typing: columns are TEXT unless field_definitions.csv lists (table, field) --
-- for dl_customers that file types id (int), amount (float), born (date),
-- created (datetime); name and note stay TEXT.  NULLs stay NULL.
-- Afterwards run sql/sqlite_test/04_query_downloaded_copy.sql on sqlite_test.
CREATE DATABASE IF NOT EXISTS per_test;
USE per_test;
DROP TABLE IF EXISTS src_customers;
CREATE TABLE src_customers (
    id INT UNSIGNED, name VARCHAR(30), amount DECIMAL(10,2),
    born DATE, created DATETIME, note VARCHAR(30));
INSERT INTO src_customers VALUES
    (1, 'Anna',  1234.50, '1980-05-17', '2026-11-12 14:03:00', 'first'),
    (2, 'Bo',       0.99, '9999-12-31', '2026-11-13 09:00:00', NULL),
    (3, 'Carla', NULL,    NULL,         NULL,                  'no amount');
SELECT id, name, amount, born, created, note FROM src_customers ORDER BY id;
PRAGMA load_local = 'dl_customers --conn sqlite_test';
