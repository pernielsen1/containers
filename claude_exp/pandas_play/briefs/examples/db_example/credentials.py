"""User id / password for drivers that need them, asked at most once per
session per connection and never written to disk.

Lookup order: env vars SQL_USER_<CONN> / SQL_PASSWORD_<CONN> (connection
name upper-cased, non-alphanumerics -> '_'), else a prompt (password
hidden via getpass). A long-lived process (sql_ui.py) keeps one
SessionCredentials; the CLI exports the env vars to remember across runs."""
import getpass
import os
import re
from dataclasses import dataclass, field


@dataclass
class Credentials:
    user: str
    password: str = field(repr=False)


def _env_suffix(conn_name):
    return re.sub(r"[^A-Za-z0-9]", "_", conn_name).upper()


def env_var_names(conn_name):
    """(user_var, password_var) the CLI reads -- and sql_ui sets for its subprocess."""
    suffix = _env_suffix(conn_name)
    return f"SQL_USER_{suffix}", f"SQL_PASSWORD_{suffix}"


class SessionCredentials:
    def __init__(self, environ=None, ask_user=None, ask_password=None):
        self.environ = os.environ if environ is None else environ
        self.ask_user = ask_user or (lambda label: input(label))
        self.ask_password = ask_password or (lambda label: getpass.getpass(label))
        self._cache = {}

    def get(self, conn_name):
        if conn_name not in self._cache:
            suffix = _env_suffix(conn_name)
            user = self.environ.get(f"SQL_USER_{suffix}")
            password = self.environ.get(f"SQL_PASSWORD_{suffix}")
            if user is None:
                user = self.ask_user(f"User id for {conn_name}: ")
            if password is None:
                password = self.ask_password(f"Password for {user}@{conn_name}: ")
            self._cache[conn_name] = Credentials(user, password)
        return self._cache[conn_name]

    def forget(self, conn_name):
        self._cache.pop(conn_name, None)
