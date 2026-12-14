"""Demo login feature tests (credential helper + Streamlit AppTest flow)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

APP_PATH = Path(__file__).resolve().parent.parent / "streamlit_app.py"


def _set_input(at, key: str, value: str) -> None:
    for el in at.text_input:
        if getattr(el, "key", None) == key:
            el.set_value(value).run()
            return
    raise AssertionError(f"text_input with key={key!r} not found")


def _click_button(at, key: str) -> None:
    for el in at.button:
        if getattr(el, "key", None) == key:
            el.click().run()
            return
    raise AssertionError(f"button with key={key!r} not found")


def _login(at, username: str, password: str) -> None:
    _set_input(at, "login_username", username)
    _set_input(at, "login_password", password)
    _click_button(at, "login_button")


class TestCredentialsHelper(unittest.TestCase):
    def test_default_demo_credentials(self) -> None:
        from streamlit_app import _credentials_valid

        env = {k: v for k, v in os.environ.items() if not k.startswith("APP_LOGIN_")}
        with patch.dict(os.environ, env, clear=True):
            self.assertTrue(_credentials_valid("demo", "demo123"))
            self.assertTrue(_credentials_valid("Demo", "demo123"))
            self.assertFalse(_credentials_valid("demo", "wrong"))
            self.assertFalse(_credentials_valid("admin", "demo123"))
            self.assertFalse(_credentials_valid("", ""))

    def test_env_override_credentials(self) -> None:
        from streamlit_app import _credentials_valid

        with patch.dict(
            os.environ,
            {"APP_LOGIN_USERNAME": "alice", "APP_LOGIN_PASSWORD": "s3cret"},
        ):
            self.assertTrue(_credentials_valid("alice", "s3cret"))
            self.assertFalse(_credentials_valid("alice", "S3CRET"))
            self.assertFalse(_credentials_valid("demo", "demo123"))


class TestLoginAppFlow(unittest.TestCase):
    def _run_app(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(APP_PATH), default_timeout=20)
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        return at

    def test_login_page_blocks_app_until_authenticated(self) -> None:
        at = self._run_app()
        self.assertTrue(any("AI Text-to-SQL Copilot" in t.value for t in at.title))
        self.assertFalse(at.session_state.get("authenticated"))
        keys = [getattr(el, "key", None) for el in at.text_input]
        self.assertIn("login_username", keys)
        self.assertIn("login_password", keys)
        # Database sidebar is not rendered before login.
        self.assertEqual(len(at.sidebar.radio), 0)

    def test_wrong_credentials_show_error(self) -> None:
        at = self._run_app()
        _login(at, "demo", "wrong-password")
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertFalse(at.session_state.get("authenticated"))
        errors = " ".join(e.value for e in at.error)
        self.assertIn("Invalid username or password", errors)

    def test_autofill_button_fills_credentials_then_login_works(self) -> None:
        at = self._run_app()
        _click_button(at, "autofill_button")
        self.assertFalse(at.exception, msg=str(at.exception))
        values = {
            getattr(el, "key", None): el.value for el in at.text_input
        }
        self.assertEqual(values.get("login_username"), "demo")
        self.assertEqual(values.get("login_password"), "demo123")
        # Filled credentials can be submitted directly.
        _click_button(at, "login_button")
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertTrue(at.session_state.get("authenticated"))

    def test_correct_credentials_unlock_app_and_logout_returns(self) -> None:
        at = self._run_app()
        _login(at, "demo", "demo123")
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertTrue(at.session_state.get("authenticated"))
        self.assertEqual(at.session_state.get("auth_username"), "demo")
        headers = [h.value for h in at.sidebar.header]
        self.assertIn("Database Connection", headers)
        # Logout clears the session and returns to the login page.
        _click_button(at, "logout_button")
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertFalse(at.session_state.get("authenticated"))


if __name__ == "__main__":
    unittest.main()
