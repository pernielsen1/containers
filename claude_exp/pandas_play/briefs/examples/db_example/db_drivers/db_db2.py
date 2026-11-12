"""IBM DB2 driver (ibm_db_dbi, from `pip install ibm_db`).

conn_cfg: host, database (required), port (default 50000), optional
security ("SSL"). User id / password come from the session credentials.

NOT yet verified against a real DB2 -- only against a stand-in module in
test_db_db2.py. First real run: use a SELECT from SYSIBM.SYSDUMMY1.
"""
from db_drivers.base import DbConnectionError, NetworkDbDriver, QueryResult


class Db2Driver(NetworkDbDriver):
    name = "db2"

    def __init__(self, conn_cfg, credentials=None):
        super().__init__(conn_cfg, credentials)
        self._conn = None

    @property
    def raw_connection(self):
        return self._conn

    def connect(self):
        cfg = self.conn_cfg
        if not cfg.get("database"):
            raise DbConnectionError("db2 connection needs a 'database' entry in connections.json")
        try:
            import ibm_db_dbi
        except ImportError:
            raise DbConnectionError("db2 driver needs the ibm_db package: pip install ibm_db")
        host, port = cfg.get("host", "localhost"), int(cfg.get("port", 50000))
        user, password = self.credentials.user, self.credentials.password
        dsn = (f"DATABASE={cfg['database']};HOSTNAME={host};PORT={port};PROTOCOL=TCPIP;"
               f"UID={user};PWD={password};")
        if cfg.get("security"):
            dsn += f"SECURITY={cfg['security']};"
        try:
            self._conn = ibm_db_dbi.connect(dsn)
            self._conn.set_autocommit(False)
        except ibm_db_dbi.Error as e:
            detail = " ".join(str(e).split()).replace(password, "***") if password else str(e)
            raise DbConnectionError(f"db2 connect to {host}:{port}/{cfg['database']} as '{user}' failed: {detail}")

    def execute(self, stmt):
        cursor = self._conn.cursor()
        try:
            cursor.execute(stmt)
            if cursor.description is None:
                return QueryResult(None, [], cursor.rowcount)
            return QueryResult([d[0] for d in cursor.description], list(cursor.fetchall()), cursor.rowcount)
        finally:
            cursor.close()

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()
