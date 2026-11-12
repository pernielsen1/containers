"""MySQL driver (pymysql). conn_cfg: host, port (default 3306), optional
database. User id / password come from the session credentials."""
from db_drivers.base import DbConnectionError, NetworkDbDriver, QueryResult


class MysqlDriver(NetworkDbDriver):
    name = "mysql"

    def __init__(self, conn_cfg, credentials=None):
        super().__init__(conn_cfg, credentials)
        self._conn = None

    @property
    def raw_connection(self):
        return self._conn

    def connect(self):
        import pymysql   # imported here so sqlite-only users don't need it
        cfg = self.conn_cfg
        host, port = cfg.get("host", "127.0.0.1"), int(cfg.get("port", 3306))
        try:
            self._conn = pymysql.connect(
                host=host, port=port, user=self.credentials.user,
                password=self.credentials.password, database=cfg.get("database"),
                autocommit=False)
        except pymysql.err.OperationalError as e:
            detail = e.args[1] if len(e.args) > 1 else e
            raise DbConnectionError(f"mysql connect to {host}:{port} as '{self.credentials.user}' failed: {detail}")

    def execute(self, stmt):
        with self._conn.cursor() as cursor:
            cursor.execute(stmt)
            if cursor.description is None:
                return QueryResult(None, [], cursor.rowcount)
            return QueryResult([d[0] for d in cursor.description], list(cursor.fetchall()), cursor.rowcount)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()
