"""The prod / test environments live under envs/<env>/ (config.json + input/).

Run:  python3 -m pytest tests/test_config_loader.py -v   (from db_example/)
"""
import json
import unittest
from pathlib import Path

from config_loader import config_path_for_env

HERE = Path(__file__).resolve().parent.parent   # the app folder (db_example/)


class EnvsLayout(unittest.TestCase):
    def test_env_config_resolves_under_envs(self):
        for env in ("prod", "test"):
            with self.subTest(env=env):
                path = config_path_for_env(env)
                self.assertEqual(path, HERE / "envs" / env / "config.json")
                self.assertTrue(path.is_file())
                self.assertIn("db_storage_dir", json.loads(path.read_text(encoding="utf-8")))

    def test_each_env_has_its_input_folder(self):
        for env in ("prod", "test"):
            self.assertTrue((HERE / "envs" / env / "input").is_dir(), env)

    def test_old_top_level_env_folders_are_gone(self):
        self.assertFalse((HERE / "prod").exists())
        self.assertFalse((HERE / "test").exists())


if __name__ == "__main__":
    unittest.main()
