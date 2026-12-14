"""Cross-database guard tests.

When the selected database differs from the database a question belongs
to, the response must be an error only: no SQL shown, no result rows,
and (for concept-level mismatches) not even an LLM call.
"""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine

from app.ambiguity_detector import AmbiguityDetector
from app.answer_verifier import AnswerVerifier
from app.connection_manager import (
    ColumnInfo,
    ConnectionParams,
    DatabaseSchema,
    DynamicDatabaseManager,
    TableSchema,
)
from app.copilot_service import CopilotSessionService
from app.query_executor import QueryExecutor
from app.schema_guard import check_database_mismatch
from app.sql_generator import SQLGenerator


def _schema(database: str, tables: dict[str, list[str]]) -> DatabaseSchema:
    return DatabaseSchema(
        database=database,
        schema_name="public",
        tables={
            name: TableSchema(
                name=name,
                columns=[ColumnInfo(name=c, data_type="integer", nullable=True) for c in cols],
                primary_keys=[cols[0]] if cols else [],
                foreign_keys=[],
            )
            for name, cols in tables.items()
        },
        relationships=[],
    )


def _customers_engine():
    engine = create_engine("sqlite:///:memory:", future=True)
    md = MetaData()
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


def _service(gen_payloads: list[dict]):
    mgr = DynamicDatabaseManager(engine_factory=lambda _p: _customers_engine())
    mgr.connect(
        ConnectionParams("localhost", 5432, "company_a_db", "ro", "pw"),
        schema_name=None,
    )
    gen_client = _mock_client(gen_payloads)
    det_client = _mock_client(
        [
            {
                "intent_type": "new_question",
                "is_ambiguous": False,
                "resolved_question": None,
                "ambiguity_reason": None,
                "clarification_questions": [],
            }
        ]
    )
    executor = QueryExecutor(require_non_superuser=False)
    svc = CopilotSessionService(
        db_manager=mgr,
        detector=AmbiguityDetector(api_key="k", client=det_client),
        generator=SQLGenerator(api_key="k", client=gen_client),
        executor=executor,
        verifier=AnswerVerifier(
            executor=executor, correction_client=_mock_client([]), max_corrections=0
        ),
    )
    return svc, gen_client, det_client


class TestSchemaGuardUnit(unittest.TestCase):
    def test_other_database_concepts_flagged(self) -> None:
        schema = _schema("company_a_db", {"customers": ["id"], "orders": ["id"]})
        for question in (
            "Show delivery partners with the most completed deliveries",
            "Which restaurants have the highest-rated menu items?",
            "Show active subscriptions by plan revenue and churn",
            "List employees department-wise with salaries",
            "Show shipments with low stock inventory",
        ):
            result = check_database_mismatch(question, schema)
            self.assertTrue(result.is_mismatch, msg=question)
            self.assertIn("company_a_db", result.message or "")
            self.assertIn("No SQL was generated", result.message or "")

    def test_same_database_concepts_not_flagged(self) -> None:
        food = _schema(
            "food_delivery_db",
            {"delivery_partners": ["id"], "restaurants": ["id"], "orders": ["id"]},
        )
        self.assertFalse(
            check_database_mismatch("Top delivery partners by completed deliveries", food).is_mismatch
        )
        company = _schema(
            "company_a_db", {"employees": ["id"], "departments": ["id"], "customers": ["id"]}
        )
        self.assertFalse(
            check_database_mismatch("List employees by department", company).is_mismatch
        )
        self.assertFalse(
            check_database_mismatch("Show top 5 customers by revenue", company).is_mismatch
        )

    def test_explicit_other_database_name_flagged(self) -> None:
        schema = _schema("company_a_db", {"customers": ["id"]})
        result = check_database_mismatch("Show customers in shopsphere_db", schema)
        self.assertTrue(result.is_mismatch)
        same = check_database_mismatch("Show customers in company_a_db", schema)
        self.assertFalse(same.is_mismatch)


class TestCrossDatabaseServiceBehaviour(unittest.TestCase):
    def test_other_database_question_error_only_no_llm_call(self) -> None:
        svc, gen_client, det_client = _service([])
        resp = svc.ask("Show delivery partners with the most completed deliveries from restaurants")
        self.assertEqual(resp.status, "cannot_determine")
        self.assertIsNone(resp.generated_sql)
        self.assertIsNone(resp.verification_report)
        self.assertEqual(resp.tables_used, [])
        self.assertEqual(resp.columns_used, [])
        self.assertIn("company_a_db", resp.error_message or "")
        self.assertIn("correct database", resp.error_message or "")
        # Error names the tables that ARE available in the selected database
        # (this is what makes a wrong-database selection obvious on cloud).
        self.assertIn("Tables available in selected database 'company_a_db': customers", resp.error_message or "")
        # Guard fires before any LLM/SQL work.
        gen_client.chat.completions.create.assert_not_called()
        det_client.chat.completions.create.assert_not_called()
        # History must not carry SQL either.
        self.assertEqual(len(svc.history), 1)
        self.assertIsNone(svc.history[0].sql)
        self.assertEqual(svc.history[0].row_count, 0)

    def test_generated_sql_for_other_database_table_is_stripped(self) -> None:
        svc, _gen_client, _det_client = _service(
            [
                {
                    "can_answer": True,
                    "sql": "SELECT * FROM delivery_partners",
                    "explanation": "Lists delivery partners.",
                    "tables_used": ["customers"],
                    "columns_used": ["customers.id"],
                    "assumptions": [],
                    "error": None,
                }
            ]
        )
        resp = svc.ask("List rows")
        self.assertEqual(resp.status, "cannot_determine")
        self.assertIsNone(resp.generated_sql)
        self.assertIsNone(resp.verification_report)
        self.assertIn("delivery_partners", resp.error_message or "")
        self.assertIsNone(svc.history[0].sql)

    def test_llm_cannot_answer_schema_mismatch_shows_no_sql(self) -> None:
        svc, _gen_client, _det_client = _service(
            [
                {
                    "can_answer": False,
                    "sql": None,
                    "explanation": "",
                    "tables_used": [],
                    "columns_used": [],
                    "assumptions": [],
                    "error": "No widgets table exists in this schema.",
                }
            ]
        )
        resp = svc.ask("List all widgets with their coefficients")
        self.assertEqual(resp.status, "cannot_determine")
        self.assertIn("company_a_db", resp.error_message or "")
        self.assertIsNone(resp.generated_sql)
        self.assertIsNone(resp.verification_report)

    def test_correct_database_question_still_executes(self) -> None:
        svc, _gen_client, _det_client = _service(
            [
                {
                    "can_answer": True,
                    "sql": "SELECT id, full_name, city FROM customers ORDER BY full_name ASC;",
                    "explanation": "Lists customers.",
                    "tables_used": ["customers"],
                    "columns_used": ["customers.id", "customers.full_name", "customers.city"],
                    "assumptions": [],
                    "error": None,
                }
            ]
        )
        resp = svc.ask("List customers ordered by name")
        self.assertEqual(resp.status, "checks_passed", msg=resp.error_message)
        self.assertIsNotNone(resp.generated_sql)
        assert resp.verification_report is not None
        self.assertEqual(resp.verification_report.final_execution_result.total_rows, 2)


class TestEmptyAndUrlCases(unittest.TestCase):
    def test_empty_database_error_only_no_llm_call(self) -> None:
        # Simulates Streamlit Cloud connecting to Neon's default empty
        # 'neondb' database: no tables -> explicit guidance, no LLM call.
        def _empty_engine():
            return create_engine("sqlite:///:memory:", future=True)

        mgr = DynamicDatabaseManager(engine_factory=lambda _p: _empty_engine())
        mgr.connect(
            ConnectionParams("localhost", 5432, "neondb", "ro", "pw"),
            schema_name=None,
        )
        gen_client = _mock_client([])
        svc = CopilotSessionService(
            db_manager=mgr,
            detector=AmbiguityDetector(api_key="k", client=_mock_client([])),
            generator=SQLGenerator(api_key="k", client=gen_client),
            executor=QueryExecutor(require_non_superuser=False),
        )
        resp = svc.ask("Show top 5 delivery partners")
        self.assertEqual(resp.status, "cannot_determine")
        self.assertIsNone(resp.generated_sql)
        self.assertIn("has no tables", resp.error_message or "")
        self.assertIn("food_delivery_db", resp.error_message or "")
        gen_client.chat.completions.create.assert_not_called()

    def test_connection_params_from_url(self) -> None:
        params = ConnectionParams.from_url(
            "postgresql://neondb_owner:p%40ssw0rd@ep-example.aws.neon.tech"
            "/food_delivery_db?sslmode=require"
        )
        self.assertEqual(params.host, "ep-example.aws.neon.tech")
        self.assertEqual(params.port, 5432)
        self.assertEqual(params.database, "food_delivery_db")
        self.assertEqual(params.username, "neondb_owner")
        self.assertEqual(params.password, "p@ssw0rd")
        self.assertEqual(params.sslmode, "require")
        with self.assertRaises(ValueError):
            ConnectionParams.from_url("mysql://user:pw@host/db")


if __name__ == "__main__":
    unittest.main()
