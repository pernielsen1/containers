-- shows how a_key is typed: text without --config-dir, integer with --config-dir test_config
DROP TABLE IF EXISTS test_csv_a_key;
PRAGMA load_table = '../../test_csv_a_key.csv test_csv_a_key';
SELECT a_key, typeof(a_key) AS a_key_type FROM test_csv_a_key;
