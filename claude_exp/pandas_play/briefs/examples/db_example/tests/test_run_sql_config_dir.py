"""Tests for --config-dir: connections.json, udf_definitions.csv and
field_definitions.csv are ALL read from the directory; any missing -> fatal,
no fallback to the code directory.

Run:  python3 -m pytest tests/test_run_sql_config_dir.py -v   (from db_example/)
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import sql_ui
from connections import CONFIG_FILES, resolve_config_dir

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)


class ConfigDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        sqlcfg = self.dir / "config.json"
        sqlcfg.write_text(json.dumps({"db_storage_dir": str(self.dir / "db")}))
        self.config = self.dir / "cfg"
        self.config.mkdir()
        (self.config / "connections.json").write_text(json.dumps(
            {"cfg_conn": {"driver": "sqlite", "config": str(sqlcfg), "db": "t"}}))
        (self.config / "udf_definitions.csv").write_text((HERE / "udf_definitions.csv").read_text(encoding="utf-8-sig"),
                                                         encoding="utf-8-sig")
        (self.config / "field_definitions.csv").write_text(
            "table;field;type;sql_column_name\ncfg_t;a_key;integer;\n", encoding="utf-8")
        (self.dir / "in.csv").write_text("a_key\n42\n", encoding="utf-8")
        self.script = self.dir / "s.sql"
        self.script.write_text("PRAGMA load_table = 'in.csv cfg_t';\nSELECT typeof(a_key) AS t FROM cfg_t;\n",
                               encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_sql(self, *args):
        return subprocess.run([sys.executable, str(HERE / "run_sql.py"), str(self.script), *args],
                              capture_output=True, text=True, cwd=self.dir)


class TestConfigDir(ConfigDirCase):
    def test_connections_and_typing_come_from_config_dir(self):
        r = self.run_sql("--conn", "cfg_conn", "--config-dir", str(self.config))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("integer", r.stdout)

    def test_connection_unknown_without_config_dir(self):
        r = self.run_sql("--conn", "cfg_conn")       # root connections.json has no cfg_conn
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown connection", r.stdout + r.stderr)

    def test_same_field_is_text_when_config_dir_does_not_type_it(self):
        (self.config / "field_definitions.csv").write_text("table;field;type;sql_column_name\n", encoding="utf-8")
        r = self.run_sql("--conn", "cfg_conn", "--config-dir", str(self.config))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("text", r.stdout)

    def test_missing_directory_is_fatal(self):
        r = self.run_sql("--conn", "cfg_conn", "--config-dir", str(self.dir / "nope"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not a directory", r.stdout + r.stderr)

    def test_each_missing_file_is_fatal_without_fallback(self):
        for name in CONFIG_FILES:
            with self.subTest(missing=name):
                saved = (self.config / name).read_bytes()
                (self.config / name).unlink()
                try:
                    r = self.run_sql("--conn", "cfg_conn", "--config-dir", str(self.config))
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(f"missing {name}", r.stdout + r.stderr)
                finally:
                    (self.config / name).write_bytes(saved)

    def test_connections_flag_overrides_connections_json_only(self):
        other = self.dir / "other.json"
        other.write_text(json.dumps({"other": json.loads((self.config / "connections.json").read_text())["cfg_conn"]}))
        r = self.run_sql("--conn", "other", "--connections", str(other), "--config-dir", str(self.config))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("integer", r.stdout)           # typing still from the config dir

    def test_resolve_config_dir_returns_all_three_paths(self):
        paths = resolve_config_dir(self.config)
        self.assertEqual(set(paths), set(CONFIG_FILES))
        self.assertTrue(all(p.parent == self.config for p in paths.values()))


class TestSqlUiConfigDir(ConfigDirCase):
    def test_create_server_rejects_incomplete_config_dir(self):
        (self.config / "udf_definitions.csv").unlink()
        with self.assertRaises(SystemExit) as ctx:
            sql_ui.create_server(self.dir / "sql", port=0, config_dir=self.config)
        self.assertIn("missing udf_definitions.csv", str(ctx.exception))

    def test_create_server_reads_connections_from_config_dir(self):
        server = sql_ui.create_server(self.dir / "sql", port=0, config_dir=self.config)
        try:
            self.assertEqual(Path(server.connections), self.config / "connections.json")
            self.assertEqual(Path(server.config_dir), self.config)
        finally:
            server.server_close()


if __name__ == "__main__":
    unittest.main()
