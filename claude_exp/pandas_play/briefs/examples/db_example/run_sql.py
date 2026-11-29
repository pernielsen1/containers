#!/usr/bin/env python3
"""
run_sql.py <sql-script> [--db generic_example] [--output out.csv] (--env prod|test | --config PATH)

Runs every ';'-separated statement in sql-script against
db_storage_dir()/<db>.db (same ".db" naming as load_table.py). Comments
use sqlite's own '--' syntax. A statement of the form

    PRAGMA export = 'path/to/file.csv';   -- or .xlsx
    PRAGMA export = 'path/to/file.xlsx --sheet Totals';

is a script-level directive, not real SQL: run_sql.py intercepts it
instead of sending it to sqlite and writes the LAST result set (from
the most recent SELECT) to that path -- format picked from the
extension. --sheet is xlsx only: a plain export (no --sheet) overwrites
the whole file each time, same as always; naming a sheet instead
appends that sheet to the workbook at that path, so several PRAGMA
export calls in one run -- including from an included child script --
can build up one workbook with several sheets. The same path+sheet
twice in one run is an error, not a silent overwrite. Since PRAGMA is
real SQL syntax and sqlite silently no-ops any pragma name it doesn't
recognise, the script stays valid to run with a plain sqlite3 client
too. A statement that's entirely a '--' comment (once any comment
lines are stripped, nothing is left) is skipped rather than sent to
sqlite -- so commenting out the last real line of a script doesn't
erase the result set that would otherwise have been shown/exported.
UDFs from udf_definitions.csv are always
registered (see run_sql_udf.py); a second directive

    PRAGMA udf_extra = 'my_udfs.csv';   -- path relative to the file it's in

adds that csv's UDFs for this script only. A third directive

    PRAGMA include = 'shared.sql';      -- path relative to the file it's in

splices that script's statements in at that point (recursively, cycles
rejected) -- lets a "mother script" reuse shared setup (views,
formatting) from one place while keeping its own PRAGMA export calls.
A fourth directive

    PRAGMA load_table = 'infile.csv table_name --delimiter , --decimal .';

loads a csv/xlsx into a table on this script's own connection --
same flags as load_table.py's CLI (minus db selection, since the
connection already exists), parsed the same way a shell would split
them; infile is resolved relative to the file the directive is in. A
fifth directive

    PRAGMA print = 'now open out.csv and check the totals';

prints the message to the console right then -- an instruction for
whoever is watching the run, e.g. a manual next step. A sixth directive

    PRAGMA show_result = 'off';         -- or 'on' (the default)

stops the last result set (or the "no result set" line) being shown
on the console at the end of the run -- for scripts in a production
stream, where it's noise. Position doesn't matter; print/export
messages and --output are unaffected. Only honoured in the top-level
script -- inside an included file it's ignored, so a shared include
can't silently switch output off for every script using it.
A seventh directive
    PRAGMA script_var = 'out_dir=/tmp/x';   -- literal value
    PRAGMA script_var = 'out_dir=$HOME';    -- value of environment variable HOME
    PRAGMA script_var = 'outfile=${out_dir}/f.csv';  -- uses an earlier script_var

defines a variable; every later PRAGMA directive (including ones from
included scripts) has ${out_dir} replaced by its value before it runs,
e.g. PRAGMA export = '${out_dir}/out.csv'. An unset environment
variable or an undefined ${name} is an error, not an empty string.
An eighth directive
    PRAGMA load_local = 'table';                  -- into the sqlite_prod connection
    PRAGMA load_local = 'table --conn sqlite_test';
copies the latest result set -- from ANY connection (mysql, db2, sqlite...) -- into a
table in a local sqlite database: the table is replaced each time, every column is TEXT
unless (table, field) is typed in field_definitions.csv (same rules as load_table), NULL
stays NULL, and it is all-or-nothing. The target must be a sqlite connection other than the
source database; duplicate column names in the result are an error (alias them).
A ninth directive
    PRAGMA fail_if_rows = 'optional message';

is a validation stop: if the latest result set has any rows, the script halts right there,
prints the message and the offending rows, and exits with code 4 (EXIT_ROWS_FOUND) WITHOUT
committing -- earlier INSERT/UPDATE/DELETE are rolled back (DDL auto-commits on most databases). An empty result set carries on. If the
environment variable RUN_SQL_EJECT_CSV is set (sql_ui does this) the offending rows are
also written there as csv, so a caller can show them as a table.
A config directory can be passed with --config-dir DIR: connections.json, udf_definitions.csv
and field_definitions.csv are then ALL read from DIR (each must exist -- no fallback to the
script's own directory). --connections still overrides connections.json alone. Without either,
app_config.json {"connections": "path"} next to the code says where connections.json is.
A connection's own "field_definitions" entry replaces the field_definitions.csv for runs on
that connection (load_table and load_local).
--output works the same way from the
command line for the final result set. --env is the normal way to
pick prod/test; --config overrides it with an explicit config.json
path (e.g. samples/config.json).
"""
import argparse
import os
import re
import shlex
import sys
from pathlib import Path

import pandas as pd

from connections import (DEFAULT_LOCAL_CONNECTION, connections_path, field_definitions_for,
                         legacy_connection, load_connection, resolve_config_dir)
from credentials import SessionCredentials
from db_drivers import DbConnectionError, get_driver
from db_drivers.base import EXIT_CONNECT_FAILED, EXIT_ROWS_FOUND
from run_sql_udf import DEFAULT_UDF_CSV, register_udfs
from load_table import TableLoader

EXPORT_PRAGMA_RE = re.compile(r"^PRAGMA\s+export\s*=\s*'([^']+)'$", re.IGNORECASE)
UDF_EXTRA_PRAGMA_RE = re.compile(r"^PRAGMA\s+udf_extra\s*=\s*'([^']+)'$", re.IGNORECASE)
INCLUDE_PRAGMA_RE = re.compile(r"^PRAGMA\s+include\s*=\s*'([^']+)'$", re.IGNORECASE)
LOAD_TABLE_PRAGMA_RE = re.compile(r"^PRAGMA\s+load_table\s*=\s*'([^']+)'$", re.IGNORECASE)
PRINT_PRAGMA_RE = re.compile(r"^PRAGMA\s+print\s*=\s*'([^']+)'$", re.IGNORECASE)
SHOW_RESULT_PRAGMA_RE = re.compile(r"^PRAGMA\s+show_result\s*=\s*'([^']+)'$", re.IGNORECASE)
LOAD_LOCAL_PRAGMA_RE = re.compile(r"^PRAGMA\s+load_local\s*=\s*'([^']+)'$", re.IGNORECASE)
FAIL_IF_ROWS_PRAGMA_RE = re.compile(r"^PRAGMA\s+fail_if_rows\s*(?:=\s*'([^']*)')?$", re.IGNORECASE)
SCRIPT_VAR_PRAGMA_RE = re.compile(r"^PRAGMA\s+script_var\s*=\s*'([^']+)'$", re.IGNORECASE)
VAR_REF_RE = re.compile(r"\$\{(\w+)\}")


def define_script_var(script_vars, spec):
    """spec is 'name=value' or 'name=$ENVVAR' (also '$' + '{ENVVAR}').
    ${other} inside value expands an earlier script_var; a bare $NAME/${NAME}
    that matches an earlier script_var is that var, otherwise an env variable."""
    name, sep, value = spec.partition("=")
    name, value = name.strip(), value.strip()
    if not sep or not re.fullmatch(r"\w+", name):
        raise SystemExit(f"PRAGMA script_var: expected 'name=value' -- {spec}")
    if re.fullmatch(r"\$\{?\w+\}?", value) and value[1:].strip("{}") not in script_vars:
        env_name = value[1:].strip("{}")
        if env_name not in os.environ:
            raise SystemExit(f"PRAGMA script_var: environment variable {env_name} is not set -- {spec}")
        value = os.environ[env_name]
    else:
        # earlier script_vars can be used in the value: 'outfile=${out_dir}/f.csv'
        value = expand_vars(value, script_vars)
    script_vars[name] = value


def expand_vars(text, script_vars):
    """Replace ${name} with the script_var of that name."""
    def sub(m):
        if m.group(1) not in script_vars:
            raise SystemExit(f"undefined script variable ${{{m.group(1)}}} -- {text}")
        return script_vars[m.group(1)]
    return VAR_REF_RE.sub(sub, text)


def frame_from_result(columns, rows):
    """DataFrame for a result set. pandas turns an integer column holding a
    NULL into float64 ('10.0' in the console / csv / table, and big unsigned
    values lose digits), so such a column is kept as Python ints with None
    for the NULLs. Real/decimal/text columns are left to pandas as before."""
    df = pd.DataFrame(rows, columns=columns)
    for i in range(len(columns)):
        values = [row[i] for row in rows]
        non_null = [v for v in values if v is not None]
        if non_null and len(non_null) < len(values) and all(type(v) is int for v in non_null):
            df.isetitem(i, pd.Series(values, dtype=object))
    return df


def build_load_local_parser():
    parser = argparse.ArgumentParser(prog="PRAGMA load_local", add_help=False)
    parser.add_argument("table")
    parser.add_argument("--conn", default=DEFAULT_LOCAL_CONNECTION,
                        help="sqlite connection to load into (default %(default)s)")
    return parser


def open_local_target(conn_name, connections_path, source_driver):
    """The sqlite connection PRAGMA load_local writes into, opened and ready."""
    cfg = load_connection(conn_name, connections_path)
    try:
        cls = get_driver(cfg["driver"])
    except ValueError as e:
        raise SystemExit(str(e))
    if not cls.supports_load_table:
        raise SystemExit(f"PRAGMA load_local: '{conn_name}' ({cfg['driver']}) must be a sqlite connection -- "
                         "the local copy always lives in sqlite")
    target = cls(cfg)
    if getattr(source_driver, "db_path", None) and source_driver.db_path() == target.db_path():
        raise SystemExit(f"PRAGMA load_local: '{conn_name}' is the same database as the source -- "
                         "use CREATE TABLE ... AS SELECT inside it instead")
    try:
        target.connect()
    except DbConnectionError as e:
        raise SystemExit(f"PRAGMA load_local: {e}")
    return target


def directive_text(stmt):
    """stmt minus leading '--' comment lines, so a comment block above a
    PRAGMA directive doesn't stop it matching."""
    lines = stmt.splitlines()
    while lines and (not lines[0].strip() or lines[0].lstrip().startswith("--")):
        lines.pop(0)
    return "\n".join(lines).strip()


def split_statements(sql_text):
    """Split on ';' -- but only one outside a '--' comment, a /* */
    comment, a 'string' or a "quoted name" ('' / "" escape a quote)."""
    statements, start, i, n = [], 0, 0, len(sql_text)
    while i < n:
        ch = sql_text[i]
        if ch in "'\"":
            i = sql_text.find(ch, i + 1)
            while i != -1 and sql_text[i + 1:i + 2] == ch:
                i = sql_text.find(ch, i + 2)
            i = n if i == -1 else i + 1
        elif sql_text.startswith("--", i):
            i = sql_text.find("\n", i)
            i = n if i == -1 else i
        elif sql_text.startswith("/*", i):
            i = sql_text.find("*/", i + 2)
            i = n if i == -1 else i + 2
        elif ch == ";":
            statements.append(sql_text[start:i])
            start = i = i + 1
        else:
            i += 1
    statements.append(sql_text[start:])
    return [s.strip() for s in statements if s.strip()]


def read_statements(script_path, _chain=()):
    """(stmt, source_path) pairs for script_path, with PRAGMA include
    statements recursively replaced by the included script's own
    statements (so execution order and udf_extra/export still work
    from wherever they're actually written). _chain is the include
    path leading here, used only to reject a cycle."""
    script_path = script_path.resolve()
    if script_path in _chain:
        trail = " -> ".join(str(p) for p in (*_chain, script_path))
        raise SystemExit(f"PRAGMA include cycle detected: {trail}")
    if not script_path.exists():
        raise SystemExit(f"{script_path} not found")

    statements = []
    for stmt in split_statements(script_path.read_text(encoding="utf-8")):
        include_match = INCLUDE_PRAGMA_RE.match(directive_text(stmt))
        if include_match:
            included_path = script_path.parent / include_match.group(1)
            statements.extend(read_statements(included_path, (*_chain, script_path)))
        else:
            statements.append((stmt, script_path))
    return statements


def build_export_pragma_parser():
    """path positional + --sheet, xlsx only (see write_result)."""
    parser = argparse.ArgumentParser(prog="PRAGMA export", add_help=False)
    parser.add_argument("path")
    parser.add_argument("--sheet", help="xlsx only: sheet name -- repeat PRAGMA export with a "
                         "different --sheet for the same path to add sheets to one workbook "
                         "(default: overwrite the whole file each time, like plain export)")
    return parser


def write_result(df, path, sheet=None, xlsx_sheets=None):
    """Write df to path as csv or xlsx, picked from the file extension.
    xlsx_sheets tracks, for this run, which (resolved path, sheet name)
    pairs have already been written -- so a second PRAGMA export with a
    different --sheet for the same path appends a sheet to that workbook
    instead of overwriting it, and a repeated --sheet name is caught as
    a mistake rather than silently losing the earlier sheet."""
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        if sheet is not None:
            raise SystemExit(f"PRAGMA export: --sheet is xlsx only -- {path}")
        df.to_csv(path, sep=";", decimal=",", index=False, encoding="utf-8-sig")
        print(f"wrote {len(df)} rows -> {path}")
    elif suffix == ".xlsx":
        if sheet is None:
            df.to_excel(path, index=False)
            print(f"wrote {len(df)} rows -> {path}")
        else:
            resolved = Path(path).resolve()
            sheets_done = xlsx_sheets.setdefault(resolved, set())
            if sheet in sheets_done:
                raise SystemExit(f"PRAGMA export: sheet '{sheet}' already written to {path} this run")
            mode = "a" if sheets_done else "w"
            kwargs = {"if_sheet_exists": "error"} if mode == "a" else {}
            with pd.ExcelWriter(path, engine="openpyxl", mode=mode, **kwargs) as writer:
                df.to_excel(writer, sheet_name=sheet, index=False)
            sheets_done.add(sheet)
            print(f"wrote {len(df)} rows -> {path}#{sheet}")
    else:
        raise SystemExit(f"export: unsupported file extension '{suffix}' (use .csv or .xlsx) -- {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("sql_script")
    parser.add_argument("--db", default="download")
    parser.add_argument("--output")
    parser.add_argument("--env", choices=["prod", "test"], help="normal mode: envs/<env>/config.json")
    parser.add_argument("--config", help="explicit config.json path -- overrides --env")
    parser.add_argument("--conn", help="named connection from connections.json (any driver)")
    parser.add_argument("--connections", help="connections.json path (default: --config-dir's, "
                        "else app_config.json's, else next to this script)")
    parser.add_argument("--config-dir", help="directory holding connections.json, udf_definitions.csv and "
                        "field_definitions.csv -- all three required, no fallback")
    args = parser.parse_args()

    udf_csv, field_definitions, config_files = DEFAULT_UDF_CSV, None, None
    if args.config_dir:
        config_files = resolve_config_dir(args.config_dir)
        udf_csv = config_files["udf_definitions.csv"]
        field_definitions = config_files["field_definitions.csv"]

    if args.conn and (args.env or args.config):
        raise SystemExit("--conn cannot be combined with --env/--config")
    if not args.conn and not args.env and not args.config:
        raise SystemExit("pass --conn <name> (or --env prod|test, or --config <path>)")
    # resolved after the argument checks; also used by PRAGMA load_local, so
    # needed for the legacy flags too.
    args.connections = connections_path(args.connections, config_files)
    if args.conn:
        conn_cfg = load_connection(args.conn, args.connections)
        conn_name = args.conn
        # the run's (source) connection decides the typing, also for load_local
        field_definitions = field_definitions_for(conn_name, conn_cfg, args.connections) or field_definitions
    else:
        conn_cfg = legacy_connection(args.env, args.config, args.db)
        conn_name = "sqlite"

    script_path = Path(args.sql_script)
    if not script_path.exists():
        raise SystemExit(f"{script_path} not found")

    # includes are expanded first -- statements is (stmt, source_path)
    # pairs, source_path being whichever file actually wrote that
    # statement (the mother script or one it included), so a later
    # relative udf_extra path resolves against the right directory.
    statements = read_statements(script_path)
    if not statements:
        raise SystemExit(f"{script_path} contains no sql statements")

    try:
        driver_cls = get_driver(conn_cfg["driver"])
    except ValueError as e:
        raise SystemExit(str(e))
    credentials = SessionCredentials().get(conn_name) if driver_cls.needs_credentials else None
    driver = driver_cls(conn_cfg, credentials)
    try:
        driver.connect()
    except DbConnectionError as e:
        print(e, file=sys.stderr)
        raise SystemExit(EXIT_CONNECT_FAILED)

    # UDFs must exist before any statement runs, so udf_extra pragmas are
    # pre-scanned (their position in the script doesn't matter). sqlite only.
    if driver.supports_udf:
        register_udfs(driver.raw_connection, udf_csv)
    script_vars = {}
    for stmt, source_path in statements:
        text = directive_text(stmt)
        var_match = SCRIPT_VAR_PRAGMA_RE.match(text)
        if var_match:
            define_script_var(script_vars, var_match.group(1))
        udf_match = UDF_EXTRA_PRAGMA_RE.match(text)
        if udf_match:
            udf_match = UDF_EXTRA_PRAGMA_RE.match(expand_vars(text, script_vars))
            if not driver.supports_udf:
                raise SystemExit(f"PRAGMA udf_extra: not supported by the {driver.name} driver")
            register_udfs(driver.raw_connection, source_path.parent / udf_match.group(1))

    # one TableLoader for the whole run -- PRAGMA load_table calls share
    # it, so field_definitions.csv is read once and cached, not per call.
    table_loader = TableLoader(field_definitions)
    # tracks which (resolved path, sheet name) pairs PRAGMA export --sheet
    # has already written this run, across the mother script and any
    # included children -- see write_result.
    xlsx_sheets = {}

    top_level_path = script_path.resolve()
    show_result = True
    result_df = None
    last_result = None
    script_vars = {}
    for stmt, source_path in statements:
        if not directive_text(stmt):
            # nothing left once comment/blank lines are stripped -- the
            # whole statement was commented out. Skip it rather than
            # sending it to sqlite: a no-op execute() still clears
            # result_df/last_cursor, which would otherwise make
            # commenting out the last real line of a script look like
            # an action query with nothing to show.
            continue
        var_match = SCRIPT_VAR_PRAGMA_RE.match(directive_text(stmt))
        if var_match:
            define_script_var(script_vars, var_match.group(1))
            continue
        # only PRAGMA directives are expanded -- never plain SQL, so a
        # variable can't inject into a query. Leading comments are
        # dropped for directives (keeps a stray ${...} in one unexpanded).
        if re.match(r"PRAGMA\s", directive_text(stmt), re.IGNORECASE):
            stmt = expand_vars(directive_text(stmt), script_vars)
        if UDF_EXTRA_PRAGMA_RE.match(stmt):
            continue
        export_match = EXPORT_PRAGMA_RE.match(directive_text(stmt))
        if export_match:
            if result_df is None:
                raise SystemExit(f"PRAGMA export: no result set to export -- {stmt}")
            export_args = build_export_pragma_parser().parse_args(shlex.split(export_match.group(1)))
            write_result(result_df, export_args.path, sheet=export_args.sheet, xlsx_sheets=xlsx_sheets)
            continue
        load_local_match = LOAD_LOCAL_PRAGMA_RE.match(directive_text(stmt))
        if load_local_match:
            # like export: reads the latest result set, doesn't change it
            if last_result is None or last_result.columns is None:
                raise SystemExit(f"PRAGMA load_local: no result set to load -- {stmt}")
            local_args = build_load_local_parser().parse_args(shlex.split(load_local_match.group(1)))
            target = open_local_target(local_args.conn, args.connections, driver)
            try:
                n_rows = table_loader.load_result(target.raw_connection, last_result.columns,
                                                  last_result.rows, local_args.table)
            finally:
                target.close()
            print(f"loaded {n_rows} rows -> {local_args.conn}:{local_args.table}")
            continue
        load_table_match = LOAD_TABLE_PRAGMA_RE.match(directive_text(stmt))
        if load_table_match:
            # not a query -- doesn't touch result_df/last_cursor, same
            # as export above just reads them rather than setting them.
            if not driver.supports_load_table:
                raise SystemExit(f"PRAGMA load_table: not supported by the {driver.name} driver (sqlite only)")
            table_loader.load_from_pragma(driver.raw_connection, source_path.parent, load_table_match.group(1))
            continue
        fail_match = FAIL_IF_ROWS_PRAGMA_RE.match(directive_text(stmt))
        if fail_match:
            if result_df is None:
                raise SystemExit(f"PRAGMA fail_if_rows: no result set to check -- {stmt}")
            if len(result_df):
                eject_path = os.environ.get("RUN_SQL_EJECT_CSV")
                if eject_path:
                    write_result(result_df, eject_path)
                print(f"ERROR: {fail_match.group(1) or 'PRAGMA fail_if_rows'} -- {len(result_df)} row(s) found")
                print(result_df.fillna("").to_string(index=False))
                driver.close()            # no commit: everything this run did is rolled back
                raise SystemExit(EXIT_ROWS_FOUND)
            continue
        print_match = PRINT_PRAGMA_RE.match(directive_text(stmt))
        if print_match:
            print(print_match.group(1))
            continue
        show_result_match = SHOW_RESULT_PRAGMA_RE.match(directive_text(stmt))
        if show_result_match:
            value = show_result_match.group(1).strip().lower()
            if value not in ("on", "off"):
                raise SystemExit(f"PRAGMA show_result: expected 'on' or 'off' -- {stmt}")
            # top-level only -- an include's setting is ignored (see docstring).
            if source_path == top_level_path:
                show_result = value == "on"
            continue
        last_result = driver.execute(stmt)
        # non-SELECT statements (CREATE/INSERT/UPDATE/...) have no
        # columns -- only a SELECT's result carries forward.
        if last_result.columns is not None:
            result_df = frame_from_result(last_result.columns, last_result.rows)
        else:
            result_df = None
    driver.commit()
    driver.close()

    if args.output:
        if result_df is None:
            raise SystemExit("last statement produced no result set -- nothing to write to --output")
        write_result(result_df, args.output)
    elif not show_result:
        pass
    elif result_df is not None:
        # SQL NULL becomes NaN/None once fetchall()'s rows go into a
        # DataFrame (pandas upcasts an int/float column with a missing
        # value to float64+NaN) -- fillna('') displays it as blank,
        # same as NULL means nothing, not the literal text "NaN".
        print(result_df.fillna("").to_string(index=False))
    elif last_result is None:
        # every statement in the script was commented out (or it had
        # none) -- nothing ever ran.
        print("no result set (nothing executed)")
    elif last_result.rowcount >= 0:
        # last statement was an action query (INSERT/UPDATE/DELETE),
        # not a SELECT -- nothing to display, but say so rather than
        # exiting silently. rowcount is -1 for DDL (CREATE/DROP/...),
        # where "rows affected" isn't a meaningful concept.
        print(f"no result set (action query) -- {last_result.rowcount} row(s) affected")
    else:
        print("no result set (action query)")


if __name__ == "__main__":
    main()
