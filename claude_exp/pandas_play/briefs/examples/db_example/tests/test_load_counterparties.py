"""Tests for load_counterparties.py (brief: load_counterparties.md).

Run:  python3 -m pytest tests/test_load_counterparties.py -v   (from db_example/)

counterparties, validations and instruments follow the same rules, so the
rule tests run once per dataset. instruments has instrument_id in its key: App.file
adds that column (value I1) to any file whose header does not already have it.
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


DATASETS = ["counterparties", "validations", "instruments"]


class App:
    """A data directory with one folder per dataset. file / all / first_last /
    query work on `dataset`."""

    def __init__(self, root, dataset):
        self.dataset = dataset
        self.data = root / "data"
        for name in DATASETS:
            (self.data / name).mkdir(parents=True)
        self.folder = self.data / dataset
        self.db = root / "db" / "counterparties.db"
        self.config = root / "config.json"
        self.config.write_text(json.dumps({"db_storage_dir": str(root / "db")}))

    def file(self, stamp, *rows, header=HEADER, name=None, dataset=None):
        dataset = dataset or self.dataset
        path = self.data / dataset / (name or f"{dataset}_{stamp}.csv")
        if dataset == "instruments" and "cp_id" in header and "instrument_id" not in header:
            header = header.rstrip("\n") + ";instrument_id\n"
            rows = [f"{r};I1" for r in rows]
        path.write_text(header + "".join(f"{r}\n" for r in rows), encoding="utf-8-sig")
        return path

    def fill_others(self):
        """One good file in every folder but the one under test."""
        for name in DATASETS:
            if name != self.dataset:
                self.file(OLD, "202601;CP1;a;b", dataset=name)

    def run(self, data_dir=None):
        return subprocess.run(
            [sys.executable, str(HERE / "load_counterparties.py"), "--config", str(self.config),
             "--data-dir", str(data_dir or self.data)],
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

    def all(self, dataset=None):
        return self.query(f"SELECT period, cp_id, value1, value2 FROM {dataset or self.dataset}_all"
                          " ORDER BY period, cp_id")

    def first_last(self, dataset=None):
        return self.query(f"SELECT cp_id, first_period, last_period FROM {dataset or self.dataset}_first_last"
                          " ORDER BY cp_id")


@pytest.fixture(params=DATASETS)
def app(request, tmp_path):
    app = App(tmp_path, request.param)
    app.fill_others()
    return app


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
    assert len(skipped) == 1 and f"{app.dataset}_{OLD}.csv" in skipped[0]


def test_rerun_rebuilds_from_the_folder(app):
    app.file(OLD, "202601;CP1;a;b")
    newer = app.file(NEW, "202602;CP2;a;b")
    app.ok()
    newer.unlink()
    app.ok()
    assert app.all() == [(202601, "CP1", "a", "b")]
    assert app.first_last() == [("CP1", 202601, 202601)]


def test_names_need_only_a_date_and_sort_alphabetically(app):
    for name, value in [("_20260101_v2.csv", "3"), ("_20260101.csv", "1"),
                        ("_20260101-b.csv", "2")]:
        app.file(None, f"202601;CP1;{value};x", name=app.dataset + name)
    app.ok()
    assert app.all() == [(202601, "CP1", "3", "x")]


def test_attributes_may_change_between_files(app):
    app.file(OLD, "202601;CP1;a;b", "202601;CP2;c;d")
    app.file(NEW, "new;CP1;202601", "n3;CP3;202601", header="value3;cp_id;period\n")
    app.ok()
    assert app.query(f"SELECT period, cp_id, value3, value1, value2 FROM {app.dataset}_all ORDER BY cp_id") == [
        # period, cp_id, then attributes as met from the newest file on
        (202601, "CP1", "new", None, None),   # the newest row replaces the whole older row
        (202601, "CP2", None, "c", "d"),
        (202601, "CP3", "n3", None, None),
    ]
    assert [r[1] for r in app.query(f"PRAGMA table_info({app.dataset}_all)") if r[1] != "instrument_id"] == [
        "period", "cp_id", "value3", "value1", "value2"]


def test_key_columns_only(app):
    app.file(OLD, "202601;CP1", header="period;cp_id\n")
    app.ok()
    assert app.query(f"SELECT period, cp_id FROM {app.dataset}_all") == [(202601, "CP1")]


def test_attribute_names_ignore_case_and_may_hold_spaces(app):
    app.file(OLD, "202601;CP1;a", header="period;cp_id;Risk class\n")
    app.file(NEW, "202602;CP1;b", header="period;cp_id;RISK CLASS\n")
    app.ok()
    assert app.query(f'SELECT "risk class" FROM {app.dataset}_all ORDER BY period') == [("a",), ("b",)]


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
    assert f"{app.dataset}_{MID}.csv" in result.stderr
    assert "Traceback" not in result.stderr
    assert app.all() == [(202601, "CP1", "a", "b")]
    assert app.first_last() == [("CP1", 202601, 202601)]


def test_bad_file_aborts_even_if_fully_covered(app):
    app.file(OLD, "202601;CP1;a;b", "202601;CP1;c;d")
    app.file(NEW, "202601;CP1;e;f")
    assert app.run().returncode != 0


def test_not_utf8_aborts(app):
    (app.folder / f"{app.dataset}_{OLD}.csv").write_bytes((HEADER + "202601;Æ;a;b\n").encode("latin-1"))
    result = app.run()
    assert result.returncode != 0
    assert OLD in result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize("name", [
    "{}_202601.csv", "{}_20261301.csv", "{}_20260101.txt", "x{}_20260101.csv", "accounts_20260101.csv", "notes.txt",
])
def test_unexpected_name_aborts(app, name):
    name = name.format(app.dataset)
    app.file(OLD, "202601;CP1;a;b")
    app.file(None, "202601;CP1;a;b", name=name)
    result = app.run()
    assert result.returncode != 0
    assert name in result.stderr
    assert not app.db.exists()


def test_empty_folder_aborts(app):
    result = app.run()
    assert result.returncode != 0
    assert app.dataset in result.stderr


def test_missing_folder_aborts(app):
    app.folder.rmdir()
    result = app.run()
    assert result.returncode != 0
    assert app.dataset in result.stderr and not app.db.exists()


def test_missing_data_dir_aborts(app):
    result = app.run(app.data / "nope")
    assert result.returncode != 0
    assert "nope" in result.stderr


def test_datasets_are_independent(tmp_path):
    app = App(tmp_path, "counterparties")
    app.file("20260101", "202601;CP1;name", header="period;cp_id;name\n")
    app.file("20260101", "202602;CP2;ok", header="period;cp_id;status\n", dataset="validations")
    app.file("20260101", "202603;CP3;bond;5", header="period;cp_id;type;amount\n", dataset="instruments")
    app.ok()
    assert app.query("SELECT * FROM counterparties_all") == [(202601, "CP1", "name")]
    assert app.query("SELECT * FROM validations_all") == [(202602, "CP2", "ok")]
    assert app.query("SELECT period, cp_id, type, amount FROM instruments_all") == [(202603, "CP3", "bond", "5")]
    for dataset, cp_id, period in [("counterparties", "CP1", 202601), ("validations", "CP2", 202602),
                                   ("instruments", "CP3", 202603)]:
        assert app.first_last(dataset) == [(cp_id, period, period)]


def test_bad_file_in_one_dataset_leaves_all_of_them_untouched(app):
    app.file(OLD, "202601;CP1;a;b")
    app.ok()
    for name in DATASETS:
        if name != app.dataset:
            app.file(NEW, "202602;CP2;a;b", dataset=name)
    app.file(NEW, "202613;CP1;a;b")
    assert app.run().returncode != 0
    for name in DATASETS:
        assert app.all(name) == [(202601, "CP1", "a", "b")]


def test_first_last_is_a_view_and_replaces_an_old_table(app):
    view = f"{app.dataset}_first_last"
    app.db.parent.mkdir()
    conn = sqlite3.connect(app.db)
    conn.execute(f"CREATE TABLE {view} (cp_id TEXT)")   # as built by earlier versions
    conn.close()
    app.file(OLD, "202601;CP1;a;b")
    app.ok()
    app.ok()   # and a view from the previous run is replaced too
    assert app.query(f"SELECT type FROM sqlite_master WHERE name = '{view}'") == [("view",)]
    assert app.first_last() == [("CP1", 202601, 202601)]


INSTRUMENT_HEADER = "period;cp_id;instrument_id;amount\n"


@pytest.fixture
def instruments(tmp_path):
    app = App(tmp_path, "instruments")
    app.fill_others()
    return app


def test_instruments_are_keyed_by_instrument_id(instruments):
    app = instruments
    app.file(OLD, "202601;CP1;A;1", "202601;CP1;B;2", header=INSTRUMENT_HEADER)
    app.file(NEW, "202601;CP1;A;9", "202602;CP1;B;3", header=INSTRUMENT_HEADER)
    app.ok()
    assert app.query("SELECT * FROM instruments_all ORDER BY period, instrument_id") == [
        (202601, "CP1", "A", "9"), (202601, "CP1", "B", "2"), (202602, "CP1", "B", "3")]
    assert app.query("SELECT * FROM instruments_first_last ORDER BY instrument_id") == [
        ("CP1", "A", 202601, 202601), ("CP1", "B", 202601, 202602)]


@pytest.mark.parametrize("header,rows", [
    ("period;cp_id;amount;x\n", ["202601;CP1;1;x"]),                      # no instrument_id column
    (INSTRUMENT_HEADER, ["202601;CP1;;1"]),                                # empty instrument_id
    (INSTRUMENT_HEADER, ["202601;CP1;A;1", "202601;CP1;A;2"]),             # duplicate key
])
def test_bad_instrument_file_aborts(instruments, header, rows):
    path = instruments.folder / f"instruments_{OLD}.csv"
    path.write_text(header + "".join(f"{r}\n" for r in rows), encoding="utf-8")   # no auto column
    result = instruments.run()
    assert result.returncode != 0
    assert path.name in result.stderr and "Traceback" not in result.stderr
