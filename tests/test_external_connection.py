"""Tests for External/Remote PostgreSQL connection support and switching."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from dotenv import load_dotenv
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine
from sqlalchemy.exc import OperationalError

from app.ambiguity_detector import AmbiguityDetector
from app.answer_verifier import AnswerVerifier
from app.config import load_database_config
from app.connection_manager import (
    ConnectionParams,
    DynamicDatabaseManager,
    classify_connection_error,
)
from app.copilot_service import CopilotSessionService
from app.query_executor import QueryExecutor
from app.sql_generator import SQLGenerator


def _make_remote_sqlite():
    engine = create_engine("sqlite:///:memory:", future=True)
    md = MetaData()
    t = Table(
        "remote_metrics",
        md,
        Column("id", Integer, primary_key=True),
        Column("region", String(40), nullable=False),
    )
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(t.insert(), [{"id": 1, "region": "ap-south-1"}])
    return engine


def _make_local_sqlite():
    engine = create_engine("sqlite:///:memory:", future=True)
    md = MetaData()
    t = Table(
        "local_items",
        md,
        Column("id", Integer, primary_key=True),
        Column("name", String(60), nullable=False),
    )
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(t.insert(), [{"id": 1, "name": "Widget"}])
    return engine


class TestExternalConnectionParamsAndErrors(unittest.TestCase):
    def test_sslmode_url_and_secret_masking(self) -> None:
        secret = "RemoteSecret#99"
        params = ConnectionParams(
            host="203.0.113.10",
            port=5432,
            database="prod_ro",
            username="ro_analyst",
            password=secret,
            connect_timeout=10,
            sslmode="require",
        )
        url = params.build_url()
        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertEqual(url.query.get("sslmode"), "require")
        self.assertNotIn(secret, repr(params))
        self.assertNotIn(secret, params.safe_summary())
        self.assertIn("sslmode=require", params.safe_summary())

        with self.assertRaises(ValueError):
            ConnectionParams("db.example.com", 5432, "db", "user", "pw", sslmode="invalid_mode")

    def test_pg_hba_permission_and_unreachable_errors(self) -> None:
        params = ConnectionParams(
            host="db.remote.example",
            port=5432,
            database="analytics",
            username="ro_user",
            password="TopSecretPassword",
            sslmode="require",
        )
        err_hba = OperationalError(
            "stmt", {}, Exception('no pg_hba.conf entry for host "1.2.3.4", user "ro_user"')
        )
        res_hba = classify_connection_error(err_hba, params)
        self.assertFalse(res_hba.success)
        self.assertEqual(res_hba.error_category, "permission_error")
        self.assertNotIn("TopSecretPassword", res_hba.message)

        err_host = OperationalError(
            "stmt", {}, Exception('could not translate host name "db.remote.example" to address')
        )
        res_host = classify_connection_error(err_host, params)
        self.assertFalse(res_host.success)
        self.assertEqual(res_host.error_category, "server_unavailable")


class TestLocalToRemoteSwitching(unittest.TestCase):
    def test_switching_between_local_and_remote_clears_context_and_enforces_safety(self) -> None:
        engines = {
            "local_db": _make_local_sqlite(),
            "remote_db": _make_remote_sqlite(),
        }
        mgr = DynamicDatabaseManager(engine_factory=lambda p: engines[p.database])
        client = MagicMock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({})))]
        )
        exec_ro = QueryExecutor(require_non_superuser=False)
        svc = CopilotSessionService(
            db_manager=mgr,
            detector=AmbiguityDetector(api_key="k", client=client),
            generator=SQLGenerator(api_key="k", client=client),
            executor=exec_ro,
            verifier=AnswerVerifier(executor=exec_ro, correction_client=client, max_corrections=0),
        )

        # Connect local
        self.assertTrue(
            mgr.connect(ConnectionParams("localhost", 5432, "local_db", "ro", "pw"), schema_name=None).success
        )
        self.assertIn("local_items", svc.current_schema.tables)
        svc.copilot.get_context(svc.session_id, "local_db").pending_question = "stale"

        # Switch to remote
        svc.copilot.reset_conversation(svc.session_id)
        svc.history.clear()
        self.assertTrue(
            mgr.connect(
                ConnectionParams("db.remote.example", 5432, "remote_db", "ro", "pw", sslmode="require"),
                schema_name=None,
            ).success
        )
        self.assertIn("remote_metrics", svc.current_schema.tables)
        self.assertNotIn("local_items", svc.current_schema.tables)
        self.assertIsNone(svc.copilot.get_context(svc.session_id, "remote_db").pending_question)

        # Read-only safety blocks writes on remote connection too
        blocked = exec_ro.execute("DELETE FROM remote_metrics;", mgr)
        self.assertFalse(blocked.success)
        self.assertEqual(blocked.error_category, "forbidden_statement")

        # Valid SELECT works on remote connection
        ok_res = exec_ro.execute("SELECT id, region FROM remote_metrics;", mgr)
        self.assertTrue(ok_res.success)
        self.assertEqual(ok_res.rows[0]["region"], "ap-south-1")


class TestLiveRemoteErrorAndStreamlitMode(unittest.TestCase):
    def test_unreachable_port_fails_gracefully_without_leaking_secret(self) -> None:
        mgr = DynamicDatabaseManager()
        secret = "SecretShouldNotLeak123"
        res = mgr.test_connection(
            ConnectionParams("127.0.0.1", 59999, "remote_db", "ro_user", secret, connect_timeout=2)
        )
        self.assertFalse(res.success)
        self.assertIn(res.error_category, ("server_unavailable", "timeout", "connection_error"))
        self.assertNotIn(secret, res.message)

    def test_streamlit_login_gate_and_sign_out(self) -> None:
        from streamlit.testing.v1 import AppTest

        app_path = Path(__file__).resolve().parent.parent / "streamlit_app.py"
        at = AppTest.from_file(str(app_path), default_timeout=15)
        at.run()
        self.assertFalse(at.exception)
        # Unauthenticated: sidebar DB controls are gated
        self.assertEqual(len(at.sidebar.radio), 0)

        # Invalid login attempt
        at.text_input(key="login_username").set_value("wrong_user")
        at.text_input(key="login_password").set_value("wrong_pw")
        at.button[0].click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any("Invalid username or password" in e.value for e in at.error))
        self.assertEqual(len(at.sidebar.radio), 0)

        # 1-click Demo login
        at.button(key="demo_login_btn").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any(r.key == "db_conn_mode" for r in at.sidebar.radio))

        # Sign Out returns to login gate
        at.sidebar.button(key="logout_btn").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.sidebar.radio), 0)

    def test_streamlit_remote_database_mode_renders(self) -> None:
        from streamlit.testing.v1 import AppTest

        app_path = Path(__file__).resolve().parent.parent / "streamlit_app.py"
        at = AppTest.from_file(str(app_path), default_timeout=15)
        at.run()
        self.assertFalse(at.exception)
        at.button(key="demo_login_btn").click().run()
        self.assertFalse(at.exception)
        at.sidebar.radio(key="db_conn_mode").set_value("Remote Database").run()
        self.assertFalse(at.exception)
        labels = [ti.label for ti in at.sidebar.text_input]
        sb_labels = [sb.label for sb in at.sidebar.selectbox]
        self.assertIn("Host / IP", labels)
        self.assertIn("Database Name", sb_labels)


if __name__ == "__main__":
    unittest.main()
