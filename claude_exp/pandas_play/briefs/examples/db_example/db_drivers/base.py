"""Driver contract for run_sql.py. A new database = one subclass, four
methods (connect, execute, commit, close), one register_driver() line.

NetworkDbDriver is the base for drivers that need a user id and password
(mysql, oracle, db2): it sets needs_credentials, and run_sql.py then
fetches the credentials (env vars, else one hidden prompt per session)
and hands them to the constructor -- the driver itself never prompts.
"""
from dataclasses import dataclass


EXIT_ROWS_FOUND = 4       # run_sql.py exit code when PRAGMA fail_if_rows finds rows (sql_ui shows them as a warning)
EXIT_CONNECT_FAILED = 3   # run_sql.py exit code when connect() fails (sql_ui forgets the credentials)


class DbConnectionError(Exception):
    """connect() failed (bad password, server down, ...). The message is
    safe to show: drivers must not put the password in it."""


@dataclass
class QueryResult:
    columns: list | None      # None for an action query (no result set)
    rows: list                # [] when columns is None
    rowcount: int = -1        # rows affected; -1 for DDL / unknown


class DbDriver:
    name = "base"
    needs_credentials = False
    supports_udf = False          # python UDFs via udf_definitions.csv
    supports_load_table = False   # PRAGMA load_table

    def __init__(self, conn_cfg, credentials=None):
        self.conn_cfg = conn_cfg
        self.credentials = credentials

    @property
    def raw_connection(self):
        """The underlying DB-API connection, for the sqlite-only helpers
        (register_udfs, TableLoader)."""
        raise NotImplementedError

    def connect(self):
        raise NotImplementedError

    def execute(self, stmt):
        """Run one statement, return a QueryResult."""
        raise NotImplementedError

    def commit(self):
        raise NotImplementedError

    def close(self):
        raise NotImplementedError


class NetworkDbDriver(DbDriver):
    needs_credentials = True
