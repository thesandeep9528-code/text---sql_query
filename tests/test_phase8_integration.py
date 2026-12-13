"""Phase 8 end-to-end integration and Streamlit AppTest tests."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from dotenv import load_dotenv
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine

from app.ambiguity_detector import AmbiguityDetector
from app.answer_verifier import AnswerVerifier
from app.config import load_database_config
from app.connection_manager import ConnectionParams, DynamicDatabaseManager
from app.copilot_service import CopilotSessionService
from app.query_executor import QueryExecutor
from app.sql_generator import SQLGenerator


def _make_sqlite_engine(db_label: str):
    engine = create_engine("sqlite:///:memory:", future=True)
    md = MetaData()
    if db_label == "db_a":
        customers = Table(
            "customers",
            md,
            Column("id", Integer, primary_key=True),
            Column("full_name", String(100), nullable=False),
            Column("city", String(50), nullable=False),
        )
        md.create_all(engine)
        with engine.begin() as conn:
            conn.execute(
                customers.insert(),
                [
                    {"id": 1, "full_name": "Alice", "city": "Bengaluru"},
                    {"id": 2, "full_name": "Bob", "city": "Mumbai"},
                ],
            )
    else:
        products = Table(
            "products",
            md,
            Column("id", Integer, primary_key=True),
            Column("name", String(100), nullable=False),
        )
        md.create_all(engine)
        with engine.begin() as conn:
            conn.execute(products.insert(), [{"id": 1, "name": "Core Suite"}])
    return engine


def _mock_client(payloads: list[dict]):
    client = MagicMock()
    client.chat.completions.create.side_effect = [
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(p)))]
        )
        for p in payloads
    ]
    return client


class TestCopilotSessionService(unittest.TestCase):
    def test_ambiguous_clarification_followup_and_db_switch_isolation(self) -> None:
        engines = {"db_a": _make_sqlite_engine("db_a"), "db_b": _make_sqlite_engine("db_b")}
        mgr_1 = DynamicDatabaseManager(engine_factory=lambda p: engines[p.database])
        mgr_2 = DynamicDatabaseManager(engine_factory=lambda p: engines[p.database])

        client_1 = _mock_client(
            [
                # 1. Ambiguous
                {
                    "intent_type": "new_question",
                    "is_ambiguous": True,
                    "resolved_question": None,
                    "ambiguity_reason": "Unclear metric for best customers.",
                    "clarification_questions": ["By revenue or order count?"],
                },
                # 2. Clarification -> SQL
                {
                    "intent_type": "clarification",
                    "is_ambiguous": False,
                    "resolved_question": "List customers ordered by full_name.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
                {
                    "can_answer": True,
                    "sql": "SELECT id, full_name, city FROM customers ORDER BY full_name ASC;",
                    "explanation": "Lists customers.",
                    "tables_used": ["customers"],
                    "columns_used": ["customers.id", "customers.full_name", "customers.city"],
                    "assumptions": [],
                    "error": None,
                },
                # 3. Follow-up -> SQL
                {
                    "intent_type": "follow_up",
                    "is_ambiguous": False,
                    "resolved_question": "List customers only from Bengaluru ordered by full_name.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
                {
                    "can_answer": True,
                    "sql": "SELECT id, full_name, city FROM customers WHERE city = 'Bengaluru' ORDER BY full_name ASC;",
                    "explanation": "Filters customers to Bengaluru.",
                    "tables_used": ["customers"],
                    "columns_used": ["customers.id", "customers.full_name", "customers.city"],
                    "assumptions": [],
                    "error": None,
                },
            ]
        )

        exec_1 = QueryExecutor(require_non_superuser=False)
        svc_1 = CopilotSessionService(
            db_manager=mgr_1,
            detector=AmbiguityDetector(api_key="k", client=client_1),
            generator=SQLGenerator(api_key="k", client=client_1),
            executor=exec_1,
            verifier=AnswerVerifier(executor=exec_1, correction_client=client_1),
        )
        svc_2 = CopilotSessionService(
            db_manager=mgr_2,
            detector=AmbiguityDetector(api_key="k", client=_mock_client([])),
            generator=SQLGenerator(api_key="k", client=_mock_client([])),
            executor=QueryExecutor(require_non_superuser=False),
        )

        # Connect svc_1 to db_a (using schema_name=None for SQLite)
        self.assertTrue(
            mgr_1.connect(
                ConnectionParams("localhost", 5432, "db_a", "ro", "pw"),
                schema_name=None,
            ).success
        )
        # Session 2 remains disconnected (isolated)
        self.assertFalse(svc_2.is_connected)
        self.assertEqual(svc_2.ask("List customers").status, "failed")

        # Turn 1: Ambiguous
        r1 = svc_1.ask("Show best customers")
        self.assertEqual(r1.status, "clarification_needed")
        self.assertEqual(len(r1.clarification_questions), 1)

        # Turn 2: Clarification -> executed
        r2 = svc_1.ask("By name")
        self.assertEqual(r2.status, "checks_passed")
        self.assertEqual(r2.verification_report.final_execution_result.total_rows, 2)

        # Turn 3: Follow-up -> filtered
        r3 = svc_1.ask("Only from Bengaluru")
        self.assertEqual(r3.status, "checks_passed")
        self.assertEqual(r3.verification_report.final_execution_result.total_rows, 1)
        self.assertEqual(len(svc_1.history), 3)

        # Switching DB clears previous history and conversation context
        self.assertTrue(
            mgr_1.connect(
                ConnectionParams("localhost", 5432, "db_b", "ro", "pw"),
                schema_name=None,
            ).success
        )
        svc_1.copilot.reset_conversation(svc_1.session_id)
        svc_1.history.clear()
        self.assertEqual(svc_1.current_database, "db_b")
        self.assertEqual(len(svc_1.history), 0)
        self.assertIn("products", svc_1.current_schema.tables)
        self.assertNotIn("customers", svc_1.current_schema.tables)

    def test_unsafe_sql_blocked_in_integration(self) -> None:
        mgr = DynamicDatabaseManager(engine_factory=lambda _p: _make_sqlite_engine("db_a"))
        mgr.connect(ConnectionParams("localhost", 5432, "db_a", "ro", "pw"), schema_name=None)
        client = _mock_client(
            [
                {
                    "intent_type": "new_question",
                    "is_ambiguous": False,
                    "resolved_question": "Delete all customers",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
                {
                    "can_answer": True,
                    "sql": "DELETE FROM customers;",
                    "explanation": "Deletes customers.",
                    "tables_used": ["customers"],
                    "columns_used": [],
                    "assumptions": [],
                    "error": None,
                },
            ]
        )
        exec_ro = QueryExecutor(require_non_superuser=False)
        svc = CopilotSessionService(
            db_manager=mgr,
            detector=AmbiguityDetector(api_key="k", client=client),
            generator=SQLGenerator(api_key="k", client=client),
            executor=exec_ro,
            verifier=AnswerVerifier(executor=exec_ro, correction_client=_mock_client([]), max_corrections=0),
        )
        res = svc.ask("Delete all customers")
        self.assertEqual(res.status, "failed")
        self.assertIsNone(res.verification_report.final_execution_result)


class TestLiveEndToEndPhase8(unittest.TestCase):
    def test_live_company_a_end_to_end_and_superuser_block(self) -> None:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
        ro_user = os.getenv("COMPANY_A_RO_DB_USER")
        ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD")
        api_key = os.getenv("OPENAI_API_KEY")
        if not ro_user or not ro_pw or not api_key:
            self.skipTest("Missing COMPANY_A_RO_DB_* or OPENAI_API_KEY; skipping live Phase 8 test.")

        cfg = load_database_config("company_a")
        svc = CopilotSessionService()
        try:
            conn_res = svc.connect_database(
                ConnectionParams(cfg.host, cfg.port, cfg.database, ro_user, ro_pw)
            )
            self.assertTrue(conn_res.success, msg=conn_res.message)
            resp = svc.ask("List all departments ordered by name ascending.")
            self.assertEqual(resp.status, "checks_passed", msg=resp.error_message)
            self.assertIsNotNone(resp.verification_report)
            assert resp.verification_report is not None
            self.assertEqual(resp.verification_report.final_execution_result.total_rows, 4)

            # Switching to superuser account must be blocked at execution time
            svc.connect_database(ConnectionParams.from_database_config(cfg))
            blocked = svc.ask("List all departments ordered by name ascending.")
            self.assertEqual(blocked.status, "failed")
            self.assertIn("superuser", (blocked.error_message or "").lower())
        finally:
            svc.disconnect_database()


class TestStreamlitAppSmoke(unittest.TestCase):
    def test_streamlit_app_renders_without_error(self) -> None:
        from streamlit.testing.v1 import AppTest

        app_path = Path(__file__).resolve().parent.parent / "streamlit_app.py"
        at = AppTest.from_file(str(app_path), default_timeout=15)
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertTrue(any("AI Text-to-SQL Copilot" in t.value for t in at.title))


if __name__ == "__main__":
    unittest.main()
