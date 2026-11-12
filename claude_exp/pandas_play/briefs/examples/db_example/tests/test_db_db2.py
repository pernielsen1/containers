"""Tests for the DB2 driver against a stand-in ibm_db_dbi module (no DB2
available here -- the real thing is verified on the machine that has one).

Run:  python3 -m pytest tests/test_db_db2.py -v   (from db_example/)
"""
import sys
import types
import unittest
from unittest import mock

from credentials import Credentials
from db_drivers import get_driver
from db_drivers.base import DbConnectionError


class FakeCursor:
    def __init__(self, description, rows, rowcount):
        self.description, self._rows, self.rowcount = description, rows, rowcount

    def execute(self, stmt):
        self.stmt = stmt

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class FakeConn:
    def __init__(self):
        self.autocommit = None
        self.committed = self.closed = False
        self.cursor_args = (None, [], -1)

    def set_autocommit(self, value):
        self.autocommit = value

    def cursor(self):
        return FakeCursor(*self.cursor_args)

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


def fake_dbi(conn=None, connect_error=None):
    mod = types.ModuleType("ibm_db_dbi")

    class Error(Exception):
        pass

    mod.Error = Error
    mod.dsns = []

    def connect(dsn):
        mod.dsns.append(dsn)
        if connect_error:
            raise Error(connect_error)
        return conn

    mod.connect = connect
    return mod


CFG = {"driver": "db2", "host": "dbhost", "port": 50001, "database": "SAMPLE"}


class Db2Case(unittest.TestCase):
    def driver(self, cfg=CFG, mod=None, password="s3cret"):
        self.mod = mod or fake_dbi(FakeConn())
        patcher = mock.patch.dict(sys.modules, {"ibm_db_dbi": self.mod})
        patcher.start()
        self.addCleanup(patcher.stop)
        return get_driver("db2")(cfg, Credentials("per", password))

    def test_registered_and_needs_credentials(self):
        cls = get_driver("db2")
        self.assertTrue(cls.needs_credentials)
        self.assertFalse(cls.supports_udf)
        self.assertFalse(cls.supports_load_table)

    def test_connection_string(self):
        drv = self.driver()
        drv.connect()
        dsn = self.mod.dsns[0]
        for part in ("DATABASE=SAMPLE", "HOSTNAME=dbhost", "PORT=50001", "PROTOCOL=TCPIP",
                     "UID=per", "PWD=s3cret"):
            self.assertIn(part, dsn)
        self.assertNotIn("SECURITY", dsn)

    def test_default_port_and_ssl_option(self):
        drv = self.driver({"driver": "db2", "host": "h", "database": "D", "security": "SSL"})
        drv.connect()
        self.assertIn("PORT=50000", self.mod.dsns[0])
        self.assertIn("SECURITY=SSL", self.mod.dsns[0])

    def test_missing_database_is_a_clear_error(self):
        drv = self.driver({"driver": "db2", "host": "h"})
        with self.assertRaises(DbConnectionError) as cm:
            drv.connect()
        self.assertIn("database", str(cm.exception))

    def test_autocommit_off(self):
        conn = FakeConn()
        drv = self.driver(mod=fake_dbi(conn))
        drv.connect()
        self.assertIs(conn.autocommit, False)

    def test_connect_error_has_no_password(self):
        mod = fake_dbi(connect_error="SQL30082N Security processing failed; UID=per;PWD=s3cret;")
        drv = self.driver(mod=mod)
        with self.assertRaises(DbConnectionError) as cm:
            drv.connect()
        self.assertIn("SQL30082N", str(cm.exception))
        self.assertIn("per", str(cm.exception))
        self.assertNotIn("s3cret", str(cm.exception))

    def test_missing_ibm_db_package_says_how_to_install(self):
        drv = get_driver("db2")(CFG, Credentials("per", "x"))
        with mock.patch.dict(sys.modules, {"ibm_db_dbi": None}):
            with self.assertRaises(DbConnectionError) as cm:
                drv.connect()
        self.assertIn("pip install ibm_db", str(cm.exception))

    def test_select_and_action_results(self):
        conn = FakeConn()
        drv = self.driver(mod=fake_dbi(conn))
        drv.connect()
        conn.cursor_args = ([("A", None), ("B", None)], [(1, "x")], -1)
        res = drv.execute("SELECT a, b FROM t")
        self.assertEqual((res.columns, res.rows), (["A", "B"], [(1, "x")]))
        conn.cursor_args = (None, [], 4)
        res = drv.execute("DELETE FROM t")
        self.assertEqual((res.columns, res.rows, res.rowcount), (None, [], 4))

    def test_commit_and_close(self):
        conn = FakeConn()
        drv = self.driver(mod=fake_dbi(conn))
        drv.connect()
        drv.commit()
        drv.close()
        self.assertTrue(conn.committed and conn.closed)


if __name__ == "__main__":
    unittest.main()
