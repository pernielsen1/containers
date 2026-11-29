"""Tests for the two location settings:
  app_config.json {"connections": path}        where connections.json lives
  connections.json "field_definitions": path   typing file for one connection
Relative paths resolve against the folder of the file that contains them.

Run:  python3 -m pytest tests/test_connection_config.py -v   (from db_example/)
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sql_ui
from connections import DEFAULT_CONNECTIONS, connections_path, field_definitions_for

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)
HEADER = "table;field;type;sql_column_name\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name).resolve()

    def tearDown(self):
        self.tmp.cleanup()


class TestConnectionsPath(TmpCase):
    def setUp(self):
        super().setUp()
        self.app_config = self.dir / "app" / "app_config.json"
        self.configured = write(self.dir / "app" / "mine" / "connections.json", "{}")

    def configure(self, content):
        write(self.app_config, content if isinstance(content, str) else json.dumps(content))

    def resolve(self, *args, **kwargs):
        return connections_path(*args, app_config=self.app_config, **kwargs)

    def test_no_app_config_means_the_root_file(self):
        self.assertEqual(self.resolve(), DEFAULT_CONNECTIONS)

    def test_empty_app_config_means_the_root_file(self):
        self.configure({})
        self.assertEqual(self.resolve(), DEFAULT_CONNECTIONS)

    def test_absolute_path(self):
        self.configure({"connections": str(self.configured)})
        self.assertEqual(self.resolve(), self.configured)

    def test_relative_path_is_relative_to_app_config(self):
        self.configure({"connections": "mine/connections.json"})
        self.assertEqual(self.resolve(), self.configured)

    def test_tilde_is_expanded(self):
        self.configure({"connections": "~/connections.json"})
        home_file = write(self.dir / "home" / "connections.json", "{}")
        with mock.patch.dict(os.environ, {"HOME": str(self.dir / "home")}):
            self.assertEqual(self.resolve(), home_file)

    def test_explicit_beats_config_dir_beats_app_config(self):
        self.configure({"connections": str(self.configured)})
        config_files = {"connections.json": self.dir / "cd" / "connections.json"}
        self.assertEqual(self.resolve("x.json", config_files), Path("x.json"))
        self.assertEqual(self.resolve(None, config_files), config_files["connections.json"])

    def test_broken_app_config_does_not_matter_when_overridden(self):
        self.configure("not json")
        self.assertEqual(self.resolve("x.json"), Path("x.json"))

    def test_missing_configured_file_is_fatal(self):
        self.configure({"connections": "nope.json"})
        with self.assertRaises(SystemExit) as ctx:
            self.resolve()
        self.assertIn("app_config.json", str(ctx.exception))
        self.assertIn("nope.json", str(ctx.exception))

    def test_bad_app_config_is_fatal(self):
        for content in ("not json", "[]", {"conections": "mine/connections.json"},
                        {"connections": ""}, {"connections": 5}, {"connections": None}):
            with self.subTest(content=content):
                self.configure(content)
                with self.assertRaises(SystemExit) as ctx:
                    self.resolve()
                self.assertIn("app_config.json", str(ctx.exception))


class TestFieldDefinitionsFor(TmpCase):
    def setUp(self):
        super().setUp()
        self.conns = self.dir / "c" / "connections.json"
        self.defs = write(self.dir / "c" / "defs" / "f.csv", HEADER)

    def resolve(self, cfg):
        return field_definitions_for("my_conn", cfg, self.conns)

    def test_no_setting(self):
        self.assertIsNone(self.resolve({"driver": "sqlite"}))

    def test_relative_to_connections_json(self):
        self.assertEqual(self.resolve({"field_definitions": "defs/f.csv"}), self.defs)

    def test_absolute(self):
        self.assertEqual(self.resolve({"field_definitions": str(self.defs)}), self.defs)

    def test_missing_file_is_fatal(self):
        with self.assertRaises(SystemExit) as ctx:
            self.resolve({"field_definitions": "nope.csv"})
        self.assertIn("my_conn", str(ctx.exception))
        self.assertIn("nope.csv", str(ctx.exception))

    def test_bad_value_is_fatal(self):
        for value in ("", 5, None):
            with self.subTest(value=value):
                with self.assertRaises(SystemExit) as ctx:
                    self.resolve({"field_definitions": value})
                self.assertIn("field_definitions", str(ctx.exception))


class RunCase(TmpCase):
    """Two sqlite connections, 'src' and 'dst', in a connections.json outside
    the app folder; the script runs from yet another folder."""

    def setUp(self):
        super().setUp()
        sqlcfg = write(self.dir / "config.json", json.dumps({"db_storage_dir": str(self.dir / "db")}))
        self.cfg_dir = self.dir / "cfg"
        self.conns = self.cfg_dir / "connections.json"
        self.connections = {n: {"driver": "sqlite", "config": str(sqlcfg), "db": n} for n in ("src", "dst")}
        self.save_connections()
        self.work = self.dir / "work"
        write(self.work / "in.csv", "a_key;b_key\n42;7\n")
        self.script = write(self.work / "s.sql",
                            "PRAGMA load_table = 'in.csv t';\n"
                            "SELECT typeof(a_key) || '/' || typeof(b_key) AS types FROM t;\n")

    def save_connections(self):
        write(self.conns, json.dumps(self.connections))

    def set_defs(self, conn, name, rows):
        write(self.cfg_dir / name, HEADER + rows)
        self.connections[conn]["field_definitions"] = name
        self.save_connections()

    def run_sql(self, *args, app=HERE):
        return subprocess.run([sys.executable, str(app / "run_sql.py"), str(self.script), *args],
                              capture_output=True, text=True, cwd=self.work)

    def assert_ok(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def column_types(self, db, table):
        con = sqlite3.connect(self.dir / "db" / f"{db}.db")
        try:
            return {row[1]: row[2] for row in con.execute(f'PRAGMA table_info("{table}")')}
        finally:
            con.close()


class TestPerConnectionFieldDefinitions(RunCase):
    def run_src(self, *args):
        return self.run_sql("--conn", "src", "--connections", str(self.conns), *args)

    def test_load_table_uses_the_connections_file(self):
        self.set_defs("src", "src.csv", "t;a_key;integer;\n")
        r = self.run_src()
        self.assert_ok(r)
        self.assertIn("integer/text", r.stdout)

    def test_without_setting_the_global_file_applies(self):
        r = self.run_src()
        self.assert_ok(r)
        self.assertIn("text/text", r.stdout)

    def test_another_connections_setting_is_ignored(self):
        self.set_defs("dst", "dst.csv", "t;a_key;integer;\n")
        r = self.run_src()
        self.assert_ok(r)
        self.assertIn("text/text", r.stdout)

    def test_replaces_the_config_dir_file_without_merging(self):
        config_dir = self.dir / "config_dir"
        write(config_dir / "connections.json", "{}")
        shutil.copy(HERE / "udf_definitions.csv", config_dir)
        write(config_dir / "field_definitions.csv", HEADER + "t;b_key;integer;\n")
        self.set_defs("src", "src.csv", "t;a_key;integer;\n")
        r = self.run_src("--config-dir", str(config_dir))
        self.assert_ok(r)
        self.assertIn("integer/text", r.stdout)

    def test_load_local_uses_the_source_connections_file(self):
        self.set_defs("src", "src.csv", "copy;a;integer;\n")
        self.set_defs("dst", "dst.csv", "copy;b;integer;\n")
        write(self.script, "SELECT '1' AS a, '2' AS b;\nPRAGMA load_local = 'copy --conn dst';\n")
        self.assert_ok(self.run_src())
        self.assertEqual(self.column_types("dst", "copy"), {"a": "INTEGER", "b": "TEXT"})

    def test_conversion_error_names_the_file_used(self):
        self.set_defs("src", "src_types.csv", "copy;a;integer;\n")
        write(self.script, "SELECT 'x' AS a;\nPRAGMA load_local = 'copy --conn dst';\n")
        r = self.run_src()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("typed in src_types.csv", r.stderr)

    def test_missing_file_stops_before_any_statement(self):
        self.connections["src"]["field_definitions"] = "nope.csv"
        self.save_connections()
        write(self.script, "PRAGMA print = 'started';\nSELECT 1;\n")
        r = self.run_src()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("nope.csv", r.stderr)
        self.assertNotIn("started", r.stdout)

    def test_relative_connections_flag(self):
        self.set_defs("src", "src.csv", "t;a_key;integer;\n")
        r = self.run_sql("--conn", "src", "--connections", "../cfg/connections.json")
        self.assert_ok(r)
        self.assertIn("integer/text", r.stdout)

    def test_sql_ui_run_uses_the_connections_file(self):
        self.set_defs("src", "src.csv", "t;a_key;integer;\n")
        server = sql_ui.create_server(self.work, port=0, connections=self.conns)
        try:
            result = sql_ui.run_script(server, self.script, "src")
        finally:
            server.server_close()
        self.assertEqual(result["exit"], 0, result["output"])
        self.assertIn("integer/text", result["output"])


class TestSqlUiRelativePaths(RunCase):
    """sql_ui started outside the app folder: relative flags mean relative to
    where it was started, although run_sql.py runs in the app folder."""

    def run_from_work(self, **flags):
        old = os.getcwd()
        os.chdir(self.work)
        try:
            server = sql_ui.create_server(self.work, port=0, **flags)
            try:
                result = sql_ui.run_script(server, self.script, "src")
            finally:
                server.server_close()
        finally:
            os.chdir(old)
        self.assertEqual(result["exit"], 0, result["output"])
        return result["output"]

    def test_relative_connections(self):
        self.set_defs("src", "src.csv", "t;a_key;integer;\n")
        self.assertIn("integer/text", self.run_from_work(connections="../cfg/connections.json"))

    def test_relative_config_dir(self):
        shutil.copy(HERE / "udf_definitions.csv", self.cfg_dir)
        write(self.cfg_dir / "field_definitions.csv", HEADER + "t;b_key;integer;\n")
        self.assertIn("text/integer", self.run_from_work(config_dir="../cfg"))


class TestAppConfig(RunCase):
    """Runs a copy of the app, so its app_config.json can be written freely."""

    def setUp(self):
        super().setUp()
        self.app = self.dir / "app"
        self.app.mkdir()
        for path in [*HERE.glob("*.py"), *HERE.glob("*.csv")]:
            shutil.copy(path, self.app)
        shutil.copytree(HERE / "db_drivers", self.app / "db_drivers",
                        ignore=shutil.ignore_patterns("__pycache__"))
        write(self.app / "connections.json", "{}")
        self.set_defs("src", "src.csv", "t;a_key;integer;\n")
        write(self.app / "app_config.json", json.dumps({"connections": "../cfg/connections.json"}))

    def test_run_sql_reads_the_configured_connections(self):
        r = self.run_sql("--conn", "src", app=self.app)
        self.assert_ok(r)
        self.assertIn("integer/text", r.stdout)

    def test_connections_flag_beats_app_config(self):
        r = self.run_sql("--conn", "src", "--connections", str(self.app / "connections.json"), app=self.app)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown connection", r.stderr)

    def test_sql_ui_reads_the_configured_connections(self):
        with mock.patch("connections.APP_CONFIG", self.app / "app_config.json"):
            server = sql_ui.create_server(self.work, port=0)
        try:
            self.assertEqual(Path(server.connections).resolve(), self.conns)
        finally:
            server.server_close()

    def test_sql_ui_rejects_a_missing_configured_file_at_start(self):
        write(self.app / "app_config.json", json.dumps({"connections": "nope.json"}))
        with mock.patch("connections.APP_CONFIG", self.app / "app_config.json"):
            with self.assertRaises(SystemExit) as ctx:
                sql_ui.create_server(self.work, port=0)
        self.assertIn("nope.json", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
