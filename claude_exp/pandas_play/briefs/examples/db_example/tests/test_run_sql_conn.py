"""Tests for run_sql.py --conn (connections.json) alongside the legacy flags.

Run:  python3 -m pytest tests/test_run_sql_conn.py -v   (from db_example/)
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)


class ConnCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        cfg = self.dir / "config.json"
        cfg.write_text(json.dumps({"db_storage_dir": str(self.dir / "db")}))
        self.conns = self.dir / "connections.json"
        self.conns.write_text(json.dumps({
            "sqlite_tmp": {"driver": "sqlite", "config": str(cfg), "db": "t"},
        }))
        (self.dir / "s.sql").write_text(
            "CREATE TABLE t (a INTEGER);\nINSERT INTO t VALUES (5);\nSELECT a FROM t;\n")

    def tearDown(self):
        self.tmp.cleanup()

    def run_sql(self, *args):
        return subprocess.run(
            [sys.executable, str(HERE / "run_sql.py"), str(self.dir / "s.sql"),
             "--connections", str(self.conns), *args],
            capture_output=True, text=True, cwd=self.dir)

    def test_conn_runs_script_on_sqlite(self):
        r = self.run_sql("--conn", "sqlite_tmp")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("5", r.stdout)

    def test_unreachable_server_is_a_clean_error_not_a_traceback(self):
        self.conns.write_text(json.dumps({"dead": {"driver": "mysql", "host": "127.0.0.1", "port": 1}}))
        env = {**__import__("os").environ, "SQL_USER_DEAD": "u", "SQL_PASSWORD_DEAD": "p"}
        r = subprocess.run(
            [sys.executable, str(HERE / "run_sql.py"), str(self.dir / "s.sql"),
             "--connections", str(self.conns), "--conn", "dead"],
            capture_output=True, text=True, cwd=self.dir, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("mysql", r.stderr)

    def test_unknown_conn_fails_and_lists_names(self):
        r = self.run_sql("--conn", "nope")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sqlite_tmp", r.stderr)

    def test_conn_and_env_together_rejected(self):
        r = self.run_sql("--conn", "sqlite_tmp", "--env", "test")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--conn", r.stderr)

    def test_one_of_conn_env_config_required(self):
        r = self.run_sql()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--conn", r.stderr)


if __name__ == "__main__":
    unittest.main()
