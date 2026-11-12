-- Connection: sqlite_prod  (pick sqlite_prod in the dropdown -- that is where step 1 put it).
-- Step 2 of 2.  Run sql/mysql_test/06_one_record_to_prod.sql on mysql_local first.
-- No field_definitions.csv rows for one_record, so every column is TEXT.
SELECT * FROM one_record;
