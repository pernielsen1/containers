"""sqlite driver: the file lives in the config.json db_storage_dir.

conn_cfg is either {"driver":"sqlite","env":"prod|test","db":name} or
{"driver":"sqlite","config":path,"db":name} (config overrides env)."""
import sqlite3

from config_loader import config_path_for_env, db_storage_dir
from db_drivers.base import DbDriver, QueryResult


class SqliteDriver(DbDriver):
    name = "sqlite"
    supports_udf = True
    supports_load_table = True

    def __init__(self, conn_cfg, credentials=None):
        super().__init__(conn_cfg, credentials)
        self._conn = None

    @property
    def raw_connection(self):
        return self._conn

    def db_path(self):
        cfg = self.conn_cfg
        config_path = cfg.get("config") or config_path_for_env(cfg["env"])
        db = cfg.get("db", "download")
        return db_storage_dir(config_path) / (db if db.endswith(".db") else f"{db}.db")

    def connect(self):
        self._conn = sqlite3.connect(self.db_path())

    def execute(self, stmt):
        cursor = self._conn.execute(stmt)
        if cursor.description is None:
            return QueryResult(None, [], cursor.rowcount)
        return QueryResult([d[0] for d in cursor.description], cursor.fetchall(), cursor.rowcount)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()
