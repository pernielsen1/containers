"""Load db_storage_dir from a config.json (creates the directory if it
doesn't exist yet). No default config.json lives here anymore -- every
caller resolves a path first, either via config_path_for_env (prod,
test -- envs/<env>/config.json; samples -- samples/config.json) or an
explicit path of their own."""
import os
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def config_path_for_env(env):
    return HERE / "envs" / env / "config.json"


def db_storage_dir(config_path):
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    template_values = {
        'TEMP' : os.environ.get('TEMP')
    }
    storage_path = config["db_storage_dir"].format(**template_values)
    storage_path = Path(storage_path).expanduser()

#    storage_path = Path(config["db_storage_dir"]).expanduser()
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path
