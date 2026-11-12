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
