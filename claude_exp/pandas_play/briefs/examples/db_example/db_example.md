# db_example

A small toolkit for using SQLite as a local working store instead of a "csv database":
load csv/xlsx into typed tables, run SQL scripts against them, and extend SQL with Python
functions (UDFs). Everything is plain Python 3 + pandas -- no installs beyond that.

Run everything from this directory with `python3`.

## Layout

```
db_example/
  config_loader.py        reads db_storage_dir from a config.json
  connections.json        named connections: sqlite_prod, sqlite_test, mysql_local, db2_local
  connections.py          loads connections.json; maps the legacy --env/--db/--config to sqlite
  credentials.py          user id / password: env vars, else one hidden prompt per session
  db_drivers/             one file per database (see "Connections and database drivers")
    base.py               DbDriver / NetworkDbDriver contract, QueryResult, DbConnectionError
    db_sqlite.py          SqliteDriver (the only one with UDFs and PRAGMA load_table)
    db_mysql.py           MysqlDriver (pymysql)
    db_db2.py             Db2Driver (ibm_db_dbi) -- not yet verified against a real DB2
    __init__.py           driver registry: register_driver() / get_driver()
  load_table.py           csv/xlsx -> SQLite table
  run_sql.py              run a .sql script on any connection, display / export the last result set
  sql_ui.py / sql_ui.html simple browser UI for run_sql.py (scripts live in sql/)
  run_sql_udf.py          UDF loader + built-in UDFs (my_upper)
  udf_definitions.csv     the always-registered UDFs
  anacredit_postal_code.py  AnaCredit_PostalCode class (postal code format per country) + UDF wrappers
  postal_code_formats.csv country;rule;pattern -- 158 regexes from the Bundesbank handbook v22 s4.5
  create_sp.py            older demo: registering a function by hand (see "UDFs" below)
  field_definitions.csv   column typing for load_table.py
  load.sh / load_test.sh  load prod/test fixtures
  build_test_input.py     builds envs/test/input from envs/prod/input
  pytest.ini              pytest settings (tests live in tests/)
  tests/                  every test_*.py -- run with `python3 -m pytest` (see "Tests")
  envs/prod/  envs/test/  each has its own config.json and input/ directory
  sql/                    the scripts sql_ui shows; sample folders sqlite_test/, mysql_test/, db2_test/
  samples/                small self-contained examples (own config.json)
```

## Environments and config

`--env prod|test` selects `envs/<env>/config.json`; `--config PATH` overrides that with any
config.json (e.g. `samples/config.json`). The one field that matters is `db_storage_dir`:
where the `.db` files live. It is deliberately a local temp directory, **not** a synced
OneDrive folder -- a live SQLite file must not be synced. `{TEMP}` in the value is replaced
by the `TEMP` environment variable. `samples/sync.sh` copies the closed `.db` files into
`onedrive_sync_dir` as one-way at-rest snapshots.

These sqlite environments are what the `sqlite_prod` / `sqlite_test` connections point at
(next section).

## Connections and database drivers

`run_sql.py` is no longer tied to sqlite. Every run goes through a **driver**, chosen by a
named **connection** in `connections.json`:

```json
{
  "sqlite_prod": {"driver": "sqlite", "env": "prod", "db": "download"},
  "sqlite_test": {"driver": "sqlite", "env": "test", "db": "download"},
  "mysql_local": {"driver": "mysql", "host": "127.0.0.1", "port": 3306},
  "db2_local":   {"driver": "db2", "host": "localhost", "port": 50000, "database": "SAMPLE"}
}
```

An entry holds the connection's details and never a password. `python3 run_sql.py script.sql
--conn mysql_local` runs on that connection (`--connections PATH` to use another file). The
older `--env/--db/--config` flags still work -- they are turned into a sqlite connection --
but cannot be combined with `--conn`. Add as many sqlite entries as you like, e.g. a second
`.db` file: `{"driver": "sqlite", "env": "test", "db": "mydb"}`.

| Driver | Package | Notes |
|---|---|---|
| `sqlite` | stdlib | file in the env's `db_storage_dir`; the only driver with UDFs (`PRAGMA udf_extra`, `udf_definitions.csv`) and `PRAGMA load_table` |
| `mysql` | `pymysql` | `host`, `port` (3306), optional `database` (or `USE db;` in the script) |
| `db2` | `pip install ibm_db` | `host`, `port` (50000), `database` (required), optional `"security": "SSL"`. Verified only against a stand-in module so far -- first real run: `sql/db2_test/01_hello.sql` |

`PRAGMA print`, `export`, `include`, `show_result` and `script_var` are handled by `run_sql.py`
itself and work on every driver. `PRAGMA udf_extra` and `PRAGMA load_table` stop with a clear
message on a driver that doesn't support them.

### User id and password

A driver that needs a login (mysql, db2) gets it from `credentials.py`:

1. the environment variables `SQL_USER_<CONN>` and `SQL_PASSWORD_<CONN>` (connection name
   upper-cased, anything but letters/digits becomes `_`, e.g. `SQL_USER_MYSQL_LOCAL`), else
2. a prompt for the user id and a hidden prompt for the password.

Asked at most once per session and **never written to disk or put on a command line**. On the
command line a session is one `run_sql.py` run, so `export` the two variables in your shell if
you don't want to be asked every time. `sql_ui.py` is long-lived: it asks once in a dialog,
keeps the answer in the server's memory, and hands it to `run_sql.py` through environment
variables.

If the connect fails (wrong password, server down) `run_sql.py` prints one line -- the password
is masked -- and exits with code **3**; `sql_ui` then forgets the credentials and asks again.

### The local MySQL test container

`~/containers/claude_exp/company_id_ora/compose_mysql.yaml` (`mysql:8.0`, port 3306). To get a
`per` user:

```
cd ~/containers/claude_exp/company_id_ora
PN_MYSQL_USER=per PN_MYSQL_PASSWORD=password_per docker compose -f compose_mysql.yaml up -d
```

(the same value also becomes the root password -- fine for a local test container; wait for
"ready for connections" in `docker logs company_id_ora-mysql-1`). The Oracle XE container in the
same folder needs about 1.2 GB of free memory to create its database; it failed on the
2 GB WSL default, which is why MySQL is used here.

### Adding a driver

1. Create `db_drivers/db_<name>.py` with a subclass of `DbDriver` -- or `NetworkDbDriver` if it
   needs a user id/password; the prompt / env-var handling comes with it. Implement
   `connect()`, `execute(stmt)` (return a `QueryResult(columns, rows, rowcount)`; `columns` is
   `None` for an action query), `commit()` and `close()`. On a failed connect raise
   `DbConnectionError` with a message that does not contain the password.
2. Register it in `db_drivers/__init__.py`: `register_driver("<name>", <Class>)`.
3. Add a connection with `"driver": "<name>"` to `connections.json`.

Set `supports_udf` / `supports_load_table` only if the driver really has them. `db_db2.py` is
the shortest worked example.

## Loading data -- `load_table.py`

```
python3 load_table.py <infile> <db> <table> [--sheet NAME]
        [--encoding ENC] [--delimiter CHAR] [--decimal CHAR] (--env prod|test | --config PATH)
```

- `infile`: `.csv` (header row) or `.xlsx`.
- CSV format options (rejected for `.xlsx`):

| Option | Default | Notes |
|---|---|---|
| `--encoding` | `utf-8-sig` | reads plain utf-8 identically and strips the BOM Excel adds; use e.g. `latin-1` for old exports. A wrong encoding is an error, never garbled text |
| `--delimiter` | `;` | one character, `\t`, or a name from `DELIMITER_ALIASES` (`comma`, `semicolon`/`semi_colon`, `tab`, `pipe`, `space`) -- case-insensitive |
| `--decimal` | `,` | applies to `float` columns only. A `.` in the data is still accepted with the default; pass `--decimal .` to make `1,5` an error |

- The table is dropped and recreated on every load.
- **Every column is TEXT by default** -- no inference, so no NaN trap. Only columns listed in
  `field_definitions.csv` (`table;field;type;sql_column_name`) are converted. Types use
  pandas names: `int`/`integer`, `float`, `date`, `datetime`/`timestamp`, or `str` (an
  explicit no-op -- see defaults below). That file is always `load_table.py`'s own (next to
  it in this directory) -- not resolved relative to whatever script or `PRAGMA load_table`
  triggered the load.
- `sql_column_name` (optional) stores the column under another name.
- **A row with a blank `table`** (e.g. `;my_key;int;`) sets a *default* type/rename for any
  field with that name, across every table -- but only where the field actually shows up; a
  table whose csv has no `my_key` column is simply unaffected. A row naming a table
  explicitly (e.g. `table_with_str_my_key;my_key;str;`) wins outright for that field on that
  table, replacing the default's type *and* rename together (not merged column by column) --
  `str` is exactly for this, an explicit "stay plain text" that opts one table back out of an
  inherited default. Runnable version: `samples/default_field_and_print_example.sql`, using
  the `;my_key;int;` row already in this directory's `field_definitions.csv`.
- CSVs are read in chunks and committed once at the end.
- The load itself is `TableLoader.load(conn, infile, table, ...)` -- a class working against
  an already-open connection. `main()` is a thin CLI wrapper around it (resolve config, open
  a connection, call `.load()`). `run_sql.py`'s `PRAGMA load_table` (below) is the other
  caller: it builds **one `TableLoader` for the whole script run** and reuses it across every
  `PRAGMA load_table` in that script, so `field_definitions.csv` is read once and cached
  instead of re-read on every load.

`load.sh --env prod|test` loads `a_cust`, `c_cust`, `d_cust` into the `download` db.
`load_test.sh` first builds a referentially consistent subset of prod into `test/input`
(`num_test_entries` from `prod/config.json`, plus the keys in `usual_suspects.csv`, plus
orphan rows) and then loads it with `load.sh --env test`.

## Running SQL -- `run_sql.py`

```
python3 run_sql.py <script.sql> [--output out.csv] (--conn NAME [--connections PATH] | --env prod|test [--db download] | --config PATH [--db download])
```

- Runs every `;`-separated statement on the chosen connection (sqlite, mysql, db2, ... -- see
  above); comments are SQL's own `--`.
- An integer column that contains a NULL stays integer (`10`, blank, `30`) instead of becoming
  `10.0` -- in the console, csv, xlsx and the table view; big unsigned values stay exact. Real
  / decimal columns are unchanged.
- A script ending in a SELECT prints the result; `--output` writes it to `.csv`
  (`;` separator, utf-8-sig) or `.xlsx`. A script ending in an action query reports the
  rows affected. `PRAGMA show_result = 'off';` (below) silences both.
- A statement that's entirely a `--` comment (nothing left once comment/blank lines are
  stripped) is skipped rather than run -- so commenting out the last real line of a script
  doesn't erase the result that would otherwise have been shown/exported. This applies
  anywhere in the script, not just the last statement.
- **Script directives** are written as `PRAGMA name = 'value';`. run_sql.py intercepts them;
  a plain `sqlite3` client silently ignores unknown pragmas, so every script stays valid SQL.

| Directive | Effect |
|---|---|
| `PRAGMA export = 'file.csv';` | write the latest result set to `.csv`/`.xlsx` at that point in the script |
| `PRAGMA export = 'file.xlsx --sheet Name';` | same, but add `Name` as a sheet in that workbook instead of overwriting the file |
| `PRAGMA udf_extra = 'x.csv';` | register the UDFs listed in `x.csv` for this script only |
| `PRAGMA include = 'other.sql';` | splice that script's statements in at this point |
| `PRAGMA load_table = 'infile table ...';` | load a csv/xlsx into a table, right here |
| `PRAGMA load_local = 'table [--conn NAME]';` | copy the latest result set -- from any connection -- into a table in a local sqlite database (default `sqlite_prod`), replacing it |
| `PRAGMA print = 'message';` | print `message` to the console, right here |
| `PRAGMA show_result = 'off';` | don't show the last result set at the end (top-level script only) |
| `PRAGMA script_var = 'name=value';` / `'name=$ENVVAR';` | define a variable; later use `${name}` in PRAGMA directives only (`export` path, `print`, `load_table`...) -- never expanded in plain SQL. `$ENVVAR` takes the environment variable's value, e.g. `'out=$HOME'` then `PRAGMA export = '${out}/res.csv';`. A value may itself use earlier variables: `'outfile=${out}/res.csv'` |

Directives may be preceded by `--` comment lines. A script is split into statements on `;`,
but only a `;` outside a `--` comment, a `/* */` comment, a `'string'` and a `"quoted name"`
ends a statement, so comments and quoted text may contain `;` freely.

### Reusing a script: `PRAGMA include`

```sql
-- formatting.sql: shared setup, no PRAGMA export of its own
CREATE VIEW IF NOT EXISTS my_view AS
SELECT key, my_upper(desc) AS desc_upper, a_number
FROM table_1;
```

```sql
-- mother.sql: reuses the view above, decides its own filter and export
PRAGMA include = 'formatting.sql';

SELECT * FROM my_view WHERE a_number > 15;
PRAGMA export = 'out.csv';
```

Runnable version: `samples/include_formatting.sql` + `samples/include_mother.sql` (see
**Examples** below).

- Included statements are spliced in **in place**, in order -- statements after the include
  in the mother script see whatever the included script created (tables, views), and a
  `PRAGMA export`/`udf_extra`/another `include` inside the included script still runs
  exactly where it's written.
- **Recursive**: an included script can itself include another. Two scripts including the
  same shared script (a "diamond") is fine; a script including itself, directly or through
  a chain, is rejected with an error naming the cycle instead of hanging.
- **Path resolution -- relative to the file that contains the directive**, not the
  top-level script you passed on the command line. This applies to `udf_extra` too (not
  just `include`): if `formatting.sql` has its own `PRAGMA udf_extra = 'x.csv';`, `x.csv`
  is looked up next to `formatting.sql`, regardless of which mother script included it or
  how deep the include chain is. That's what makes a shared script relocatable -- move
  `formatting.sql` (and its `x.csv`) anywhere and its own relative paths still resolve,
  without touching whichever mother script includes it. (`PRAGMA export` paths are
  unaffected by any of this -- they're resolved the way they always were, against the
  current working directory.)
- A missing include file, or a cycle, is reported before any SQL statement runs.

### Loading a table mid-script: `PRAGMA load_table`

```sql
PRAGMA load_table = 'table_1.csv table_1';

SELECT * FROM table_1;
```

The quoted value is `load_table.py`'s own CLI arguments, minus the ones that pick a
database -- `--db`/`--env`/`--config` don't apply, the connection is already open -- so the
same flags work the same way:

```sql
PRAGMA load_table = 'big.csv entries --delimiter comma --decimal .';
PRAGMA load_table = '"prod/input/a file.xlsx" a_cust --sheet Sheet2';
```

Runnable version: `samples/load_table_pragma_example.sql`.

- The value is split the way a shell would (quoting for a path with spaces works, as in the
  second example above), then parsed with the same flag names as the command line.
- `infile` is resolved relative to the file the `PRAGMA` is written in -- the same rule as
  `include`/`udf_extra`. `field_definitions.csv`, by contrast, is always `load_table.py`'s own
  and unaffected by where the `PRAGMA` lives (see **Loading data** above).
- Runs **in place**, like `export` -- not pre-scanned like `include`/`udf_extra` -- so a later
  statement in the script can query the table it just loaded. It isn't itself a query, so it
  doesn't touch the "last result set" that `--output`/`PRAGMA export` would write.
- A missing `infile` or a missing required argument (`table`) is reported before any further
  SQL runs, the same way a missing `include` file is.
- The `--delimiter comma`/`semi_colon`/`tab`/`pipe`/`space` aliases exist mainly for this
  PRAGMA: the names are easier to read than a bare `;` in a PRAGMA value (a `;` inside the quoted
  value no longer splits the statement). See `DELIMITER_ALIASES` in `load_table.py`.

### Copying a result into the local database: `PRAGMA load_local`

The usual "download" pattern: query a non-sqlite source (mysql, db2, ...), keep a local sqlite copy.

```sql
SELECT id, name, amount FROM customers WHERE country = 'DK';   -- on mysql_local, db2_local ...
PRAGMA load_local = 'dk_customers';                      -- into sqlite_prod (the default)
PRAGMA load_local = 'dk_customers --conn sqlite_test';   -- into another sqlite connection
```

- It copies the **latest result set**, like `PRAGMA export` -- no result set (or an action query
  after the SELECT) is an error. Prints `loaded N rows -> sqlite_prod:dk_customers`.
- The local table is **always replaced** (dropped, recreated, filled) -- it is a throwaway copy,
  never a place to keep edits. The replace is one transaction and every value is converted
  first, so a failed load leaves the previous copy untouched.
- **Typing is the `load_table` rule:** every column is `TEXT` (values in their text form: a
  `DECIMAL` `99.50` stays exactly `'99.50'`, a timestamp is `2026-11-12 14:03:00`) unless
  `field_definitions.csv` lists `(table, field)`; then `int`, `float`, `date`, `datetime`
  apply, and `sql_column_name` renames. A listed numeric/date column holding a blank string
  gets NULL; a value that can't be converted is an error naming the column. NULL always stays
  NULL, and dates like `9999-12-31` survive. As for `load_table`, a table's own row naming a
  column that isn't in the result is an error. **Field names are matched exactly as the source
  returns them** -- DB2 returns UPPERCASE names, so type them in upper case there.
- The target must be a **sqlite** connection and not the source's own database (use
  `CREATE TABLE ... AS SELECT` for that). Duplicate column names in the result (`SELECT a, a`)
  are an error -- alias them. The table name is letters, digits and `_` only.
- Works from every driver (the source can also be sqlite, e.g. prod -> test) and from
  `sql_ui`; the login dialog only concerns the source connection.
- Try it: `sql/mysql_test/04_load_local.sql` (typed demo into `sqlite_test`, then
  `sql/sqlite_test/04_query_downloaded_copy.sql` shows the copy and its column types),
  `06_one_record_to_prod.sql` (one record into `sqlite_prod`, then
  `sql/sqlite_test/05_query_one_record_from_prod.sql` on `sqlite_prod`),
  `05_load_local_default_prod.sql`, and `sql/db2_test/02_load_local.sql` for DB2.

### A console message: `PRAGMA print`

```sql
PRAGMA load_table = 'export_input.csv staging';
PRAGMA print = 'staging loaded -- now open it in Excel and confirm the totals, then re-run';
SELECT * FROM staging;
```

Prints the message right then, in place -- useful for a script that has a manual step in the
middle of it (open a file, sanity-check something) and wants to say so on the console at that
point rather than leaving it to a README. Like `load_table`, it isn't a query and doesn't
touch the last result set.

### One workbook, several sheets: `PRAGMA export ... --sheet`

```sql
SELECT * FROM daily_totals;
PRAGMA export = 'out/daily.xlsx --sheet Totals';

SELECT * FROM daily_detail;
PRAGMA export = 'out/daily.xlsx --sheet Detail';
```

`--sheet` is xlsx only (an error on `.csv`). A plain `PRAGMA export = 'file.xlsx';` (no
`--sheet`) still overwrites the whole file each time, exactly as before -- multi-sheet
behaviour only kicks in once a script names a sheet. Naming one instead appends that sheet to
the workbook already being built at that path, so several `PRAGMA export --sheet` calls in one
run -- including one written inside an included child script -- end up as sheets of one
workbook rather than each overwriting the last. The same path+sheet name twice in one run is
an error (a mistake to notice, not something to silently drop a sheet over).

### Silent in production: `PRAGMA show_result`

```sql
PRAGMA show_result = 'off';
PRAGMA load_table = 'daily.csv staging';
SELECT * FROM staging;
PRAGMA export = 'out/daily.csv';
```

By default the last result set is shown on the console when the script ends -- handy
interactively, noise in a production stream. `'off'` suppresses that (and the
`no result set (action query)` line); `'on'` is the default. Anywhere in the script -- it's
only acted on at the end. `PRAGMA print` messages, `PRAGMA export`'s `wrote N rows` line and
`--output` are all unaffected. Honoured **only in the top-level script**: inside an included
file it's ignored, so a shared include can't silently turn output off for every script using
it (and a script run standalone with `'off'` can still be included elsewhere). Any value
other than `on`/`off` is an error.

## Simple UI -- `sql_ui.py`

```
python3 sql_ui.py [--conn sqlite_test]      # then open http://127.0.0.1:8765/
```

A browser front end for `run_sql.py`, stdlib only (no new packages). Pick a script from the
list on the left; it opens in a **tab** (several scripts can be open at once, click a tab to
focus it, `×` closes it, `+` opens a new untitled one). The focused tab's text is edited in
the text box, and the buttons in the column on the right act on it: **Save**, **Save as...**,
**Run**, **Run & table**, plus the **connection** selector (shared by all tabs; Run stays
disabled until one is chosen). Each tab keeps its own unsaved text (marked `*`) and its last
output while you switch. An untitled tab must be given a name with Save as before it can be
saved or run. Scripts are real `*.sql` files in the `sql/` subdirectory and its subfolders
(`--scripts-dir` to change; shown as a collapsible indented tree, create folders yourself --
`Save as` accepts `folder/name.sql` for an existing folder), so relative paths for
`PRAGMA include`, `load_table` and `export` behave exactly as on the command line. Run saves
first, then runs `run_sql.py <script> --conn <name>` as a subprocess and shows its output and
exit code. **Run & table** runs the same script with a
`PRAGMA export` to a temporary csv appended (on a hidden temp copy -- your saved script is
unchanged) and shows the last result set as a table under the editor (first 1000 rows, with
a row count). It needs the script to end in a query; otherwise you get the usual
"no result set" error. Plain **Run** is unchanged -- use `PRAGMA export` for real files.
**Run selected & table** runs only the text you have selected in the script (enabled while
some non-blank text is selected and a connection is chosen): a hidden temporary script next
to the real one gets the selection plus the same temporary `PRAGMA export`, so the last result
set shows as the table. Your script is **never** written by it -- not even with unsaved edits
in the tab, which stay unsaved -- and it also works in an untitled tab. Select whole statements
(a selection that omits e.g. a `USE db;` runs without it); relative `PRAGMA include` paths
resolve next to the script as usual. The selection is kept after the run, so tweak and run again.
Above the table, **Export CSV...** / **Export Excel...** save the rows shown (so at most 1000)
to a file you choose: Chrome/Edge open the normal "save as" dialog; other browsers just
download it. The CSV uses the same format as `PRAGMA export` (`;` separated, UTF-8 with BOM);
in the Excel file plain numbers (up to 15 digits) become numbers and everything else (e.g. `007`, or text starting with `=`) stays text.

**Connections and login.** The dropdown lists every entry of `connections.json` (`--connections
PATH`; `--conn NAME` preselects one). The old env and db fields are gone -- those are now the
`sqlite_prod` / `sqlite_test` connections. For a driver that needs a login, the first run pops
up a user id / password dialog; the answer is kept **in the server's memory only** (never on
disk, never on a command line) and not asked again that session. A failed connect shows the
reason in a new dialog and asks again.

**File commands (right-click in the list).** On a script: **Copy...** (suggests `name_copy.sql`;
type `folder/name.sql` to copy elsewhere -- copies the version on disk), **Rename...**
(pre-filled with the full path, so `folder/name.sql` moves it), **Delete** (asks first). On a
folder: **Rename...** and **Delete** (only an empty folder). Nothing is ever overwritten
("already exists"), and the commands are refused while a script is running. Open tabs follow a
rename (unsaved edits stay in the tab); deleting a script whose tab has unsaved edits turns the
tab into an untitled one holding the text, a clean tab just closes.

**Keyboard.** **Ctrl+S** (Cmd+S) saves the open script instead of the browser's "save page"
(an untitled tab asks for a name). Sidebar rows can be reached with Tab / clicked; on the
focused row **F2** renames and **Delete** deletes (after the confirmation). Delete never acts
inside the editor or an input, so it can't eat your text; F2 also works from the editor and then
renames the open script.

- `--port` (default 8765), `--timeout` seconds (default 600; the run is killed and reported
  as `exit -1` / `TIMEOUT`).
- One run at a time. Binds to 127.0.0.1 only and has no login -- the SQL has full access to
  the database, so never expose the port.
- Sample scripts to try each driver: `sql/sqlite_test/`, `sql/mysql_test/`, `sql/db2_test/`
  (pick the matching connection; the `load_local` examples say which connection each step uses).
- Spec: `briefs/sql_ui.md`. Browser tests need `python3 -m playwright install chromium`
  (skipped if not installed).

## UDFs -- your own SQL functions

SQLite has no `CREATE FUNCTION`/stored procedures. The nearest thing is a Python function
registered on the *connection* with `conn.create_function(...)`. That registration is not
saved in the `.db` file, so it must be redone on every run -- which is what `run_sql.py`
now does automatically. (`create_sp.py` is the original hand-written demonstration of this,
including registering one name at several argument counts.)

### Always-on UDFs: `udf_definitions.csv`

```
sql_name;module;python_name;num_args;deterministic;path
my_upper;run_sql_udf;my_upper;1;1;
```

| Column | Meaning |
|---|---|
| `sql_name` | the name you call in SQL |
| `module` | Python module holding the function (import name, no `.py`) |
| `python_name` | function inside that module |
| `num_args` | argument count told to SQLite (`-1` = any) |
| `deterministic` | `1` if the same input always gives the same output |
| `path` | optional extra directory to import `module` from; `~` allowed |

Add a UDF by writing the function and adding a row. Example: `SELECT my_upper(name) FROM a_cust;`

**AnaCredit postal codes** (`anacredit_postal_code.py`, rules in `postal_code_formats.csv`):

| UDF | Returns |
|---|---|
| `anacredit_postal_valid(postal_code, country)` | 1 if the code fully matches the country's regex (or the country has no rule), else 0; NULL in -> NULL |
| `anacredit_postal_verbosed(postal_code, country)` | the code with noise removed and the separator restored (`'12345','SE'` -> `'123 45'`, `'12345','PL'` -> `'12-345'`, `'123 45','DE'` -> `'12345'`); NULL if it cannot be made valid |

Example: `SELECT * FROM a_cp WHERE anacredit_postal_valid(postal_code, country) = 0;`
`verbosed` tries the bare letters+digits, then one blank or `-` at each position -- one separator is
enough for every handbook format. The CSV follows the handbook verbatim, which differs from
`AnaCredit/codelists/postal_code_formats.json` for JE (blank required), KZ and MT (extra alternatives);
CZ is the handbook regex made Python-valid (`(\s)?{1}` is a regex error).

### Per-script UDFs: `PRAGMA udf_extra`

```sql
PRAGMA udf_extra = 'udf_extra.csv';   -- same csv format; path relative to THIS .sql script
SELECT validate_COMPANY_ID('12345674', 'DK');
```

The pragma is pre-scanned before any statement runs, so its position in the script doesn't matter.

### Functions that return dicts or lists

SQLite values are scalars only (text, number, NULL, blob). If a UDF returns a `dict` or
`list`, the loader stores it as **JSON text**. Read fields with SQLite's JSON functions:

```sql
SELECT json_extract(validate_COMPANY_ID(id, 'DK'), '$.validation_result') AS is_valid
FROM   customers;
```

NULL in should give NULL out -- guard for `None` in the function.

### Using code from another directory tree (the `path` trick)

Goal: call `company_identifiers.validate_COMPANY_ID` from `~/containers/snippets/`, a class
that lives outside this project, without copying it or installing it.

Three pieces work together (`samples/`):

```
udf_extra.csv:
sql_name;module;python_name;num_args;deterministic;path
validate_COMPANY_ID;udf_company;validate_company_id;2;1;~/containers/snippets
```

```python
# udf_company.py -- lives next to udf_extra.csv
from company_identifiers import company_identifiers     # resolved via the path column
_ci = company_identifiers()                              # built once, reused per row

def validate_company_id(s, country_code):
    if s is None or country_code is None:
        return None
    return _ci.validate_COMPANY_ID(s, country_code)      # dict -> JSON text by the loader
```

How it resolves, in the order `register_udfs()` does it:

1. The **csv's own directory** is put on `sys.path`, so `udf_company` (the small wrapper)
   is importable with no `path` value at all.
2. For each row, its **`path` value** (`~` expanded) is put on `sys.path` *before* the
   module is imported. `import udf_company` then runs, and *its* `import company_identifiers`
   succeeds because `~/containers/snippets` is now on the path. That's the trick: the `path`
   column doesn't have to name the wrapper's directory -- it makes the directory of
   whatever the wrapper imports visible.
3. `getattr(module, python_name)` fetches the function and `create_function` registers it.

Why a wrapper instead of pointing the csv straight at the class:

- `create_function` needs a plain function; `validate_COMPANY_ID` is an *instance method*,
  so an instance has to exist. The wrapper creates it once at import time rather than per row.
- The class returns a dict; the wrapper is where you shape the result (return the dict, a
  bool, or one field).

Gotchas:

- `sys.path` is **process-wide**: directories are *appended*, so anything already earlier
  on the path wins. Two directories containing the same module name will clash -- give
  wrapper modules distinctive names (`udf_company`, not `company`).
- The import runs at **registration time**, so a wrong path, module, or function name fails
  immediately with a message naming the csv and the SQL function, before any SQL runs.
- `PRAGMA udf_extra` paths are relative to the `.sql` script; `path` column values are used
  as written (absolute or `~`), not relative to anything.
- If the imported file itself imports its own siblings, they resolve too, because its
  directory is on `sys.path`.

## Examples

```
python3 run_sql.py samples/udf_example.sql --db udf_demo --config samples/config.json
```

prints `my_upper`, the raw JSON result of `validate_COMPANY_ID`, and its `validation_result`
extracted with `json_extract`.

```
python3 load_table.py samples/table_1.csv include_demo table_1 --config samples/config.json
python3 run_sql.py samples/include_mother.sql --db include_demo --config samples/config.json
```

loads `table_1`, then runs `include_mother.sql`, which pulls in `include_formatting.sql`'s
view and exports its own filtered result to `samples/include_mother_out.csv`.

```
python3 run_sql.py samples/load_table_pragma_example.sql --db load_table_demo --config samples/config.json
```

loads `table_1` via `PRAGMA load_table` (no separate `load_table.py` call needed) and prints it.

```
python3 run_sql.py samples/default_field_and_print_example.sql --db defaults_demo --config samples/config.json
```

loads `my_key_example.csv`, with `my_key` typed as `int` purely from the default row already
in `field_definitions.csv` (no row for this table at all), then prints a `PRAGMA print`
message before showing the result.

## Tests

```
python3 -m pytest                          # everything in tests/ (~4 minutes)
python3 -m pytest tests/test_sql_ui.py -v   # one file
```

All tests live in `tests/` (settings in `pytest.ini`). None of them needs the MySQL / DB2
servers: the drivers are tested against stand-ins and a dead port.

`test_run_sql_udf.py` covers CSV registration, `num_args`, the `path` column, dict-to-JSON,
error messages, the `company_identifiers` example (skipped if `~/containers/snippets` is
missing), and `run_sql.py` end to end including `PRAGMA udf_extra` position and comment
handling. `test_run_sql_include.py` covers splicing, statement ordering, nested/relative
path resolution, cycle detection, and export/udf_extra inside an included script.
`test_run_sql_load_table.py` covers `PRAGMA load_table` end to end, including the
`semi_colon` alias and use from inside an included script. `test_run_sql_print.py` covers
message ordering, comment handling, and that it doesn't disturb the last result set.
`test_run_sql_show_result.py` covers suppression of the result/action-query line, position
independence, print/export/`--output` still working, on/off case-insensitivity, rejecting
other values, and being ignored inside an include. `test_run_sql_comment_only.py` covers a
fully-commented-out statement being skipped rather than clearing the result set, both as the
last statement and mid-script, and the case where every statement is commented out.
`test_run_sql_export_sheets.py` covers `PRAGMA export ... --sheet`: plain export still
overwriting the whole file, two sheet names building one workbook (including one written from
an included child script), the same path+sheet twice being an error, and `--sheet` being
rejected on `.csv`.
`test_load_table.py` covers the CLI's `--encoding`/`--delimiter`/`--decimal`.
`test_table_loader.py` covers the `TableLoader` class directly: row counts, reload-drops-first,
the `field_definitions.csv` cache actually being read only once across multiple `.load()`
calls, the delimiter aliases, and the default-row precedence rules (a default applying, a
table-specific row overriding it outright, a default field absent from one table's csv being
silently ignored while a table's *own* row naming a missing column still errors).

Added with the connections work: `test_db_drivers.py` (the driver contract, registry, the sqlite
driver, mysql connect errors), `test_db_db2.py` (the DB2 driver against a stand-in
`ibm_db_dbi`: connection string, masked errors, result mapping), `test_credentials.py` (env vars,
prompt, once per session), `test_connections.py` (`connections.json`, legacy flags),
`test_run_sql_conn.py` (`--conn` end to end), `test_run_sql_int_nulls.py` (no `.0` on integer
columns with NULLs), `test_load_local.py` (`PRAGMA load_local`: the typing rules, NULLs, replace and all-or-nothing, name/duplicate/target errors, end to end sqlite to sqlite), `test_config_loader.py` (the `envs/` layout), `test_sql_ui_conn.py` (the
connection list and the credentials flow in `sql_ui`), `test_sql_ui_selection.py` (Run selected & table: the endpoint, that the script is never written, the button and the selection in the browser), `test_sql_ui_files.py` (Copy / Rename /
Delete endpoints and right-click menu, open-tab behaviour, F2 / Delete). `test_sql_ui.py` also
covers Ctrl+S.

# more input - using more than one DB driver
input which needs a plan - read and let's discuss.
The current run_sql.py contains everything in one file which has been very useful so far. 
Now it would be usefull to have multiple DB drivers - i.e. run_sql.py assumes sqlite 100 % and no user id passwords required.
My first thoughts are 
Isolate the sqlite specifics in own class db_sqlite.py as an own db driver class.
Implement a connections.json file which contains for each connection contain the "connection specific details" i.e. for sqlite we will have sqlite_prod and sqlite_test pointing to same database in environment prod and test still now password. 

Now let's assume I want to add "oracle" as a database where we need a userid and password. 
I'm sure we already have a container with Oracle - find it and lets add a user
"per" with password "password_per". 

So we need a way of me to enter a user id and password when doing a run_sql - and I don't want to enter the user and password more than one in the same session i.e. a prompt entering userid and password (hidden) which is remembered in the session.
Of course we will later want to implement this in sql_ui.py 

I will on another machine add a real DB2 and Oracle connection - so it needs to be simple for me to make a new driver - they should both be able to share the user id and password functionality.

# next step
1: looking good remove the db and env from sql_ui - now replaced by connections.
2: Make a simple hello script I can run when implementing the DB2 on another machine

# minor things 
## optimizing table
when an integer is read it is shown in table view with .0 appended (standard) python which is unconvinient when copying pasting - remove the .0 from the output from integers & unsigned integers.

## And obviously a little normal file explorer things
I the files to the left implement the usual file commands
Copy 
Rename
Delete

## and a challenge
I find my self (a keyboard guy) often pressing ctrl-s when I want to save the changes to the script but since I'm the browser it will obviously make a save of the current web page. 
can you intercept it and make it "save the script" instead ? 
If this change invokes a big, big impact on source code - then we need to discuss first.

# realize a usual pattern load_local pragma
Downloading from one connection to the local (sqlite) database
so what we need is the load_local pragma
meaning I have a result sheet from non sqlite (like mysql, oracle, db2) as result of latest result sheet.
the load_local will read this and store it in the sqlite local db - default here is the prod connection but shoud be a parameter possible to pass to the load_local pragma - make examples for me to test
  


  