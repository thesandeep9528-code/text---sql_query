"""Unit tests for Phase 3 SQLGenerator service (no live OpenAI calls required)."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.connection_manager import (
    ColumnInfo,
    DatabaseSchema,
    ForeignKeyInfo,
    TableSchema,
)
from app.sql_generator import SQLGenerator, format_schema_context


def _build_sample_schema() -> DatabaseSchema:
    return DatabaseSchema(
        database="sample_db",
        schema_name="public",
        tables={
            "customers": TableSchema(
                name="customers",
                columns=[
                    ColumnInfo("id", "BIGINT", False),
                    ColumnInfo("full_name", "VARCHAR(120)", False),
                    ColumnInfo("segment", "VARCHAR(40)", False),
                ],
                primary_keys=["id"],
                foreign_keys=[],
            ),
            "orders": TableSchema(
                name="orders",
                columns=[
                    ColumnInfo("id", "BIGINT", False),
                    ColumnInfo("customer_id", "BIGINT", False),
                    ColumnInfo("status", "VARCHAR(30)", False),
                ],
                primary_keys=["id"],
                foreign_keys=[
                    ForeignKeyInfo(
                        constrained_columns=("customer_id",),
                        referred_table="customers",
                        referred_columns=("id",),
                    )
                ],
            ),
        },
        relationships=[
            {
                "from_table": "orders",
                "from_columns": ["customer_id"],
                "to_table": "customers",
                "to_columns": ["id"],
            }
        ],
    )


def _mock_openai_client(content: str | None = None, side_effect: Exception | None = None):
    client = MagicMock()
    if side_effect is not None:
        client.chat.completions.create.side_effect = side_effect
    else:
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )
    return client


class TestSQLGenerator(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = _build_sample_schema()

    def test_format_schema_context_includes_keys_and_relationships(self) -> None:
        text = format_schema_context(self.schema)
        self.assertIn("customers", text)
        self.assertIn("orders", text)
        self.assertIn("PK", text)
        self.assertIn("FK (customer_id) -> customers(id)", text)

    def test_empty_question_returns_error(self) -> None:
        gen = SQLGenerator(api_key="test-key", client=_mock_openai_client("{}"))
        res = gen.generate_sql("   ", self.schema)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "empty_question")

    def test_missing_api_key_returns_error(self) -> None:
        gen = SQLGenerator(api_key="", client=None)
        res = gen.generate_sql("List all customers", self.schema)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "missing_api_key")

    def test_valid_sql_generation(self) -> None:
        payload = {
            "can_answer": True,
            "sql": "SELECT customers.full_name, COUNT(orders.id) AS order_count FROM customers JOIN orders ON orders.customer_id = customers.id GROUP BY customers.full_name ORDER BY order_count DESC LIMIT 5;",
            "explanation": "Counts orders per customer and returns the top 5.",
            "tables_used": ["customers", "orders"],
            "columns_used": ["customers.full_name", "orders.id", "orders.customer_id", "customers.id"],
            "assumptions": ["Includes all order statuses."],
            "error": None,
        }
        gen = SQLGenerator(api_key="test-key", client=_mock_openai_client(json.dumps(payload)))
        res = gen.generate_sql("Top 5 customers by number of orders", self.schema)
        self.assertTrue(res.success)
        self.assertEqual(res.tables_used, ["customers", "orders"])
        self.assertIn("GROUP BY", res.sql or "")
        self.assertEqual(res.assumptions, ["Includes all order statuses."])

    def test_model_reports_missing_schema_element(self) -> None:
        payload = {
            "can_answer": False,
            "sql": None,
            "explanation": "",
            "tables_used": [],
            "columns_used": [],
            "assumptions": [],
            "error": "Table 'invoices' does not exist in the provided schema.",
        }
        gen = SQLGenerator(api_key="test-key", client=_mock_openai_client(json.dumps(payload)))
        res = gen.generate_sql("Show all unpaid invoices", self.schema)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "schema_mismatch")
        self.assertIn("invoices", res.error_message or "")

    def test_validator_catches_hallucinated_table_or_column(self) -> None:
        payload = {
            "can_answer": True,
            "sql": "SELECT customers.phone_number FROM customers;",
            "explanation": "Lists customer phone numbers.",
            "tables_used": ["customers"],
            "columns_used": ["customers.phone_number"],
            "assumptions": [],
            "error": None,
        }
        gen = SQLGenerator(api_key="test-key", client=_mock_openai_client(json.dumps(payload)))
        res = gen.generate_sql("Show customer phone numbers", self.schema)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "schema_mismatch")
        self.assertIn("phone_number", res.error_message or "")

    def test_invalid_json_response(self) -> None:
        gen = SQLGenerator(api_key="test-key", client=_mock_openai_client("not valid json"))
        res = gen.generate_sql("List customers", self.schema)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "invalid_response")

    def test_api_error_scrubs_secret_key(self) -> None:
        secret = "sk-fake-secret-key-12345"
        client = _mock_openai_client(side_effect=RuntimeError(f"failed with key {secret}"))
        gen = SQLGenerator(api_key=secret, client=client)
        res = gen.generate_sql("List customers", self.schema)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "api_error")
        self.assertNotIn(secret, res.error_message or "")


if __name__ == "__main__":
    unittest.main()
