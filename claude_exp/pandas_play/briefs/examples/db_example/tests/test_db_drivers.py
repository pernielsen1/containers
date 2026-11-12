"""Tests for the db_drivers package: the DbDriver contract, the registry,
and the sqlite driver.

Run:  python3 -m pytest tests/test_db_drivers.py -v   (from db_example/)
"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from db_drivers import DRIVERS, get_driver, register_driver
from credentials import Credentials
from db_drivers.base import DbConnectionError, DbDriver, NetworkDbDriver, QueryResult


class SqliteDriverCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        cfg = self.dir / "config.json"
        cfg.write_text(json.dumps({"db_storage_dir": str(self.dir / "db")}))
        self.conn_cfg = {"driver": "sqlite", "config": str(cfg), "db": "t"}

    def tearDown(self):
        self.tmp.cleanup()

    def driver(self):
        drv = get_driver("sqlite")(self.conn_cfg)
        drv.connect()
        self.addCleanup(drv.close)
        return drv

    def test_select_returns_columns_and_rows(self):
        drv = self.driver()
        drv.execute("CREATE TABLE t (a INTEGER, b TEXT)")
        drv.execute("INSERT INTO t VALUES (1, 'x'), (2, 'y')")
        res = drv.execute("SELECT a, b FROM t ORDER BY a")
        self.assertIsInstance(res, QueryResult)
        self.assertEqual(res.columns, ["a", "b"])
        self.assertEqual(res.rows, [(1, "x"), (2, "y")])

    def test_action_query_has_no_columns_but_rowcount(self):
        drv = self.driver()
        drv.execute("CREATE TABLE t (a INTEGER)")
        res = drv.execute("INSERT INTO t VALUES (1), (2), (3)")
        self.assertIsNone(res.columns)
        self.assertEqual(res.rowcount, 3)

    def test_ddl_rowcount_is_minus_one(self):
        res = self.driver().execute("CREATE TABLE t (a INTEGER)")
        self.assertEqual(res.rowcount, -1)

    def test_commit_persists_across_connections(self):
        drv = self.driver()
        drv.execute("CREATE TABLE t (a INTEGER)")
        drv.execute("INSERT INTO t VALUES (7)")
        drv.commit()
        drv.close()
        again = self.driver()
        self.assertEqual(again.execute("SELECT a FROM t").rows, [(7,)])

    def test_capabilities(self):
        drv = self.driver()
        self.assertFalse(drv.needs_credentials)
        self.assertTrue(drv.supports_udf)
        self.assertTrue(drv.supports_load_table)
        self.assertIsInstance(drv.raw_connection, sqlite3.Connection)


class RegistryCase(unittest.TestCase):
    def test_builtin_drivers_registered(self):
        self.assertIn("sqlite", DRIVERS)
        self.assertIn("mysql", DRIVERS)

    def test_unknown_driver_lists_known_names(self):
        with self.assertRaises(ValueError) as cm:
            get_driver("nosuch")
        self.assertIn("sqlite", str(cm.exception))

    def test_new_driver_needs_only_a_subclass_and_register(self):
        class FakeDriver(NetworkDbDriver):
            def connect(self):
                self.connected_as = self.credentials.user

            def execute(self, stmt):
                return QueryResult(["x"], [(1,)], 1)

            def commit(self):
                pass

            def close(self):
                pass

        register_driver("fake", FakeDriver)
        try:
            cls = get_driver("fake")
            self.assertTrue(cls.needs_credentials)
            self.assertFalse(cls.supports_udf)
            self.assertFalse(cls.supports_load_table)
        finally:
            DRIVERS.pop("fake", None)

    def test_base_methods_are_abstract(self):
        drv = DbDriver({})
        for call in (drv.connect, lambda: drv.execute("x"), drv.commit, drv.close):
            with self.assertRaises(NotImplementedError):
                call()


class MysqlConnectErrorCase(unittest.TestCase):
    def test_access_denied_becomes_clean_error_without_password(self):
        import pymysql
        err = pymysql.err.OperationalError(1045, "Access denied for user 'per'@'h' (using password: YES)")
        drv = get_driver("mysql")({"driver": "mysql", "host": "h", "port": 3306}, Credentials("per", "s3cret"))
        with mock.patch("pymysql.connect", side_effect=err):
            with self.assertRaises(DbConnectionError) as cm:
                drv.connect()
        self.assertIn("Access denied", str(cm.exception))
        self.assertIn("per", str(cm.exception))
        self.assertNotIn("s3cret", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
