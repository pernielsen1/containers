"""Driver registry. Adding a database: subclass DbDriver (or
NetworkDbDriver if it needs a user id/password), then register it here
or from your own module with register_driver(name, cls)."""
from db_drivers.base import DbConnectionError, DbDriver, NetworkDbDriver, QueryResult  # noqa: F401
from db_drivers.db_db2 import Db2Driver
from db_drivers.db_mysql import MysqlDriver
from db_drivers.db_sqlite import SqliteDriver

DRIVERS = {}


def register_driver(name, cls):
    DRIVERS[name] = cls


def get_driver(name):
    if name not in DRIVERS:
        raise ValueError(f"unknown driver '{name}' -- known drivers: {', '.join(sorted(DRIVERS))}")
    return DRIVERS[name]


register_driver("sqlite", SqliteDriver)
register_driver("mysql", MysqlDriver)
register_driver("db2", Db2Driver)
