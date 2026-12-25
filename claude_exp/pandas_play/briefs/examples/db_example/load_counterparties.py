#!/usr/bin/env python3
"""
Build the table <dataset>_all and the view <dataset>_first_last for counterparties, validations and
instruments from the versioned csv files in the folder of the same name.
Brief: load_counterparties.md

Usage: python3 load_counterparties.py (--env test|prod | --config PATH) [--data-dir DIR]

Full rebuild: every <dataset>/<dataset>_YYYYMMDD*.csv (alphabetic order = age)
is checked and loaded into a temporary staging database, newest first. Only the
key columns (KEYS) are mandatory; the attributes may differ between files.
Only when all files of all datasets are correct are the tables and views in
counterparties.db replaced, in one transaction.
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
DB_NAME = "counterparties.db"
# dataset -> key columns; "period" first, the rest identify what first/last is about
KEYS = {
    "counterparties": ["period", "cp_id"],
    "validations": ["period", "cp_id"],
    "instruments": ["period", "cp_id", "instrument_id"],
}
PERIOD_RE = re.compile(r"\d{4}(0[1-9]|1[0-2])")
# deliberately not there: every column is loaded as TEXT, whatever
# field_definitions.csv says about fields with these names
NO_FIELD_DEFINITIONS = HERE / "load_counterparties_no_field_definitions.csv"

logger = logging.getLogger(__name__)


def find_files(data_dir, dataset):
    """All files in data_dir/dataset, newest first. Any unexpected name aborts."""
    folder = data_dir / dataset
    if not folder.is_dir():
        raise SystemExit(f"{folder}: directory not found")
    name_re = re.compile(rf"{dataset}_(\d{{8}}).*\.csv")
    found = []
    for path in folder.iterdir():
        match = name_re.fullmatch(path.name)
        try:
            if not match or not path.is_file():
                raise ValueError
            datetime.datetime.strptime(match.group(1), "%Y%m%d")
        except ValueError:
            raise SystemExit(f"{path.name}: not a file named {dataset}_YYYYMMDD*.csv")
        found.append(path)
    if not found:
        raise SystemExit(f"{folder}: no {dataset} files")
    # by stem, so x_20260101 is older than x_20260101-b
    return sorted(found, key=lambda p: p.stem, reverse=True)


def quoted(columns):
    return ", ".join(f'"{c}"' for c in columns)


def create_all_table(conn, table, keys, attributes):
    ids = keys[1:]
    cols = ", ".join(["period INTEGER NOT NULL"] + [f"{k} TEXT NOT NULL" for k in ids]
                     + [f'"{a}" TEXT' for a in attributes])
    conn.execute(f"CREATE TABLE {table} ({cols}, PRIMARY KEY ({', '.join(ids)}, period))")


def check_layout(path, keys):
    """Header and field count. Done before loading: pandas silently shifts or
    pads columns when a row has the wrong number of fields."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f, delimiter=";", strict=True)
            header = next(reader, [])
            lowered = [c.lower() for c in header]
            if not set(keys) <= set(header):
                raise SystemExit(f"{path.name}: header must contain {', '.join(keys)}")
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


def check_rows(staging, path, keys):
    """Value checks on the freshly loaded `incoming` table."""
    ids = keys[1:]
    columns = ", ".join(keys)
    for period, *values in staging.execute(f"SELECT {columns} FROM incoming"):
        if period is None or not PERIOD_RE.fullmatch(period):
            raise SystemExit(f"{path.name}: bad period {period!r} (expected YYYYMM)")
        for name, value in zip(ids, values):
            if value is None or not value.strip():
                raise SystemExit(f"{path.name}: empty {name} in period {period}")
    duplicate = staging.execute(
        f"SELECT {columns} FROM incoming GROUP BY {columns} HAVING COUNT(*) > 1"
    ).fetchone()
    if duplicate:
        found = ", ".join(f"{k} {v}" for k, v in zip(keys, duplicate))
        raise SystemExit(f"{path.name}: key appears more than once ({found})")


def stage(staging, dataset, files):
    """Check and load every file, newest first, into staging.<dataset>_all.
    Returns the attribute columns: all those met in any file."""
    table, keys = f"{dataset}_all", KEYS[dataset]
    create_all_table(staging, table, keys, [])
    attributes = {}   # lowercase (as sqlite compares) -> spelling in the newest file
    loader = TableLoader(NO_FIELD_DEFINITIONS)
    for path in files:
        header = check_layout(path, keys)
        loader.load(staging, path, "incoming")
        check_rows(staging, path, keys)
        for name in header:
            if name not in keys and name.lower() not in attributes:
                attributes[name.lower()] = name
                staging.execute(f'ALTER TABLE {table} ADD COLUMN "{name}" TEXT')
        # newest first, so a key that is already there wins over this file's
        columns = quoted(header)
        added = staging.execute(
            f"INSERT OR IGNORE INTO {table} ({columns}) SELECT {columns} FROM incoming"
        ).rowcount
        staging.commit()
        if added:
            logger.info("%s: relevant, %d rows used", path.name, added)
        else:
            logger.info("%s: skipped, fully covered by newer files", path.name)
    return list(attributes.values())


def publish(db_path, staging, attributes_by_dataset):
    """Replace the tables and views of all datasets in one transaction."""
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for dataset, attributes in attributes_by_dataset.items():
            table, first_last = f"{dataset}_all", f"{dataset}_first_last"
            keys = KEYS[dataset]
            ids = ", ".join(keys[1:])
            columns = keys + attributes
            # first_last used to be a table, so drop it as whatever it is now
            old = conn.execute("SELECT type FROM sqlite_master WHERE name = ?", (first_last,)).fetchone()
            if old:
                conn.execute(f"DROP {old[0].upper()} {first_last}")
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            create_all_table(conn, table, keys, attributes)
            placeholders = ", ".join("?" for _ in columns)
            conn.executemany(
                f"INSERT INTO {table} VALUES ({placeholders})",
                staging.execute(f"SELECT {quoted(columns)} FROM {table}"),
            )
            conn.execute(
                f"CREATE VIEW {first_last} AS"
                f" SELECT {ids}, MIN(period) AS first_period, MAX(period) AS last_period"
                f" FROM {table} GROUP BY {ids}"
            )
        conn.execute("COMMIT")
    finally:
        conn.close()   # an uncommitted transaction is rolled back


def main():
    parser = argparse.ArgumentParser()
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--env", choices=["prod", "test"], help="envs/<env>/config.json")
    where.add_argument("--config", help="explicit config.json path")
    parser.add_argument("--data-dir", default=HERE, type=Path, help="holds the dataset folders (default: next to the script)")
    args = parser.parse_args()

    # all names first: a bad one aborts before anything is loaded
    files = {dataset: find_files(args.data_dir, dataset) for dataset in KEYS}
    staging = sqlite3.connect("")   # private temporary database, on disk if large
    try:
        attributes = {dataset: stage(staging, dataset, files[dataset]) for dataset in KEYS}
        db_path = db_storage_dir(args.config or config_path_for_env(args.env)) / DB_NAME
        publish(db_path, staging, attributes)
    finally:
        staging.close()
    logger.info("%s rebuilt in %s", ", ".join(KEYS), db_path)


if __name__ == "__main__":
    main()
