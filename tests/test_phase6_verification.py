"""Unit and live integration tests for Phase 6 AnswerVerifier."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from dotenv import load_dotenv
from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)

from app.ambiguity_detector import AmbiguityDetector
from app.answer_verifier import (
    AnswerVerifier,
    validate_execution_results,
    verify_sql_structure,
)
from app.config import load_database_config
from app.connection_manager import (
    ColumnInfo,
    ConnectionParams,
    DatabaseSchema,
    DynamicDatabaseManager,
    ForeignKeyInfo,
    TableSchema,
)
from app.query_executor import QueryExecutionResult, QueryExecutor
from app.sql_generator import SQLGenerator


def _make_sqlite_engine():
    engine = create_engine("sqlite:///:memory:", future=True)
    md = MetaData()
    customers = Table(
        "customers",
        md,
        Column("id", Integer, primary_key=True),
        Column("full_name", String(100), nullable=False),
        Column("city", String(50), nullable=True),
    )
    orders = Table(
        "orders",
        md,
        Column("id", Integer, primary_key=True),
        Column("customer_id", Integer, ForeignKey("customers.id"), nullable=False),
        Column("amount", Integer, nullable=False),
        Column("status", String(30), nullable=False),
    )
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            customers.insert(),
            [
                {"id": 1, "full_name": "Alice", "city": "Bengaluru"},
                {"id": 2, "full_name": "Bob", "city": "Mumbai"},
                {"id": 3, "full_name": "Cara", "city": None},
            ],
        )
        conn.execute(
            orders.insert(),
            [
                {"id": 10, "customer_id": 1, "amount": 500, "status": "paid"},
                {"id": 11, "customer_id": 1, "amount": 700, "status": "paid"},
                {"id": 12, "customer_id": 2, "amount": 300, "status": "pending"},
            ],
        )
    return engine


def _make_schema() -> DatabaseSchema:
    return DatabaseSchema(
        database="test_db",
        schema_name=None,
        tables={
            "customers": TableSchema(
                name="customers",
                columns=[
                    ColumnInfo("id", "INTEGER", False),
                    ColumnInfo("full_name", "TEXT", False),
                    ColumnInfo("city", "TEXT", True),
                ],
                primary_keys=["id"],
                foreign_keys=[],
            ),
            "orders": TableSchema(
                name="orders",
                columns=[
                    ColumnInfo("id", "INTEGER", False),
                    ColumnInfo("customer_id", "INTEGER", False),
                    ColumnInfo("amount", "INTEGER", False),
                    ColumnInfo("status", "TEXT", False),
                ],
                primary_keys=["id"],
                foreign_keys=[
                    ForeignKeyInfo(("customer_id",), "customers", ("id",))
                ],
            ),
        },
        relationships=[],
    )


def _mock_client(payloads: list[dict]):
    client = MagicMock()
    client.chat.completions.create.side_effect = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps(p)))
            ]
        )
        for p in payloads
    ]
    return client


class TestPhase6VerificationChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = _make_schema()
        self.mgr = DynamicDatabaseManager(engine_factory=lambda _p: _make_sqlite_engine())
        self.mgr.connect(
            ConnectionParams("localhost", 5432, "test_db", "ro_user", "pw"),
            schema_name=None,
        )
        self.executor = QueryExecutor(require_non_superuser=False)

    def tearDown(self) -> None:
        self.mgr.disconnect()

    def test_correct_select_query_passes_without_correction_calls(self) -> None:
        corr_client = _mock_client([])
        verifier = AnswerVerifier(
            executor=self.executor,
            correction_client=corr_client,
        )
        report = verifier.verify_sql_and_execute(
            "List customers from Bengaluru",
            "SELECT id, full_name FROM customers WHERE city = 'Bengaluru';",
            self.mgr,
        )
        self.assertEqual(report.overall_status, "checks_passed")
        self.assertEqual(report.corrections_attempted, 0)
        self.assertEqual(corr_client.chat.completions.create.call_count, 0)
        self.assertIsNotNone(report.final_execution_result)
        assert report.final_execution_result is not None
        self.assertEqual(report.final_execution_result.total_rows, 1)

    def test_detects_incorrect_join_condition(self) -> None:
        _, issues = verify_sql_structure(
            "Show customer orders",
            "SELECT c.full_name, o.amount FROM customers c CROSS JOIN orders o;",
            self.schema,
        )
        codes = [i["code"] for i in issues]
        self.assertIn("incorrect_join", codes)

    def test_detects_wrong_aggregation(self) -> None:
        _, issues = verify_sql_structure(
            "Show total order amount per customer",
            "SELECT c.full_name, o.amount FROM customers c JOIN orders o ON c.id = o.customer_id;",
            self.schema,
        )
        codes = [i["code"] for i in issues]
        self.assertIn("wrong_aggregation", codes)

    def test_detects_missing_where_filter(self) -> None:
        _, issues = verify_sql_structure(
            "Show only paid orders",
            "SELECT id, amount FROM orders;",
            self.schema,
        )
        codes = [i["code"] for i in issues]
        self.assertIn("missing_where_filter", codes)

    def test_detects_incorrect_order_by_and_limit(self) -> None:
        _, issues = verify_sql_structure(
            "Show top 2 orders by amount",
            "SELECT id, amount FROM orders ORDER BY amount ASC LIMIT 5;",
            self.schema,
        )
        codes = [i["code"] for i in issues]
        self.assertIn("incorrect_order_by", codes)
        self.assertIn("incorrect_limit", codes)

    def test_empty_database_results_warning(self) -> None:
        verifier = AnswerVerifier(executor=self.executor, correction_client=_mock_client([]))
        report = verifier.verify_sql_and_execute(
            "List customers from Pune",
            "SELECT id, full_name FROM customers WHERE city = 'Pune';",
            self.mgr,
        )
        self.assertEqual(report.overall_status, "warning")
        self.assertTrue(any("0 rows" in msg for msg in report.detected_issues))

    def test_null_values_warning(self) -> None:
        verifier = AnswerVerifier(executor=self.executor, correction_client=_mock_client([]))
        report = verifier.verify_sql_and_execute(
            "List all customers and their cities",
            "SELECT id, full_name, city FROM customers ORDER BY id;",
            self.mgr,
        )
        self.assertEqual(report.overall_status, "warning")
        self.assertTrue(any("NULL" in msg for msg in report.detected_issues))

    def test_duplicate_rows_warning(self) -> None:
        exec_res = QueryExecutionResult(
            success=True,
            executed_sql="SELECT city FROM customers",
            columns=["city"],
            rows=[{"city": "Bengaluru"}, {"city": "Bengaluru"}],
            total_rows=2,
        )
        _, warnings = validate_execution_results("List customer cities", exec_res)
        self.assertTrue(any("duplicate" in w.lower() for w in warnings))

    def test_sql_execution_error_triggers_self_correction_and_succeeds(self) -> None:
        # First query references a non-existent column 'total_amt'; correction fixes it to 'amount'
        corr_client = _mock_client(
            [
                {
                    "can_answer": True,
                    "sql": "SELECT id, amount FROM orders WHERE status = 'paid' ORDER BY amount DESC;",
                    "explanation": "Fixed column name from total_amt to amount.",
                    "error": None,
                }
            ]
        )
        verifier = AnswerVerifier(
            executor=self.executor,
            correction_client=corr_client,
            max_corrections=2,
        )
        report = verifier.verify_sql_and_execute(
            "Show paid orders ordered by highest amount",
            "SELECT id, total_amt FROM orders WHERE status = 'paid' ORDER BY total_amt DESC;",
            self.mgr,
        )
        self.assertEqual(report.overall_status, "checks_passed")
        self.assertEqual(report.corrections_attempted, 1)
        self.assertIsNotNone(report.final_execution_result)
        assert report.final_execution_result is not None
        self.assertEqual(report.final_execution_result.total_rows, 2)

    def test_max_two_correction_attempts_enforced(self) -> None:
        # Both correction attempts still produce bad SQL -> must stop at 2 attempts
        corr_client = _mock_client(
            [
                {"can_answer": True, "sql": "SELECT bad_col_1 FROM orders;", "explanation": "try 1"},
                {"can_answer": True, "sql": "SELECT bad_col_2 FROM orders;", "explanation": "try 2"},
                {"can_answer": True, "sql": "SELECT id FROM orders;", "explanation": "never reached"},
            ]
        )
        verifier = AnswerVerifier(
            executor=self.executor,
            correction_client=corr_client,
            max_corrections=2,
        )
        report = verifier.verify_sql_and_execute(
            "Show orders",
            "SELECT nonexistent FROM orders;",
            self.mgr,
        )
        self.assertEqual(report.overall_status, "failed")
        self.assertEqual(report.corrections_attempted, 2)
        self.assertEqual(corr_client.chat.completions.create.call_count, 2)

    def test_correction_cannot_bypass_safety_validator(self) -> None:
        # Even if LLM proposes a DROP/DELETE during correction, validator blocks execution
        corr_client = _mock_client(
            [
                {"can_answer": True, "sql": "DROP TABLE orders;", "explanation": "unsafe"},
                {"can_answer": True, "sql": "DELETE FROM orders;", "explanation": "unsafe"},
            ]
        )
        verifier = AnswerVerifier(
            executor=self.executor,
            correction_client=corr_client,
            max_corrections=2,
        )
        report = verifier.verify_sql_and_execute(
            "Show orders",
            "SELECT bad_col FROM orders;",
            self.mgr,
        )
        self.assertEqual(report.overall_status, "failed")
        self.assertIsNone(report.final_execution_result)

    def test_ambiguous_business_metric_requests_clarification(self) -> None:
        det_client = _mock_client(
            [
                {
                    "intent_type": "new_question",
                    "is_ambiguous": True,
                    "resolved_question": None,
                    "ambiguity_reason": "Metric for 'best' is unspecified.",
                    "clarification_questions": [
                        "Should 'best customers' be ranked by total amount or order count?"
                    ],
                }
            ]
        )
        verifier = AnswerVerifier(
            executor=self.executor,
            ambiguity_detector=AmbiguityDetector(api_key="k", client=det_client),
            sql_generator=SQLGenerator(api_key="k", client=_mock_client([])),
            correction_client=_mock_client([]),
        )
        report = verifier.run_pipeline("Show best customers", self.mgr)
        self.assertEqual(report.overall_status, "clarification_needed")
        self.assertEqual(len(report.clarification_questions), 1)
        self.assertIsNone(report.final_execution_result)


class TestLivePostgresPhase6(unittest.TestCase):
    def test_live_company_a_verification_pipeline(self) -> None:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
        ro_user = os.getenv("COMPANY_A_RO_DB_USER")
        ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD")
        if not ro_user or not ro_pw:
            self.skipTest("COMPANY_A_RO_DB_USER/PASSWORD not set; skipping live Phase 6 PG test.")

        cfg = load_database_config("company_a")
        params = ConnectionParams(
            host=cfg.host,
            port=cfg.port,
            database=cfg.database,
            username=ro_user,
            password=ro_pw,
        )
        mgr = DynamicDatabaseManager()
        try:
            self.assertTrue(mgr.connect(params).success)
            verifier = AnswerVerifier(
                executor=QueryExecutor(timeout_seconds=10, max_rows=100, require_non_superuser=True)
            )
            report = verifier.verify_sql_and_execute(
                "List active products in Software category ordered by unit price descending",
                "SELECT id, sku, name, unit_price FROM products WHERE is_active = TRUE AND category = 'Software' ORDER BY unit_price DESC;",
                mgr,
            )
            self.assertEqual(report.overall_status, "checks_passed", msg=str(report.detected_issues))
            self.assertEqual(report.corrections_attempted, 0)
            self.assertIsNotNone(report.final_execution_result)
            assert report.final_execution_result is not None
            self.assertGreater(report.final_execution_result.total_rows, 0)
        finally:
            mgr.disconnect()


if __name__ == "__main__":
    unittest.main()
