"""Tests for sql_ui.py connections: the connection list, running through a
named connection, and the once-per-session credentials flow (held in
server memory only, handed to run_sql.py through env vars).

Run:  python3 -m pytest tests/test_sql_ui_conn.py -v   (from db_example/)
"""
import json
import unittest
from pathlib import Path

import sql_ui
from test_sql_ui import UiCase

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)


class ConnCase(UiCase):
    def setUp(self):
        super().setUp()
        # connections.json is re-read per request, so just add the dead server
        self.conns.write_text(json.dumps({
            "sqlite_tmp": {"driver": "sqlite", "config": str(self.cfg), "db": "t"},
            "dead_mysql": {"driver": "mysql", "host": "127.0.0.1", "port": 1},
        }))

    def conn_body(self, conn, **kw):
        body = {"name": "s.sql", "text": "PRAGMA print = 'hello';", "conn": conn}
        body.update(kw)
        return body


class TestConnectionList(ConnCase):
    def test_scripts_lists_connections_with_credentials_flag(self):
        _, data = self.call("GET", "/api/scripts")
        by_name = {c["name"]: c for c in data["connections"]}
        self.assertEqual(by_name["sqlite_tmp"], {"name": "sqlite_tmp", "driver": "sqlite", "needs_credentials": False})
        self.assertTrue(by_name["dead_mysql"]["needs_credentials"])


class TestRunViaConn(ConnCase):
    def test_run_sqlite_conn(self):
        status, data = self.call("POST", "/api/run", self.conn_body("sqlite_tmp"))
        self.assertEqual(status, 200)
        self.assertEqual(data["exit"], 0, data["output"])
        self.assertIn("hello", data["output"])

    def test_run_table_via_conn(self):
        text = "CREATE TABLE t (a INTEGER);\nINSERT INTO t VALUES (1),(2);\nSELECT a FROM t;"
        status, data = self.call("POST", "/api/run_table", self.conn_body("sqlite_tmp", text=text))
        self.assertEqual(status, 200)
        self.assertEqual(data["table"]["rows"], [["1"], ["2"]])

    def test_unknown_conn_is_400(self):
        self.assertEqual(self.call("POST", "/api/run", self.conn_body("nope"))[0], 400)

    def test_no_conn_is_400(self):
        body = {"name": "s.sql", "text": "x"}
        self.assertEqual(self.call("POST", "/api/run", body)[0], 400)


class TestCredentials(ConnCase):
    def test_run_without_credentials_asks_for_them(self):
        status, data = self.call("POST", "/api/run", self.conn_body("dead_mysql"))
        self.assertEqual(status, 401)
        self.assertTrue(data["needs_credentials"])
        self.assertEqual(data["conn"], "dead_mysql")

    def test_store_credentials_never_returns_password(self):
        status, _ = self.call("POST", "/api/credentials",
                              {"conn": "dead_mysql", "user": "per", "password": "s3cret"})
        self.assertEqual(status, 200)
        _, data = self.call("GET", "/api/credentials")
        self.assertEqual(data, {"connections": {"dead_mysql": "per"}})
        self.assertNotIn("s3cret", json.dumps(data))

    def test_stored_credentials_reach_run_sql_but_password_never_comes_back(self):
        self.call("POST", "/api/credentials", {"conn": "dead_mysql", "user": "per", "password": "s3cret"})
        status, data = self.call("POST", "/api/run", self.conn_body("dead_mysql"))
        self.assertEqual(status, 200)
        self.assertNotEqual(data["exit"], 0)
        self.assertIn("as 'per'", data["output"])     # user arrived via env var
        self.assertNotIn("s3cret", data["output"])
        self.assertNotIn("Traceback", data["output"])

    def test_failed_connect_forgets_credentials_and_asks_again(self):
        self.call("POST", "/api/credentials", {"conn": "dead_mysql", "user": "per", "password": "x"})
        _, data = self.call("POST", "/api/run", self.conn_body("dead_mysql"))
        self.assertTrue(data["needs_credentials"])
        _, creds = self.call("GET", "/api/credentials")
        self.assertEqual(creds, {"connections": {}})
        self.assertEqual(self.call("POST", "/api/run", self.conn_body("dead_mysql"))[0], 401)

    def test_credentials_validation(self):
        bad = [{"conn": "nope", "user": "u", "password": "p"},
               {"conn": "sqlite_tmp", "user": "u", "password": "p"},   # driver needs none
               {"conn": "dead_mysql", "user": "", "password": "p"},
               {"conn": "dead_mysql", "user": "u"},
               {"conn": "dead_mysql", "user": 1, "password": "p"}]
        for body in bad:
            with self.subTest(body=body):
                self.assertEqual(self.call("POST", "/api/credentials", body)[0], 400)


class TestSampleFolders(unittest.TestCase):
    def test_sample_folders_exist(self):
        files, dirs = sql_ui.list_scripts(HERE / "sql")
        for d in ("sqlite_test", "mysql_test", "db2_test"):
            self.assertIn(d, dirs)
            self.assertTrue([f for f in files if f.startswith(d + "/")], d)
        for f in ("mysql_test/04_load_local.sql", "mysql_test/05_load_local_default_prod.sql",
                  "sqlite_test/04_query_downloaded_copy.sql", "db2_test/02_load_local.sql",
                  "mysql_test/06_one_record_to_prod.sql", "sqlite_test/05_query_one_record_from_prod.sql"):
            self.assertIn(f, files)


if __name__ == "__main__":
    unittest.main()
