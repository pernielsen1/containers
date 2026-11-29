"""connections.json: one entry per named connection, each with a
"driver" key plus that driver's own details (never passwords), and
optionally "field_definitions": the typing file for that connection.
app_config.json (optional, next to the code) may say where connections.json
is. A relative path in either file resolves against that file's own folder.
The legacy --env/--db/--config flags map onto a sqlite connection."""
import json
from pathlib import Path

DEFAULT_CONNECTIONS = Path(__file__).resolve().parent / "connections.json"
APP_CONFIG = Path(__file__).resolve().parent / "app_config.json"
DEFAULT_LOCAL_CONNECTION = "sqlite_prod"   # where PRAGMA load_local puts its copy unless --conn says otherwise


def load_connection(name, path=DEFAULT_CONNECTIONS):
    connections = json.loads(Path(path).read_text(encoding="utf-8"))
    if name not in connections:
        raise SystemExit(f"unknown connection '{name}' -- known: {', '.join(sorted(connections))}")
    cfg = connections[name]
    if "driver" not in cfg:
        raise SystemExit(f"connection '{name}' has no 'driver' key")
    return cfg


def _configured_file(value, containing_file, label):
    """The existing file a path setting points at; label names the setting in errors."""
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"{label} must be a file path, not {value!r}")
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(containing_file).resolve().parent / path
    if not path.is_file():
        raise SystemExit(f"{label}: file not found: {path}")
    return path


def connections_path(explicit=None, config_files=None, app_config=None):
    """Which connections.json to use: --connections, else --config-dir's
    (config_files, from resolve_config_dir), else app_config.json's, else the
    one next to the code. app_config.json is only read if it gets that far."""
    if explicit:
        return Path(explicit)
    if config_files:
        return config_files["connections.json"]
    app_config = Path(app_config or APP_CONFIG)
    if not app_config.exists():
        return DEFAULT_CONNECTIONS
    try:
        settings = json.loads(app_config.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        raise SystemExit(f"{app_config}: not valid json -- {e}")
    if not isinstance(settings, dict) or set(settings) - {"connections"}:
        raise SystemExit(f'{app_config}: expected {{"connections": "path"}} -- no other keys')
    if "connections" not in settings:
        return DEFAULT_CONNECTIONS
    return _configured_file(settings["connections"], app_config, f"{app_config}: 'connections'")


def field_definitions_for(name, cfg, path):
    """The "field_definitions" file of connection `name` (its entry `cfg`, read
    from the connections.json at `path`), or None if it doesn't set one."""
    if "field_definitions" not in cfg:
        return None
    return _configured_file(cfg["field_definitions"], path, f"connection '{name}': 'field_definitions'")


def legacy_connection(env, config, db):
    if config:
        return {"driver": "sqlite", "config": config, "db": db}
    return {"driver": "sqlite", "env": env, "db": db}


CONFIG_FILES = ("connections.json", "udf_definitions.csv", "field_definitions.csv")


def resolve_config_dir(config_dir):
    """--config-dir DIR: the three config files must ALL live in DIR -- no
    fallback to the code directory, a missing one is fatal. Returns
    {file name: Path}."""
    directory = Path(config_dir).expanduser()
    if not directory.is_dir():
        raise SystemExit(f"--config-dir: not a directory: {directory}")
    paths = {name: directory / name for name in CONFIG_FILES}
    missing = [name for name, path in paths.items() if not path.is_file()]
    if missing:
        raise SystemExit(f"--config-dir {directory}: missing {', '.join(missing)}")
    return paths
