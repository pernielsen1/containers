"""Integer columns containing NULLs must not turn into floats ('10.0').

Run:  python3 -m pytest tests/test_run_sql_int_nulls.py -v   (from db_example/)
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from run_sql import frame_from_result

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)
BIG = 18446744073709551615          # BIGINT UNSIGNED max, not exact as a float


class FrameCase(unittest.TestCase):
    def test_int_column_with_null_keeps_ints(self):
        df = frame_from_result(["k", "n"], [(0, 10), (0, None), (0, 30)])
        self.assertEqual(df.fillna("")["n"].tolist(), [10, "", 30])
        self.assertEqual(df.to_csv(index=False, sep=";", decimal=",").splitlines(), ["k;n", "0;10", "0;", "0;30"])

    def test_all_int_column_unchanged(self):
        df = frame_from_result(["n"], [(1,), (2,)])
        self.assertEqual(df["n"].tolist(), [1, 2])
        self.assertEqual(df.to_csv(index=False).splitlines(), ["n", "1", "2"])

    def test_real_column_with_null_stays_real(self):
        df = frame_from_result(["k", "x"], [(0, 1.5), (0, None), (0, 2.0)])
        self.assertEqual(df.to_csv(index=False, sep=";", decimal=",").splitlines(), ["k;x", "0;1,5", "0;", "0;2,0"])

    def test_mixed_int_and_real_stays_float(self):
        df = frame_from_result(["k", "x"], [(0, 1), (0, 2.5), (0, None)])
        self.assertEqual(df.to_csv(index=False, sep=";", decimal=",").splitlines(), ["k;x", "0;1,0", "0;2,5", "0;"])

    def test_big_unsigned_with_null_is_exact(self):
        df = frame_from_result(["n"], [(BIG,), (None,)])
        self.assertIn(str(BIG), df.to_csv(index=False))

    def test_text_and_bool_columns_untouched(self):
        df = frame_from_result(["s", "b"], [("a", True), (None, None)])
        self.assertEqual(df["s"].tolist()[0], "a")
        self.assertIs(df["b"].tolist()[0], True)

    def test_duplicate_column_names(self):
        df = frame_from_result(["a", "a"], [(1, 2), (None, 3)])
        self.assertEqual(df.to_csv(index=False, sep=";").splitlines(), ["a;a", "1;2", ";3"])

    def test_empty_result(self):
        df = frame_from_result(["a"], [])
        self.assertEqual(len(df), 0)
        self.assertEqual(list(df.columns), ["a"])


class EndToEnd(unittest.TestCase):
    def test_csv_export_and_console_have_no_dot_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cfg = tmp / "config.json"
            cfg.write_text(json.dumps({"db_storage_dir": str(tmp / "db")}))
            script = tmp / "s.sql"
            script.write_text(
                "CREATE TABLE d (n INTEGER, x REAL);\n"
                "INSERT INTO d VALUES (10, 1.5), (NULL, 2.0), (30, NULL);\n"
                f"SELECT n, x FROM d;\nPRAGMA export = '{tmp / 'o.csv'}';\n")
            r = subprocess.run([sys.executable, str(HERE / "run_sql.py"), str(script),
                                "--db", "t", "--config", str(cfg)],
                               capture_output=True, text=True, cwd=tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            csv_text = (tmp / "o.csv").read_text(encoding="utf-8-sig")
            self.assertEqual(csv_text.splitlines(), ["n;x", "10;1,5", ";2,0", "30;"])
            self.assertNotIn("10.0", r.stdout)


if __name__ == "__main__":
    unittest.main()
