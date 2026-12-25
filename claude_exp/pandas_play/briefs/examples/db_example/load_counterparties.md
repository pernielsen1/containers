# load_counterparties -- brief

## Prerequisites

- Three subdirectories, each with csv files of the same pattern:

| Directory | Files |
|---|---|
| `counterparties/` | `counterparties_YYYYMMDD<anything>.csv` |
| `validations/` | `validations_YYYYMMDD<anything>.csv` |
| `instruments/` | `instruments_YYYYMMDD<anything>.csv` |

- Alphabetic order of the name (without `.csv`) is the age: later sorts newer.
- Project csv convention: `;` separated, `utf-8-sig`, header row.
- Only the key columns are mandatory. The attributes may change over time: files may add, drop or
  reorder them.

| Field | Meaning |
|---|---|
| `period` | mandatory, numeric, `YYYYMM` |
| `cp_id` | mandatory, part of the key |
| `instrument_id` | `instruments` only: mandatory, part of the key |
| any other | optional attributes of a key, stored as text |

| Dataset | Key |
|---|---|
| `counterparties`, `validations` | `period`, `cp_id` |
| `instruments` | `period`, `cp_id`, `instrument_id` |

## Objective

One script loads all three datasets with `load_table` (`TableLoader`), with the same rules for each
(shared code, no copy per dataset). For each `<dataset>` it builds:

1. **`<dataset>_all`** -- one row per key: the key columns and every attribute
   found in any of its files. Where the combination is in several files, the newest name wins.
2. **`<dataset>_first_last`** -- an SQL view on `<dataset>_all`, one row per key without `period`: `cp_id` (`instruments`:
   `cp_id, instrument_id`), `first_period, last_period` (lowest and highest period it is found in).

## Decisions

- **Relevant file:** it contributes at least one key that no newer file has.
  A file fully covered by newer files is skipped and logged.
- **The newest row replaces the whole older row:** an attribute it lacks is NULL, not carried over.
  Attribute names are matched ignoring case; the newest spelling is used.
- **Override by key only:** an older row stays when a newer file lacks that
  combination. This is valid, not an error.
- **Gaps are valid:** a `cp_id` may be missing in a period and reappear later; `first_period` and
  `last_period` are simply the lowest and highest.
- **Filename:** `<dataset>_YYYYMMDD<anything>.csv` with a valid date; any other name in the
  dataset's directory aborts the run.
- **Incorrect files:** abort the run; never skip. One bad file stops all three datasets.
- **Full rebuild** from all files on every run; a failed run leaves the previous tables untouched.

## File checks

A file is incorrect, and the run aborts, if:

- the header lacks a key column of the dataset, or has a duplicate, empty or quoted column name
- `period` is not a valid `YYYYMM` (month 01-12)
- `cp_id` (or `instrument_id`) is empty
- the same key appears twice in the file
- it has no data rows
- a data row does not have as many fields as the header, or the file is not utf-8

Empty attribute values are allowed; all attributes are stored as text.

## Output

Three tables and three views in `counterparties.db`, in the `db_storage_dir` picked by `--env test|prod` (or
`--config`), as for `load_table.py`. No csv export. Query with `--conn counterparties_test`.

## Form

`python3 load_counterparties.py --env test|prod [--data-dir DIR]` (`DIR` holds the three
directories; default: next to the script)

- Every file is checked, including ones that turn out not to be relevant.
- A missing dataset directory, or one with no files, aborts the run.
- `TableLoader.load` commits by itself, so load into a staging database and replace the tables and views
  in one transaction only when everything has passed.
- Tests (pytest) are written before the code; a few sample files per directory.
