"""connections.json: one entry per named connection, each with a
"driver" key plus that driver's own details (never passwords).
The legacy --env/--db/--config flags map onto a sqlite connection."""
import json
from pathlib import Path

DEFAULT_CONNECTIONS = Path(__file__).resolve().parent / "connections.json"
DEFAULT_LOCAL_CONNECTION = "sqlite_prod"   # where PRAGMA load_local puts its copy unless --conn says otherwise


def load_connection(name, path=DEFAULT_CONNECTIONS):
    connections = json.loads(Path(path).read_text(encoding="utf-8"))
    if name not in connections:
        raise SystemExit(f"unknown connection '{name}' -- known: {', '.join(sorted(connections))}")
    cfg = connections[name]
    if "driver" not in cfg:
        raise SystemExit(f"connection '{name}' has no 'driver' key")
    return cfg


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
