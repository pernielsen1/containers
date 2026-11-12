"""Tests for credentials.py: env vars first, then a hidden prompt, asked at
most once per connection per session; nothing is ever written to disk.

Run:  python3 -m pytest tests/test_credentials.py -v   (from db_example/)
"""
import unittest

from credentials import Credentials, SessionCredentials


class CredentialsCase(unittest.TestCase):
    def make(self, environ=None, answers=None):
        self.prompts = []
        answers = list(answers or [])

        def ask_user(label):
            self.prompts.append(label)
            return answers.pop(0)

        def ask_password(label):
            self.prompts.append(label)
            return answers.pop(0)

        return SessionCredentials(environ=environ or {}, ask_user=ask_user, ask_password=ask_password)

    def test_env_vars_used_without_prompt(self):
        sc = self.make({"SQL_USER_MYSQL_LOCAL": "per", "SQL_PASSWORD_MYSQL_LOCAL": "pw"})
        cred = sc.get("mysql_local")
        self.assertEqual((cred.user, cred.password), ("per", "pw"))
        self.assertEqual(self.prompts, [])

    def test_prompt_when_no_env(self):
        sc = self.make(answers=["per", "pw"])
        cred = sc.get("mysql_local")
        self.assertEqual((cred.user, cred.password), ("per", "pw"))
        self.assertEqual(len(self.prompts), 2)

    def test_prompted_only_once_per_session(self):
        sc = self.make(answers=["per", "pw"])
        first = sc.get("mysql_local")
        second = sc.get("mysql_local")
        self.assertIs(first, second)
        self.assertEqual(len(self.prompts), 2)

    def test_each_connection_has_its_own_credentials(self):
        sc = self.make(answers=["a", "1", "b", "2"])
        self.assertEqual(sc.get("one").user, "a")
        self.assertEqual(sc.get("two").user, "b")

    def test_user_from_env_password_prompted(self):
        sc = self.make({"SQL_USER_X": "per"}, answers=["pw"])
        cred = sc.get("x")
        self.assertEqual((cred.user, cred.password), ("per", "pw"))
        self.assertEqual(len(self.prompts), 1)

    def test_connection_name_is_normalised_for_env_lookup(self):
        sc = self.make({"SQL_USER_MY_CONN": "u", "SQL_PASSWORD_MY_CONN": "p"})
        self.assertEqual(sc.get("my-conn").user, "u")

    def test_forget_makes_it_prompt_again(self):
        sc = self.make(answers=["a", "1", "b", "2"])
        sc.get("x")
        sc.forget("x")
        self.assertEqual(sc.get("x").user, "b")

    def test_password_not_in_repr(self):
        self.assertNotIn("secret", repr(Credentials("per", "secret")))


if __name__ == "__main__":
    unittest.main()
