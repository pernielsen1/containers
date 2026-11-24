"""Tests for PRAGMA fail_if_rows in run_sql.py: rows in the latest result set
stop the script (exit 4), print the message and rows, roll everything back, and
write the rows to $RUN_SQL_EJECT_CSV when set.

Run:  python3 -m pytest tests/test_run_sql_fail_if_rows.py -v   (from db_example/)
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from db_drivers.base import EXIT_CONNECT_FAILED, EXIT_ROWS_FOUND

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)


class FailIfRowsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cfg = self.dir / "config.json"
        self.cfg.write_text(json.dumps({"db_storage_dir": str(self.dir / "db")}))

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, sql_text, **env):
        script = self.dir / "s.sql"
        script.write_text(sql_text, encoding="utf-8")
        child_env = dict(os.environ)
        child_env.pop("RUN_SQL_EJECT_CSV", None)
        child_env.update(env)
        return subprocess.run(
            [sys.executable, str(HERE / "run_sql.py"), str(script), "--db", "t", "--config", str(self.cfg)],
            capture_output=True, text=True, cwd=self.dir, env=child_env)


class TestFailIfRows(FailIfRowsCase):
    def test_exit_code_is_distinct_from_connect_failed(self):
        self.assertEqual(EXIT_ROWS_FOUND, 4)
        self.assertNotEqual(EXIT_ROWS_FOUND, EXIT_CONNECT_FAILED)

    def test_rows_found_stops_with_message_and_rows(self):
        r = self.run_script("SELECT 7 AS bad;\nPRAGMA fail_if_rows = 'found bad';\nSELECT 'later' AS x;")
        self.assertEqual(r.returncode, EXIT_ROWS_FOUND, r.stderr)
        self.assertIn("ERROR: found bad -- 1 row(s) found", r.stdout)
        self.assertIn("bad", r.stdout)
        self.assertIn("7", r.stdout)
        self.assertNotIn("later", r.stdout)         # nothing after the pragma ran

    def test_message_is_optional(self):
        r = self.run_script("SELECT 1 AS x;\nPRAGMA fail_if_rows;")
        self.assertEqual(r.returncode, EXIT_ROWS_FOUND, r.stderr)
        self.assertIn("1 row(s) found", r.stdout)

    def test_empty_result_carries_on(self):
        r = self.run_script("SELECT 1 AS x WHERE 0;\nPRAGMA fail_if_rows = 'never';\nSELECT 'later' AS y;")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("later", r.stdout)

    def test_no_result_set_is_an_error(self):
        r = self.run_script("CREATE TABLE t(a);\nPRAGMA fail_if_rows = 'x';")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotEqual(r.returncode, EXIT_ROWS_FOUND)
        self.assertIn("no result set", r.stdout + r.stderr)

    def test_stop_rolls_back_earlier_inserts(self):
        # DML only: DDL (CREATE TABLE) auto-commits in sqlite/mysql/db2, so the table is made first
        self.assertEqual(self.run_script("CREATE TABLE keep_me(a);").returncode, 0)
        r = self.run_script("INSERT INTO keep_me VALUES (1);\n"
                            "SELECT * FROM keep_me;\nPRAGMA fail_if_rows = 'stop';")
        self.assertEqual(r.returncode, EXIT_ROWS_FOUND, r.stderr)
        r = self.run_script("SELECT count(*) AS n FROM keep_me;")
        self.assertIn("0", r.stdout)                 # the insert was never committed

    def test_empty_result_still_commits(self):
        self.assertEqual(self.run_script("CREATE TABLE kept(a);").returncode, 0)
        r = self.run_script("INSERT INTO kept VALUES (1);\nSELECT * FROM kept WHERE 0;\n"
                            "PRAGMA fail_if_rows = 'x';\nSELECT 1 AS ok;")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1", self.run_script("SELECT count(*) AS n FROM kept;").stdout)

    def test_eject_csv_written_when_env_set(self):
        eject = self.dir / "eject.csv"
        r = self.run_script("SELECT 1 AS a, 'x' AS b;\nPRAGMA fail_if_rows = 'm';", RUN_SQL_EJECT_CSV=str(eject))
        self.assertEqual(r.returncode, EXIT_ROWS_FOUND, r.stderr)
        self.assertEqual(eject.read_text(encoding="utf-8-sig").splitlines(), ["a;b", "1;x"])

    def test_no_eject_file_when_empty(self):
        eject = self.dir / "eject.csv"
        r = self.run_script("SELECT 1 AS a WHERE 0;\nPRAGMA fail_if_rows = 'm';", RUN_SQL_EJECT_CSV=str(eject))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(eject.exists())


if __name__ == "__main__":
    unittest.main()
