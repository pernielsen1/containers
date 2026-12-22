"""Tests for load_accounts.py (brief: load_accounts.md).

Run:  python3 -m pytest tests/test_load_accounts.py -v   (from db_example/)
"""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)
HEADER = "period;cp_id;value1;value2\n"
OLD, MID, NEW = "20260101000000", "20260201000000", "20260301000000"


class App:
    def __init__(self, root):
        self.accounts = root / "accounts"
        self.accounts.mkdir()
        self.db = root / "db" / "accounts.db"
        self.config = root / "config.json"
        self.config.write_text(json.dumps({"db_storage_dir": str(root / "db")}))

    def file(self, stamp, *rows, header=HEADER, name=None):
        path = self.accounts / (name or f"accounts_{stamp}.csv")
        path.write_text(header + "".join(f"{r}\n" for r in rows), encoding="utf-8-sig")
        return path

    def run(self, accounts_dir=None):
        return subprocess.run(
            [sys.executable, str(HERE / "load_accounts.py"), "--config", str(self.config),
             "--accounts-dir", str(accounts_dir or self.accounts)],
            capture_output=True, text=True,
        )

    def ok(self):
        result = self.run()
        assert result.returncode == 0, result.stderr
        return result

    def query(self, sql):
        conn = sqlite3.connect(self.db)
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def all(self):
        return self.query("SELECT period, cp_id, value1, value2 FROM accounts_all ORDER BY period, cp_id")

    def first_last(self):
        return self.query("SELECT cp_id, first_period, last_period FROM accounts_first_last ORDER BY cp_id")


@pytest.fixture
def app(tmp_path):
    return App(tmp_path)


def test_newest_file_wins_and_older_only_rows_are_kept(app):
    app.file(OLD, "202601;CP1;old;a", "202601;CP2;kept;b")
    app.file(NEW, "202601;CP1;new;c")
    app.ok()
    assert app.all() == [(202601, "CP1", "new", "c"), (202601, "CP2", "kept", "b")]


def test_newest_is_by_timestamp_not_by_write_order(app):
    app.file(NEW, "202601;CP1;new;x")
    app.file(OLD, "202601;CP1;old;x")
    app.ok()
    assert app.all() == [(202601, "CP1", "new", "x")]


def test_first_and_last_period_across_files_with_gaps(app):
    app.file(OLD, "202511;CP1;a;b", "202512;CP2;a;b")
    app.file(NEW, "202603;CP1;a;b")
    app.file(MID, "202601;CP2;a;b")
    app.ok()
    assert app.first_last() == [("CP1", 202511, 202603), ("CP2", 202512, 202601)]


def test_text_values_and_empty_values(app):
    app.file(OLD, "202601;007;0010;")
    app.ok()
    assert app.all() == [(202601, "007", "0010", None)]


def test_fully_covered_file_is_logged_as_skipped(app):
    app.file(OLD, "202601;CP1;a;b")
    app.file(MID, "202601;CP1;a;b", "202601;CP2;a;b")
    app.file(NEW, "202601;CP1;c;d")
    log = app.ok().stderr
    skipped = [line for line in log.splitlines() if "skipped" in line]
    assert len(skipped) == 1 and f"accounts_{OLD}.csv" in skipped[0]


def test_rerun_rebuilds_from_the_folder(app):
    app.file(OLD, "202601;CP1;a;b")
    newer = app.file(NEW, "202602;CP2;a;b")
    app.ok()
    newer.unlink()
    app.ok()
    assert app.all() == [(202601, "CP1", "a", "b")]
    assert app.first_last() == [("CP1", 202601, 202601)]


def test_names_need_only_a_date_and_sort_alphabetically(app):
    for name, value in [("accounts_20260101_v2.csv", "3"), ("accounts_20260101.csv", "1"),
                        ("accounts_20260101-b.csv", "2")]:
        app.file(None, f"202601;CP1;{value};x", name=name)
    app.ok()
    assert app.all() == [(202601, "CP1", "3", "x")]


def test_attributes_may_change_between_files(app):
    app.file(OLD, "202601;CP1;a;b", "202601;CP2;c;d")
    app.file(NEW, "new;CP1;202601", "n3;CP3;202601", header="value3;cp_id;period\n")
    app.ok()
    assert app.query("SELECT * FROM accounts_all ORDER BY cp_id") == [
        # period, cp_id, then attributes as met from the newest file on
        (202601, "CP1", "new", None, None),   # the newest row replaces the whole older row
        (202601, "CP2", None, "c", "d"),
        (202601, "CP3", "n3", None, None),
    ]
    assert [r[1] for r in app.query("PRAGMA table_info(accounts_all)")] == [
        "period", "cp_id", "value3", "value1", "value2"]


def test_key_columns_only(app):
    app.file(OLD, "202601;CP1", header="period;cp_id\n")
    app.ok()
    assert app.query("SELECT * FROM accounts_all") == [(202601, "CP1")]


def test_attribute_names_ignore_case_and_may_hold_spaces(app):
    app.file(OLD, "202601;CP1;a", header="period;cp_id;Risk class\n")
    app.file(NEW, "202602;CP1;b", header="period;cp_id;RISK CLASS\n")
    app.ok()
    assert app.query('SELECT "risk class" FROM accounts_all ORDER BY period') == [("a",), ("b",)]


BAD_FILES = {
    "no cp_id column": dict(rows=["202601;CP1;a;b"], header="period;cp;value1;value2\n"),
    "no period column": dict(rows=["CP1;a"], header="cp_id;value1\n"),
    "duplicate column": dict(rows=["202601;CP1;a;b"], header="period;cp_id;value1;VALUE1\n"),
    "unnamed column": dict(rows=["202601;CP1;a;"], header="period;cp_id;value1;\n"),
    "quote in column name": dict(rows=["202601;CP1;a"], header='period;cp_id;va""l\n'),
    "row too long": dict(rows=["202601;CP1;a;b;c"]),
    "row too short": dict(rows=["202601;CP1;a"]),
    "month 13": dict(rows=["202613;CP1;a;b"]),
    "month 00": dict(rows=["202600;CP1;a;b"]),
    "period text": dict(rows=["2026-1;CP1;a;b"]),
    "period empty": dict(rows=[";CP1;a;b"]),
    "cp_id empty": dict(rows=["202601;;a;b"]),
    "cp_id blank": dict(rows=["202601;   ;a;b"]),
    "duplicate key": dict(rows=["202601;CP1;a;b", "202601;CP1;c;d"]),
    "no data rows": dict(rows=[]),
    "empty file": dict(rows=[], header=""),
}


@pytest.mark.parametrize("case", BAD_FILES)
def test_bad_file_aborts_and_leaves_tables_untouched(app, case):
    app.file(OLD, "202601;CP1;a;b")
    app.ok()
    bad = BAD_FILES[case]
    app.file(MID, *bad["rows"], header=bad.get("header", HEADER))
    app.file(NEW, "202602;CP9;a;b")
    result = app.run()
    assert result.returncode != 0
    assert f"accounts_{MID}.csv" in result.stderr
    assert "Traceback" not in result.stderr
    assert app.all() == [(202601, "CP1", "a", "b")]
    assert app.first_last() == [("CP1", 202601, 202601)]


def test_bad_file_aborts_even_if_fully_covered(app):
    app.file(OLD, "202601;CP1;a;b", "202601;CP1;c;d")
    app.file(NEW, "202601;CP1;e;f")
    assert app.run().returncode != 0


def test_not_utf8_aborts(app):
    (app.accounts / f"accounts_{OLD}.csv").write_bytes((HEADER + "202601;Æ;a;b\n").encode("latin-1"))
    result = app.run()
    assert result.returncode != 0
    assert OLD in result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize("name", [
    "accounts_202601.csv", "accounts_20261301.csv", "accounts_20260101.txt",
    "account_20260101.csv", "notes.txt",
])
def test_unexpected_name_aborts(app, name):
    app.file(OLD, "202601;CP1;a;b")
    app.file(None, "202601;CP1;a;b", name=name)
    result = app.run()
    assert result.returncode != 0
    assert name in result.stderr
    assert not app.db.exists()


def test_empty_folder_aborts(app):
    assert app.run().returncode != 0


def test_missing_folder_aborts(app):
    result = app.run(app.accounts / "nope")
    assert result.returncode != 0
    assert "nope" in result.stderr
