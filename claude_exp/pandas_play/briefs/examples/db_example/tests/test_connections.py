"""Tests for connections.py: loading connections.json and mapping the
legacy --env/--db/--config flags onto a sqlite connection.

Run:  python3 -m pytest tests/test_connections.py -v   (from db_example/)
"""
import json
import tempfile
import unittest
from pathlib import Path

from connections import legacy_connection, load_connection


class ConnectionsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "connections.json"
        self.path.write_text(json.dumps({
            "sqlite_prod": {"driver": "sqlite", "env": "prod", "db": "download"},
            "mysql_local": {"driver": "mysql", "host": "127.0.0.1", "port": 3306},
        }))

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_known_connection(self):
        cfg = load_connection("mysql_local", self.path)
        self.assertEqual(cfg["driver"], "mysql")
        self.assertEqual(cfg["port"], 3306)

    def test_unknown_connection_lists_names(self):
        with self.assertRaises(SystemExit) as cm:
            load_connection("nope", self.path)
        self.assertIn("sqlite_prod", str(cm.exception))
        self.assertIn("mysql_local", str(cm.exception))

    def test_missing_driver_key_is_an_error(self):
        self.path.write_text(json.dumps({"bad": {"host": "h"}}))
        with self.assertRaises(SystemExit) as cm:
            load_connection("bad", self.path)
        self.assertIn("driver", str(cm.exception))

    def test_legacy_env_maps_to_sqlite(self):
        cfg = legacy_connection(env="test", config=None, db="download")
        self.assertEqual(cfg, {"driver": "sqlite", "env": "test", "db": "download"})

    def test_legacy_config_overrides_env(self):
        cfg = legacy_connection(env="test", config="/x/config.json", db="t")
        self.assertEqual(cfg, {"driver": "sqlite", "config": "/x/config.json", "db": "t"})


if __name__ == "__main__":
    unittest.main()
