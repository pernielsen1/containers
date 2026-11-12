-- Connection: sqlite_test.  Run sql/mysql_test/04_load_local.sql first (on mysql_local).
-- Shows the local copy and the column types it got: typed columns from
-- field_definitions.csv are integer / real, everything else is text.
-- Note the real sqlite types, and that NULLs are real NULLs (shown blank).
SELECT id, name, amount, born, created, note,
       typeof(id) AS t_id, typeof(amount) AS t_amount, typeof(born) AS t_born, typeof(note) AS t_note
FROM dl_customers ORDER BY id;
