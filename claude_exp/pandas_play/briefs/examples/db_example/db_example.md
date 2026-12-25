# db_example

A local working store for data work: run SQL scripts against **sqlite, MySQL or DB2** from the
command line or a browser UI, copy query results into a local sqlite database, load csv/xlsx
into typed tables, and extend SQL with Python functions (UDFs). Python 3 + pandas; the drivers
need `pymysql` (mysql) or `ibm_db` (db2) only if you use them. Run everything from this
directory with `python3`.

```
python3 sql_ui.py                                   # browser UI on http://127.0.0.1:8765/
python3 run_sql.py sql/sqlite_test/01_hello.sql --conn sqlite_test
python3 -m pytest                                   # 388 tests, ~5 minutes
```

## Layout

```
db_example/
  run_sql.py              run a .sql script on any connection; show / export the last result set
  sql_ui.py, sql_ui.html  browser UI for run_sql.py
  connections.json        named connections: sqlite_prod, sqlite_test, mysql_local, db2_local
  app_config.json         optional, you create it: where connections.json is
  connections.py          finds and loads connections.json; maps the legacy --env/--db/--config to sqlite
  credentials.py          user id / password: env vars, else one hidden prompt per session
  db_drivers/             one file per database: base.py (contract), db_sqlite.py, db_mysql.py,
                          db_db2.py, __init__.py (registry)
  load_table.py           csv/xlsx -> sqlite table; TableLoader (also behind PRAGMA load_local)
  load_counterparties.py  versioned counterparties/ validations/ instruments/ csv files ->
                          <name>_all (+ view <name>_first_last) in counterparties.db
                          (brief: load_counterparties.md; query with --conn counterparties_test)
  field_definitions.csv   column typing for load_table / load_local
  config_loader.py        reads db_storage_dir from a config.json
  run_sql_udf.py          UDF loader + built-in UDFs; udf_definitions.csv = the always-on UDFs
  anacredit_postal_code.py, postal_code_formats.csv   AnaCredit postal-code UDFs
  csv_typing.py, create_sp.py                         helpers / the original UDF demo
  load.sh, load_test.sh, build_test_input.py          load the prod/test fixtures
  envs/prod/, envs/test/  each: config.json + input/ (the sqlite environments)
  sql/                    scripts shown in sql_ui; sample folders sqlite_test/ mysql_test/ db2_test/
  samples/                small self-contained examples (own config.json)
  tests/                  all test_*.py (settings in pytest.ini)
```

## Connections and drivers

Every run goes through a **driver**, chosen by a named connection in `connections.json`
(details only, never passwords):

```json
{
  "sqlite_prod": {"driver": "sqlite", "env": "prod", "db": "download"},
  "sqlite_test": {"driver": "sqlite", "env": "test", "db": "download"},
  "mysql_local": {"driver": "mysql", "host": "127.0.0.1", "port": 3306},
  "db2_local":   {"driver": "db2", "host": "localhost", "port": 50000, "database": "SAMPLE"}
}
```

`run_sql.py script.sql --conn NAME`. The older
`--env prod|test [--db NAME]` / `--config PATH` still work -- they become a sqlite connection --
but can't be combined with `--conn`. More sqlite databases = more entries, e.g.
`{"driver": "sqlite", "env": "test", "db": "mydb"}`.

### Where `connections.json` is

To keep it outside the code directory, create `app_config.json` next to the code:

```json
{"connections": "~/my_config/connections.json"}
```

`run_sql.py` and `sql_ui.py` use the first of these that applies:

1. `--connections PATH`
2. `--config-dir DIR` -> `DIR/connections.json`
3. `app_config.json`
4. `connections.json` next to the code

A relative path in `app_config.json` is relative to the folder of `app_config.json`; `~` is
expanded. A file it names that doesn't exist is an error (no fall back to the root file), and so
are invalid JSON and unknown keys. `app_config.json` is only read when 1 and 2 are absent.
`sql_ui` reads it at start-up (restart after a change); `connections.json` itself is re-read on
each request.

### Typing per connection

A connection may name its own typing file (format under *Loading data*):

```json
"db2_local": {"driver": "db2", "host": "localhost", "port": 50000, "database": "SAMPLE",
              "field_definitions": "db2_fields.csv"}
```

- It applies to runs on that connection: `PRAGMA load_table`, and `PRAGMA load_local` where it is
  the **source** (`--conn`). The target connection's setting is ignored.
- It **replaces** the `field_definitions.csv` that would otherwise apply (`--config-dir`'s, else
  the root one) -- the two are not merged, default rows included.
- A relative path is relative to the folder of `connections.json`; `~` is expanded. A missing file
  stops the run before any statement.
- `--env` / `--config` runs and the `load_table.py` command line have no connection entry, so no
  such setting.

| Driver | Package | Notes |
|---|---|---|
| `sqlite` | stdlib | file in the env's `db_storage_dir`; the only driver with UDFs (`PRAGMA udf_extra`) and `PRAGMA load_table` |
| `mysql` | `pymysql` | `host`, `port` (3306), optional `database` (or `USE db;` in the script) |
| `db2` | `ibm_db` | `host`, `port` (50000), `database` (required), optional `"security": "SSL"` |

**Login.** A driver that needs one reads `SQL_USER_<CONN>` / `SQL_PASSWORD_<CONN>` (connection
name upper-cased, non-alphanumerics -> `_`), else prompts (password hidden), at most once per
session. Never written to disk, never on a command line. On the CLI a session is one run, so
`export` the two variables to avoid the prompt; `sql_ui` asks once in a dialog and keeps the
answer in server memory. A failed connect prints one line (password masked) and exits **3**;
`sql_ui` then forgets the credentials and asks again.

**Local MySQL test container** (`~/containers/claude_exp/company_id_ora/compose_mysql.yaml`):

```
cd ~/containers/claude_exp/company_id_ora
PN_MYSQL_USER=per PN_MYSQL_PASSWORD=password_per docker compose -f compose_mysql.yaml up -d
```

(the same value is also the root password -- fine for a local test box). Oracle XE in the same
folder needs ~1.2 GB free to create its database and failed on the 2 GB WSL default.

**Adding a driver:** subclass `DbDriver` (or `NetworkDbDriver` if it needs a login -- the
credential handling comes with it) in `db_drivers/db_<name>.py`; implement `connect()`,
`execute(stmt)` -> `QueryResult(columns, rows, rowcount)` (`columns=None` for an action query),
`commit()`, `close()`; raise `DbConnectionError` (never containing the password) on a failed
connect. Set `supports_udf` / `supports_load_table` only if true. Register it in
`db_drivers/__init__.py` and add a `connections.json` entry. `db_db2.py` is the shortest example.

**sqlite environments:** `--env prod|test` = `envs/<env>/config.json`; its `db_storage_dir`
is where the `.db` files live -- deliberately a local temp dir, **not** a synced folder (a live
sqlite file must not be synced; `samples/sync.sh` copies closed snapshots to `onedrive_sync_dir`).
`{TEMP}` in the value is replaced by the `TEMP` environment variable.

## Running SQL -- `run_sql.py`

```
python3 run_sql.py <script.sql> [--output out.csv]
        (--conn NAME | --env prod|test [--db NAME] | --config PATH [--db NAME])
        [--connections PATH] [--config-dir DIR]
```

- Runs every `;`-separated statement; `;` inside `--` / `/* */` comments, `'strings'` and
  `"names"` doesn't split. A statement that is only a comment is skipped, so commenting out the
  last real line keeps the earlier result.
- A script ending in a SELECT prints the result (`--output` writes `.csv` -- `;` separated,
  utf-8-sig -- or `.xlsx`); ending in an action query reports the rows affected.
- An integer column containing NULL stays integer (`10`, blank, `30`, not `10.0`) in the console,
  csv, xlsx and table view; big unsigned values stay exact.
- **Directives** are `PRAGMA name = 'value';` -- intercepted by run_sql.py, harmless to a plain
  sqlite client; they work on every driver except where noted, and may be preceded by `--` comments.

| Directive | Effect |
|---|---|
| `PRAGMA export = 'f.csv';` / `'f.xlsx --sheet Name';` | write the latest result set; `--sheet` adds a sheet to one workbook instead of overwriting (xlsx only; same path+sheet twice is an error) |
| `PRAGMA include = 'other.sql';` | splice that script in at this point |
| `PRAGMA load_table = 'infile table ...';` | load a csv/xlsx into a table, right here (**sqlite only**) |
| `PRAGMA load_local = 'table [--conn NAME]';` | copy the latest result set into a local sqlite table (default `sqlite_prod`) |
| `PRAGMA udf_extra = 'x.csv';` | register the UDFs in `x.csv` for this script (**sqlite only**) |
| `PRAGMA fail_if_rows = 'message';` | validation stop: if the latest result set has rows, print them with the message and exit **4** without committing (earlier INSERT/UPDATE/DELETE rolled back; DDL auto-commits); empty -> carry on. `sql_ui` shows the rows as a table with a warning |
| `PRAGMA print = 'message';` | print a message at this point |
| `PRAGMA show_result = 'off';` | don't show the final result set (top-level script only; `on` is the default) |
| `PRAGMA script_var = 'name=value';` | define `${name}` for later PRAGMA directives -- never expanded in plain SQL. `'name=$ENVVAR'` takes an environment variable; a value may use earlier variables |

**`--config-dir DIR`** reads `connections.json`, `udf_definitions.csv` and `field_definitions.csv`
all from `DIR` instead of next to the code. All three must exist -- a missing directory or file is
fatal, there is no fallback to the code directory. `--connections` still overrides
`connections.json` alone, and a connection's own `field_definitions` overrides the directory's
`field_definitions.csv`. `test_config/` is a copy of the three files in which `a_key` is typed
integer for table `test_csv_a_key`; `sql/sqlite_test/02_typeof_a_key.sql` shows `typeof(a_key)`:
`text` by default, `integer` with `--config-dir test_config`.

**`include`** splices statements in place and in order; includes nest, a diamond is fine, a
cycle is rejected with an error naming it; a missing file is reported before anything runs.
Relative paths (`include`, `udf_extra`, `load_table` infile) resolve **next to the file that
contains the directive**, so a shared script stays relocatable; `export` paths resolve against the
working directory.

**`load_table`** takes `load_table.py`'s CLI arguments minus the database ones, split like a shell
(`'"my dir/a.xlsx" a_cust --sheet Sheet2'`). It runs in place, so later statements can query the
table, and doesn't touch the last result set. `--delimiter` also takes names (`comma`,
`semi_colon`, `tab`, `pipe`, `space`) -- easier than a bare `;` inside a PRAGMA value.

**`load_local`** -- the "download" pattern: query mysql/db2/..., keep a local copy.

```sql
SELECT id, name, amount FROM customers WHERE country = 'DK';   -- on mysql_local
PRAGMA load_local = 'dk_customers';                            -- into sqlite_prod
PRAGMA load_local = 'dk_customers --conn sqlite_test';         -- into another sqlite connection
```

- Copies the **latest result set** (none, or an action query after it, is an error); prints
  `loaded N rows -> sqlite_prod:dk_customers`.
- The table is **always replaced** -- a throwaway copy, never a place for edits -- in one
  transaction with every value converted first, so a failed load leaves the old copy untouched.
- **Typing = the `load_table` rule:** every column is `TEXT` (a `DECIMAL` `99.50` stays exactly
  `'99.50'`; timestamps are ISO text) unless the source connection's field definitions list
  `(table, field)` --
  then `int`, `float`, `date`, `datetime`, plus `sql_column_name` renames. NULL stays NULL; a blank
  string in a typed numeric/date column becomes NULL; an unconvertible value is an error naming the
  column; `9999-12-31` survives. A table's own row naming a column that isn't in the result is an
  error. **Field names are matched exactly as the source returns them** -- DB2 returns UPPERCASE.
- The target must be a **sqlite** connection and not the source's own database. Duplicate result
  column names (`SELECT a, a`) are an error -- alias them. Table name: letters, digits, `_`.
- Works from every driver (a sqlite source too, e.g. prod -> test) and from `sql_ui`.

## Loading data -- `load_table.py`

```
python3 load_table.py <infile> <db> <table> [--sheet NAME]
        [--encoding ENC] [--delimiter CHAR] [--decimal CHAR] (--env prod|test | --config PATH)
```

`.csv` (header row) or `.xlsx`; the table is dropped and recreated each load; csv is read in
chunks and committed once. CSV options: `--encoding` (default `utf-8-sig`; a wrong one is an
error, never garbled text), `--delimiter` (default `;`), `--decimal` (default `,`, float columns
only; a `.` is still accepted unless you pass `--decimal .`).

**Typing:** every column is TEXT -- no inference, no NaN trap -- unless
the field definitions (`table;field;type;sql_column_name`) list it. The command line uses
`field_definitions.csv` next to `load_table.py`; under `run_sql.py` see *Typing per connection*
and `--config-dir`. Types: `int`/`integer`, `float`, `date`, `datetime`/`timestamp`, `str`
(explicit no-op); `sql_column_name` stores the column under another name. A row with a **blank
table** (`;my_key;int;`) is a default for that field name in every table that has it; a row naming
the table wins outright (type *and* rename, not merged), e.g. `t;my_key;str;` opts one table out
of the default. A table's own row naming a column missing from the data is an error; a default's
missing column is ignored.

`TableLoader` (class in `load_table.py`) does the work against an open connection; the CLI is a
thin wrapper, and `run_sql.py` builds **one** per run for all `load_table` / `load_local`
directives, so `field_definitions.csv` is read once.

`load.sh --env prod|test` loads `a_cust`, `c_cust`, `d_cust` from `envs/<env>/input` into the
`download` db. `load_test.sh` first builds a referentially consistent test subset
(`num_test_entries` from `envs/prod/config.json`, plus the keys in `usual_suspects.csv`, plus
orphan rows) into `envs/test/input`, then runs `load.sh --env test`.

## Browser UI -- `sql_ui.py`

```
python3 sql_ui.py [--conn sqlite_test] [--port 8765] [--scripts-dir sql] [--timeout 600]
                  [--connections PATH] [--config-dir DIR]
```

Stdlib only; binds to 127.0.0.1 with no login (the SQL has full database access -- never expose
the port); one run at a time; a run over `--timeout` is killed and reported `exit -1` / `TIMEOUT`.
Scripts are the real `*.sql` files under `sql/` and its subfolders (collapsible tree), so
relative paths behave as on the command line.

- **Tabs:** several scripts open at once, `+` for an untitled one, `×` closes, unsaved text is
  marked `*` and kept per tab, with its last output.
- **Connection dropdown** (all of `connections.json`, shared by every tab; Run stays disabled until
  one is chosen). A driver with a login pops up a user id / password dialog once per session; a
  failed connect shows why and asks again.
- **Run** saves, then runs `run_sql.py <script> --conn <name>` and shows output and exit code.
- **Run & table** runs it with a temporary `PRAGMA export` (hidden temp copy -- the saved script is
  unchanged) and shows the last result set as a table (first 1000 rows + count; needs a script that
  ends in a query). **Export CSV / Excel** save the rows shown (CSV like `PRAGMA export`; in the
  Excel file plain numbers up to 15 digits are numbers, everything else stays text).
- **Run selected & table** (enabled while non-blank text is selected) does the same for just the
  selection, as a temporary script. It **never writes your script** -- unsaved edits stay unsaved --
  and works in an untitled tab. Select whole statements (a selected `SELECT` runs without the
  `USE db;` above it); the selection is kept after the run.
- **Right-click file commands:** script -> Copy... (suggests `name_copy.sql`; `folder/name.sql`
  copies elsewhere; copies the version on disk), Rename... (pre-filled with the full path, so it
  can move), Delete; folder -> Rename..., Delete (empty folders only). Nothing is overwritten,
  commands are refused during a run, open tabs follow a rename, and deleting a script whose tab
  has unsaved edits leaves an untitled tab with the text.
- **Keyboard:** `Ctrl+S` / `Cmd+S` saves the script (not the web page; an untitled tab asks for a
  name). Sidebar rows are focusable (Tab / click): `F2` renames, `Delete` deletes (after a
  confirmation). `Delete` never acts inside the editor or an input; `F2` also works from the editor.
- Browser tests need `python3 -m playwright install chromium` (skipped if absent). Original build
  spec: `briefs/sql_ui.md` (superseded in part -- this section is current).

## UDFs -- your own SQL functions (sqlite only)

sqlite has no stored functions; a Python function registered on the *connection* is the nearest
thing, and since that isn't saved in the `.db`, `run_sql.py` registers them on every run.
(`create_sp.py` is the original hand-written demo.) A UDF returning a `dict`/`list` is stored as
JSON text -- read it with `json_extract(f(x), '$.field')`; NULL in should give NULL out.

**Always-on:** `udf_definitions.csv`, one row per function:

```
sql_name;module;python_name;num_args;deterministic;path
my_upper;run_sql_udf;my_upper;1;1;
```

`module` = import name (no `.py`), `python_name` = function in it, `num_args` = count told to
sqlite (`-1` = any), `deterministic` = 1 if same input gives same output, `path` = optional extra
directory to import from (`~` allowed). Example: `SELECT my_upper(name) FROM a_cust;`

**AnaCredit postal codes** (`anacredit_postal_code.py`, rules in `postal_code_formats.csv`, the
Bundesbank handbook v22 s4.5 regexes):
`anacredit_postal_valid(code, country)` -> 1 if it fully matches the country's regex (or the
country has no rule), else 0; `anacredit_postal_verbosed(code, country)` -> the code with noise
removed and the separator restored (`'12345','SE'` -> `'123 45'`, `'12345','PL'` -> `'12-345'`), NULL
if it can't be made valid. NULL in -> NULL. The CSV follows the handbook verbatim, which differs from
`AnaCredit/codelists/postal_code_formats.json` for JE, KZ and MT; CZ is made Python-valid.

**Per script:** `PRAGMA udf_extra = 'udf_extra.csv';` (same format, path relative to the `.sql`
file; pre-scanned, so its position doesn't matter).

**Code from another directory tree** (`samples/udf_company.py` + `samples/udf_extra.csv`): a row
`validate_COMPANY_ID;udf_company;validate_company_id;2;1;~/containers/snippets` plus a small wrapper
module. `register_udfs()` puts the csv's own directory on `sys.path` (so the wrapper imports), then
each row's `path` *before* importing -- so the wrapper's `import company_identifiers` resolves.
Use a wrapper because `create_function` needs a plain function (a class method needs an instance,
built once at import) and it is where you shape the result. Gotchas: `sys.path` is process-wide
and appended, so give wrappers distinctive names; a wrong path/module/function fails at
registration naming the csv and SQL function; `udf_extra` paths are relative to the `.sql`, `path`
values are used as written.

## Examples

```
python3 run_sql.py samples/udf_example.sql --db udf_demo --config samples/config.json
python3 load_table.py samples/table_1.csv include_demo table_1 --config samples/config.json
python3 run_sql.py samples/include_mother.sql --db include_demo --config samples/config.json
python3 run_sql.py samples/load_table_pragma_example.sql --db load_table_demo --config samples/config.json
python3 run_sql.py samples/default_field_and_print_example.sql --db defaults_demo --config samples/config.json
```

UDFs incl. JSON extraction; `include` (pulls in a view, exports a filtered result); `load_table`
as a PRAGMA; a default-typed field (`my_key`) plus `PRAGMA print`.

**Per driver** (`sql/`, pick the matching connection in `sql_ui`): `sqlite_test/` (hello, create
and query, join), `mysql_test/` (the same, against the local container, in database `per_test`),
`db2_test/01_hello.sql`. **load_local round trips:**

| Step 1 (download) | Step 2 (look at the copy) |
|---|---|
| `mysql_test/04_load_local.sql` (typed demo -> `sqlite_test`) | `sqlite_test/04_query_downloaded_copy.sql` (shows the column types) |
| `mysql_test/06_one_record_to_prod.sql` (one record -> `sqlite_prod`) | `sqlite_test/05_query_one_record_from_prod.sql` on `sqlite_prod` |
| `mysql_test/05_load_local_default_prod.sql` (default target, two loads) | |
| `db2_test/02_load_local.sql` (DB2 -> `sqlite_test`) | `SELECT * FROM db2_hello` on `sqlite_test` |

## Tests

`python3 -m pytest` runs all 507 in `tests/` (~5 min; one file: `python3 -m pytest tests/test_x.py`).
None needs the MySQL / DB2 servers -- drivers are tested against stand-ins and a dead port.

| Area | Files |
|---|---|
| Drivers, connections, login | `test_db_drivers`, `test_db_db2` (stand-in `ibm_db_dbi`), `test_credentials`, `test_connections`, `test_connection_config` (`app_config.json`, per-connection typing), `test_run_sql_conn`, `test_config_loader` (`envs/` layout) |
| `run_sql.py` and its PRAGMAs | `test_run_sql_include`, `_load_table`, `_print`, `_show_result`, `_script_var`, `_export_sheets`, `_comment_only`, `_split`, `_int_nulls` (no `.0`), `_udf`, `_fail_if_rows` (exit 4, rollback, eject csv), `_config_dir` (all three files, no fallback, typing differs per dir) |
| Loading | `test_load_table` (CLI flags), `test_table_loader` (class, caching, default-row rules), `test_load_local` |
| `load_counterparties.py` | `test_load_counterparties` (per dataset: newest wins, changing attributes, first/last period, abort cases) |
| `sql_ui` | `test_sql_ui` (API incl. `fail_if_rows` warning table, browser, Ctrl+S), `test_sql_ui_conn` (connections, login flow), `test_sql_ui_files` (Copy/Rename/Delete, F2/Delete), `test_sql_ui_selection` (Run selected) |
| UDFs | `test_anacredit_postal_code`, `test_run_sql_udf` |

## Status

- **DB2 is untested against a real server** (stand-in tests only). To verify on a machine that has
  one: `pip install ibm_db`, edit `db2_local` in `connections.json`, run `sql/db2_test/01_hello.sql`,
  then `02_load_local.sql`. A failure comes back as one line (exit 3) -- send it to fix the driver.
- Known cosmetic: a datetime column containing NULL prints `NaT` in the console output.

