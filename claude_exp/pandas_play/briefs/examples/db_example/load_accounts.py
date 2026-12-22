#!/usr/bin/env python3
"""
Build accounts_all and accounts_first_last from the versioned csv files in
accounts/. Brief: load_accounts.md

Usage: python3 load_accounts.py (--env test|prod | --config PATH) [--accounts-dir DIR]

Full rebuild: every accounts_YYYYMMDD*.csv (alphabetic order = age) is checked and loaded into a
temporary staging database, newest first. Only period and cp_id are mandatory
columns; the attributes may differ between files. Only when all files are correct are
the two tables in accounts.db replaced, in one transaction.
"""
import argparse
import csv
import datetime
import logging
import re
import sqlite3
from pathlib import Path

from config_loader import config_path_for_env, db_storage_dir
from load_table import TableLoader

HERE = Path(__file__).resolve().parent
DB_NAME = "accounts.db"
KEY_COLUMNS = ["period", "cp_id"]
FILE_NAME_RE = re.compile(r"accounts_(\d{8}).*\.csv")
PERIOD_RE = re.compile(r"\d{4}(0[1-9]|1[0-2])")
# deliberately not there: every column is loaded as TEXT, whatever
# field_definitions.csv says about fields with these names
NO_FIELD_DEFINITIONS = HERE / "load_accounts_no_field_definitions.csv"

logger = logging.getLogger(__name__)


def find_files(accounts_dir):
    """All files in accounts_dir, newest first. Any unexpected name aborts."""
    if not accounts_dir.is_dir():
        raise SystemExit(f"{accounts_dir}: directory not found")
    found = []
    for path in accounts_dir.iterdir():
        match = FILE_NAME_RE.fullmatch(path.name)
        try:
            if not match or not path.is_file():
                raise ValueError
            datetime.datetime.strptime(match.group(1), "%Y%m%d")
        except ValueError:
            raise SystemExit(f"{path.name}: not a file named accounts_YYYYMMDD*.csv")
        found.append(path)
    if not found:
        raise SystemExit(f"{accounts_dir}: no accounts files")
    # by stem, so accounts_20260101 is older than accounts_20260101-b
    return sorted(found, key=lambda p: p.stem, reverse=True)


def quoted(columns):
    return ", ".join(f'"{c}"' for c in columns)


def create_all_table(conn, attributes):
    cols = "".join(f', "{a}" TEXT' for a in attributes)
    conn.execute(
        f"CREATE TABLE accounts_all (period INTEGER NOT NULL, cp_id TEXT NOT NULL{cols},"
        " PRIMARY KEY (cp_id, period))"
    )


def check_layout(path):
    """Header and field count. Done before loading: pandas silently shifts or
    pads columns when a row has the wrong number of fields."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f, delimiter=";", strict=True)
            header = next(reader, [])
            lowered = [c.lower() for c in header]
            if not set(KEY_COLUMNS) <= set(header):
                raise SystemExit(f"{path.name}: header must contain {' and '.join(KEY_COLUMNS)}")
            if len(set(lowered)) != len(lowered) or any(not c.strip() or '"' in c for c in header):
                raise SystemExit(f"{path.name}: column names must be unique, non-empty and without quotes")
            n_rows = 0
            for row in reader:
                if not row:
                    continue
                if len(row) != len(header):
                    raise SystemExit(f"{path.name} line {reader.line_num}: {len(row)} fields, expected {len(header)}")
                n_rows += 1
    except (UnicodeDecodeError, csv.Error) as e:
        raise SystemExit(f"{path.name}: cannot read as utf-8 csv ({e})")
    if not n_rows:
        raise SystemExit(f"{path.name}: no data rows")
    return header


def check_rows(staging, path):
    """Value checks on the freshly loaded `incoming` table."""
    for period, cp_id in staging.execute("SELECT period, cp_id FROM incoming"):
        if period is None or not PERIOD_RE.fullmatch(period):
            raise SystemExit(f"{path.name}: bad period {period!r} (expected YYYYMM)")
        if cp_id is None or not cp_id.strip():
            raise SystemExit(f"{path.name}: empty cp_id in period {period}")
    duplicate = staging.execute(
        "SELECT cp_id, period FROM incoming GROUP BY cp_id, period HAVING COUNT(*) > 1"
    ).fetchone()
    if duplicate:
        raise SystemExit(f"{path.name}: cp_id {duplicate[0]} appears more than once in period {duplicate[1]}")


def stage(staging, files):
    """Check and load every file, newest first, into staging.accounts_all.
    Returns the attribute columns: all those met in any file."""
    create_all_table(staging, [])
    attributes = {}   # lowercase (as sqlite compares) -> spelling in the newest file
    loader = TableLoader(NO_FIELD_DEFINITIONS)
    for path in files:
        header = check_layout(path)
        loader.load(staging, path, "incoming")
        check_rows(staging, path)
        for name in header:
            if name not in KEY_COLUMNS and name.lower() not in attributes:
                attributes[name.lower()] = name
                staging.execute(f'ALTER TABLE accounts_all ADD COLUMN "{name}" TEXT')
        # newest first, so a key that is already there wins over this file's
        columns = quoted(header)
        added = staging.execute(
            f"INSERT OR IGNORE INTO accounts_all ({columns}) SELECT {columns} FROM incoming"
        ).rowcount
        staging.commit()
        if added:
            logger.info("%s: relevant, %d rows used", path.name, added)
        else:
            logger.info("%s: skipped, fully covered by newer files", path.name)
    return list(attributes.values())


def publish(db_path, attributes, rows):
    """Replace both tables in one transaction."""
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DROP TABLE IF EXISTS accounts_all")
        conn.execute("DROP TABLE IF EXISTS accounts_first_last")
        create_all_table(conn, attributes)
        placeholders = ", ".join("?" for _ in KEY_COLUMNS + attributes)
        conn.executemany(f"INSERT INTO accounts_all VALUES ({placeholders})", rows)
        conn.execute(
            "CREATE TABLE accounts_first_last (cp_id TEXT NOT NULL PRIMARY KEY,"
            " first_period INTEGER NOT NULL, last_period INTEGER NOT NULL)"
        )
        conn.execute(
            "INSERT INTO accounts_first_last"
            " SELECT cp_id, MIN(period), MAX(period) FROM accounts_all GROUP BY cp_id"
        )
        conn.execute("COMMIT")
    finally:
        conn.close()   # an uncommitted transaction is rolled back


def main():
    parser = argparse.ArgumentParser()
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--env", choices=["prod", "test"], help="envs/<env>/config.json")
    where.add_argument("--config", help="explicit config.json path")
    parser.add_argument("--accounts-dir", default=HERE / "accounts", type=Path, help="default: accounts/")
    args = parser.parse_args()

    files = find_files(args.accounts_dir)
    staging = sqlite3.connect("")   # private temporary database, on disk if large
    try:
        attributes = stage(staging, files)
        db_path = db_storage_dir(args.config or config_path_for_env(args.env)) / DB_NAME
        rows = staging.execute(f"SELECT {quoted(KEY_COLUMNS + attributes)} FROM accounts_all")
        publish(db_path, attributes, rows)
    finally:
        staging.close()
    logger.info("accounts_all and accounts_first_last rebuilt in %s", db_path)


if __name__ == "__main__":
    main()
