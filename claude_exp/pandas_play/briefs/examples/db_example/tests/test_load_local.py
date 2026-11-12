"""PRAGMA load_local: the latest result set (from any connection) becomes a
table in a local sqlite database -- replaced each time, columns TEXT unless
field_definitions.csv says otherwise, NULLs kept, all-or-nothing.

Run:  python3 -m pytest tests/test_load_local.py -v   (from db_example/)
"""
import datetime
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from load_table import TableLoader

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)


class LoaderCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.addCleanup(self.tmp.cleanup)

    def loader(self, defs=None):
        path = self.dir / "field_definitions.csv"
        path.write_text("table;field;type;sql_column_name\n" + (defs or ""), encoding="utf-8")
        return TableLoader(field_definitions_path=path)

    def types(self, table, col):
        return self.conn.execute(f'SELECT typeof("{col}") FROM "{table}"').fetchone()[0]

    def rows(self, table):
        return self.conn.execute(f'SELECT * FROM "{table}"').fetchall()


class TestTyping(LoaderCase):
    def test_unlisted_columns_are_text_and_values_keep_their_text_form(self):
        rows = [(10, Decimal("99.50"), datetime.datetime(2026, 11, 12, 14, 3, 0), 1.5, None)]
        n = self.loader().load_result(self.conn, ["i", "d", "ts", "f", "n"], rows, "t")
        self.assertEqual(n, 1)
        self.assertEqual(self.rows("t"), [("10", "99.50", "2026-11-12 14:03:00", "1.5", None)])
        for col in ("i", "d", "ts", "f", "n"):
            self.assertIn(self.types("t", col), ("text", "null"))

    def test_null_stays_null_not_the_text_none(self):
        self.loader().load_result(self.conn, ["a"], [(None,), ("x",)], "t")
        self.assertEqual(self.rows("t"), [(None,), ("x",)])

    def test_bytes_are_stored_as_hex_text(self):
        self.loader().load_result(self.conn, ["b"], [(b"\x00\xff",)], "t")
        self.assertEqual(self.rows("t"), [("00ff",)])

    def test_listed_types_are_applied(self):
        defs = "t;i;int;\nt;d;float;\nt;dt;date;\nt;ts;datetime;\nt;s;str;\n"
        rows = [(Decimal("7"), Decimal("1.25"), datetime.date(2026, 1, 2),
                 datetime.datetime(2026, 1, 2, 3, 4, 5, 999), 5)]
        self.loader(defs).load_result(self.conn, ["i", "d", "dt", "ts", "s"], rows, "t")
        self.assertEqual(self.rows("t"), [(7, 1.25, "2026-01-02", "2026-01-02 03:04:05", "5")])
        self.assertEqual([self.types("t", c) for c in ("i", "d", "dt", "ts", "s")],
                         ["integer", "real", "text", "text", "text"])

    def test_listed_int_accepts_text_ints_and_rejects_fractions(self):
        loader = self.loader("t;i;int;\n")
        loader.load_result(self.conn, ["i"], [("10",), (3.0,), (None,)], "t")
        self.assertEqual(self.rows("t"), [(10,), (3,), (None,)])
        with self.assertRaises(SystemExit) as cm:
            loader.load_result(self.conn, ["i"], [(10.5,)], "t")
        self.assertIn("'i'", str(cm.exception))

    def test_blank_text_in_a_typed_numeric_column_becomes_null(self):
        self.loader("t;i;int;\nt;f;float;\n").load_result(self.conn, ["i", "f"], [("", " "), ("4", "2.5")], "t")
        self.assertEqual(self.rows("t"), [(None, None), (4, 2.5)])

    def test_far_future_sentinel_dates_survive(self):
        defs = "t;d;date;\nt;ts;datetime;\n"
        rows = [(datetime.date(9999, 12, 31), datetime.datetime(9999, 12, 31, 23, 59, 59)),
                ("2026-02-03", "2026-02-03 04:05:06")]
        self.loader(defs).load_result(self.conn, ["d", "ts"], rows, "t")
        self.assertEqual(self.rows("t"), [("9999-12-31", "9999-12-31 23:59:59"),
                                          ("2026-02-03", "2026-02-03 04:05:06")])

    def test_unparseable_date_is_an_error_naming_the_column(self):
        with self.assertRaises(SystemExit) as cm:
            self.loader("t;d;date;\n").load_result(self.conn, ["d"], [("not a date",)], "t")
        self.assertIn("'d'", str(cm.exception))

    def test_sql_column_name_renames(self):
        self.loader("t;num_value;int;amount\n").load_result(self.conn, ["num_value", "x"], [(5, "a")], "t")
        cols = [r[1] for r in self.conn.execute('PRAGMA table_info("t")')]
        self.assertEqual(cols, ["amount", "x"])

    def test_default_row_with_blank_table_applies(self):
        self.loader(";my_key;int;\n").load_result(self.conn, ["my_key", "o"], [("7", "x")], "anything")
        self.assertEqual(self.types("anything", "my_key"), "integer")

    def test_table_row_naming_a_missing_column_is_an_error(self):
        with self.assertRaises(SystemExit) as cm:
            self.loader("t;nope;int;\n").load_result(self.conn, ["a"], [(1,)], "t")
        self.assertIn("nope", str(cm.exception))

    def test_default_row_for_a_missing_column_is_ignored(self):
        self.loader(";my_key;int;\n").load_result(self.conn, ["a"], [(1,)], "t")
        self.assertEqual(self.rows("t"), [("1",)])


class TestReplaceAndSafety(LoaderCase):
    def test_reload_replaces_table_and_columns(self):
        loader = self.loader()
        loader.load_result(self.conn, ["a", "b"], [(1, 2)], "t")
        loader.load_result(self.conn, ["c"], [("x",), ("y",)], "t")
        self.assertEqual(self.rows("t"), [("x",), ("y",)])
        self.assertEqual([r[1] for r in self.conn.execute('PRAGMA table_info("t")')], ["c"])

    def test_empty_result_creates_empty_table(self):
        n = self.loader().load_result(self.conn, ["a", "b"], [], "t")
        self.assertEqual(n, 0)
        self.assertEqual(self.rows("t"), [])
        self.assertEqual(len(list(self.conn.execute('PRAGMA table_info("t")'))), 2)

    def test_failed_load_leaves_the_old_table_untouched(self):
        loader = self.loader("t;i;int;\n")
        loader.load_result(self.conn, ["i"], [(1,), (2,)], "t")
        with self.assertRaises(SystemExit):
            loader.load_result(self.conn, ["i"], [(5,), ("not a number",), (6,)], "t")
        self.assertEqual(self.rows("t"), [(1,), (2,)])
        self.assertFalse(self.conn.in_transaction)

    def test_duplicate_column_names_are_refused_case_insensitively(self):
        for cols in (["a", "a"], ["a", "A"]):
            with self.subTest(cols=cols):
                with self.assertRaises(SystemExit) as cm:
                    self.loader().load_result(self.conn, cols, [(1, 2)], "t")
                self.assertIn("duplicate", str(cm.exception))

    def test_rename_collision_is_refused(self):
        with self.assertRaises(SystemExit) as cm:
            self.loader("t;a;int;b\n").load_result(self.conn, ["a", "b"], [(1, 2)], "t")
        self.assertIn("duplicate", str(cm.exception))

    def test_bad_table_names_are_refused(self):
        for name in ('x"; DROP TABLE y; --', "a b", "", "1abc", "a-b"):
            with self.subTest(name=name):
                with self.assertRaises(SystemExit):
                    self.loader().load_result(self.conn, ["a"], [(1,)], name)

    def test_odd_source_column_names_are_quoted(self):
        self.loader().load_result(self.conn, ['COUNT(*)', 'say "hi"', "with space"], [(1, 2, 3)], "t")
        self.assertEqual(self.rows("t"), [("1", "2", "3")])


class RunSqlCase(unittest.TestCase):
    """run_sql.py end to end, sqlite -> sqlite (no server needed)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        cfg = self.dir / "config.json"
        cfg.write_text(json.dumps({"db_storage_dir": str(self.dir / "db")}))
        self.cfg = cfg
        self.conns = self.dir / "connections.json"
        self.write_conns({})

    def write_conns(self, extra):
        base = {name: {"driver": "sqlite", "config": str(self.cfg), "db": db}
                for name, db in (("src", "src"), ("sqlite_prod", "prod"), ("dst", "dst"))}
        base.update(extra)
        self.conns.write_text(json.dumps(base))

    def run_sql(self, text, conn="src", expect_ok=True):
        script = self.dir / "s.sql"
        script.write_text(text, encoding="utf-8")
        r = subprocess.run([sys.executable, str(HERE / "run_sql.py"), str(script),
                            "--conn", conn, "--connections", str(self.conns)],
                           capture_output=True, text=True, cwd=self.dir)
        if expect_ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def query(self, db, sql):
        con = sqlite3.connect(self.dir / "db" / f"{db}.db")
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    SRC = ("CREATE TABLE s (a INTEGER, b TEXT);\n"
           "INSERT INTO s VALUES (1, 'x'), (NULL, 'y');\n")


class TestPragmaLoadLocal(RunSqlCase):
    def test_default_target_is_sqlite_prod(self):
        r = self.run_sql(self.SRC + "SELECT a, b FROM s;\nPRAGMA load_local = 'copy';\n")
        self.assertEqual(self.query("prod", "SELECT a, b FROM copy ORDER BY b"), [("1", "x"), (None, "y")])
        self.assertIn("loaded 2 rows -> sqlite_prod:copy", r.stdout)

    def test_conn_option_picks_another_target(self):
        self.run_sql(self.SRC + "SELECT * FROM s;\nPRAGMA load_local = 'copy --conn dst';\n")
        self.assertEqual(len(self.query("dst", "SELECT * FROM copy")), 2)
        self.assertFalse((self.dir / "db" / "prod.db").exists())

    def test_columns_are_text_unless_field_definitions_say_otherwise(self):
        # field_definitions.csv has: a_cust;c_key;int
        self.run_sql("CREATE TABLE e (c_key INTEGER, other INTEGER);\nINSERT INTO e VALUES (5, 6);\n"
                     "SELECT * FROM e;\nPRAGMA load_local = 'a_cust --conn dst';\n")
        self.assertEqual(self.query("dst", "SELECT typeof(c_key), typeof(other) FROM a_cust"),
                         [("integer", "text")])

    def test_uses_the_latest_result_set_and_several_loads_per_script(self):
        self.run_sql(self.SRC + "SELECT a FROM s;\nPRAGMA load_local = 't1 --conn dst';\n"
                     "SELECT b FROM s;\nPRAGMA load_local = 't2 --conn dst';\n")
        self.assertEqual(self.query("dst", "SELECT COUNT(*) FROM t1"), [(2,)])
        self.assertEqual([r[1] for r in self.query("dst", "PRAGMA table_info(t2)")], ["b"])

    def test_script_vars_expand_in_the_directive(self):
        self.run_sql(self.SRC + "SELECT * FROM s;\nPRAGMA script_var = 'tn=viavar';\n"
                     "PRAGMA load_local = '${tn} --conn dst';\n")
        self.assertEqual(len(self.query("dst", "SELECT * FROM viavar")), 2)

    def test_reload_replaces(self):
        self.run_sql(self.SRC + "SELECT * FROM s;\nPRAGMA load_local = 't --conn dst';\n"
                     "SELECT 'only' AS c;\nPRAGMA load_local = 't --conn dst';\n")
        self.assertEqual(self.query("dst", "SELECT * FROM t"), [("only",)])

    def test_no_result_set_is_an_error(self):
        r = self.run_sql("CREATE TABLE s (a);\nPRAGMA load_local = 'copy --conn dst';\n", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no result set", r.stderr)

    def test_action_query_after_the_select_is_not_a_result_set(self):
        r = self.run_sql(self.SRC + "SELECT * FROM s;\nINSERT INTO s VALUES (3, 'z');\n"
                         "PRAGMA load_local = 'copy --conn dst';\n", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)

    def test_unknown_target_connection_lists_the_known_ones(self):
        r = self.run_sql(self.SRC + "SELECT * FROM s;\nPRAGMA load_local = 'copy --conn nope';\n", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("dst", r.stderr)

    def test_target_must_be_sqlite(self):
        self.write_conns({"remote": {"driver": "mysql", "host": "127.0.0.1", "port": 1}})
        r = self.run_sql(self.SRC + "SELECT * FROM s;\nPRAGMA load_local = 'copy --conn remote';\n", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sqlite", r.stderr)

    def test_target_may_not_be_the_source_database(self):
        r = self.run_sql(self.SRC + "SELECT * FROM s;\nPRAGMA load_local = 'copy --conn src';\n", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("same database", r.stderr)

    def test_duplicate_result_columns_error_and_leave_target_alone(self):
        r = self.run_sql(self.SRC + "SELECT a, a FROM s;\nPRAGMA load_local = 'copy --conn dst';\n", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("duplicate", r.stderr)

    def test_bad_table_name_is_refused(self):
        r = self.run_sql(self.SRC + "SELECT * FROM s;\nPRAGMA load_local = 'a-b --conn dst';\n", expect_ok=False)
        self.assertNotEqual(r.returncode, 0)

    def test_source_other_pragmas_still_work_next_to_it(self):
        out = self.dir / "o.csv"
        r = self.run_sql(self.SRC + f"SELECT * FROM s;\nPRAGMA load_local = 'copy --conn dst';\n"
                         f"PRAGMA export = '{out}';\n")
        self.assertTrue(out.exists())
        self.assertIn("loaded 2 rows", r.stdout)


if __name__ == "__main__":
    unittest.main()
