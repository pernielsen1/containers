# load_accounts -- brief

## Prerequisites

- Subdirectory `accounts/` with csv files `accounts_YYYYMMDD<anything>.csv`. Alphabetic order of
  the name (without `.csv`) is the age: later sorts newer.
- Project csv convention: `;` separated, `utf-8-sig`, header row.
- Only the key columns are mandatory. The attributes (`value1`, `value2`, ...) may change over
  time: files may add, drop or reorder them.

| Field | Meaning |
|---|---|
| `period` | mandatory, numeric, `YYYYMM` |
| `cp_id` | mandatory, the key |
| any other | optional attributes of a `cp_id` in a period, stored as text |

## Objective

Go through all files, load them into SQLite with `load_table` (`TableLoader`), decide whether each
file is relevant, and build:

1. **`accounts_all`** -- one row per (`cp_id`, `period`): `period, cp_id` and every attribute
   found in any file.
   Where the combination is in several files, the file with the newest name wins.
2. **`accounts_first_last`** -- one row per `cp_id`: `cp_id, first_period, last_period`
   (lowest and highest period in which the `cp_id` is found).

## Decisions

- **Relevant file:** it contributes at least one (`cp_id`, `period`) row that no newer file has.
  A file fully covered by newer files is skipped and logged.
- **The newest row replaces the whole older row:** an attribute it lacks is NULL, not carried over.
  Attribute names are matched ignoring case; the newest spelling is used.
- **Override by (`cp_id`, `period`) only:** an older row stays when a newer file lacks that
  combination. This is valid, not an error.
- **Gaps are valid:** a `cp_id` may be missing in a period and reappear later; `first_period` and
  `last_period` are simply the lowest and highest.
- **Filename:** `accounts_YYYYMMDD<anything>.csv` with a valid date; any other name in `accounts/` aborts the run.
- **Incorrect files:** abort the run; never skip.
- **Full rebuild** from all files on every run; a failed run leaves the previous tables untouched.

## File checks

A file is incorrect, and the run aborts, if:

- the header lacks `period` or `cp_id`, or has a duplicate, empty or quoted column name
- `period` is not a valid `YYYYMM` (month 01-12)
- `cp_id` is empty
- the same (`cp_id`, `period`) appears twice in the file
- it has no data rows
- a data row does not have as many fields as the header, or the file is not utf-8

Empty attribute values are allowed; all attributes are stored as text.

## Output

`accounts_all` and `accounts_first_last` in `accounts.db`, in the `db_storage_dir` picked by
`--env test|prod` (or `--config`), as for `load_table.py`. No csv export.

## Form

`python3 load_accounts.py --env test|prod [--accounts-dir accounts]`

- Every file is checked, including ones that turn out not to be relevant.
- A missing `accounts/` directory, or one with no files, aborts the run.
- `TableLoader.load` commits by itself, so load into a staging database and replace the two tables
  in one transaction only when everything has passed.
- Tests (pytest) are written before the code; add a few sample files in `accounts/`.
