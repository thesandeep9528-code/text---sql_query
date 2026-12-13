"""Unit tests for Phase 4 AmbiguityDetector and ConversationCopilot."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.ambiguity_detector import AmbiguityDetector
from app.connection_manager import (
    ColumnInfo,
    DatabaseSchema,
    DynamicDatabaseManager,
    ForeignKeyInfo,
    TableSchema,
)
from app.conversation_manager import ConversationCopilot
from app.sql_generator import SQLGenerator


def _make_schema(database_name: str = "company_a_db") -> DatabaseSchema:
    return DatabaseSchema(
        database=database_name,
        schema_name="public",
        tables={
            "customers": TableSchema(
                name="customers",
                columns=[
                    ColumnInfo("id", "BIGINT", False),
                    ColumnInfo("full_name", "VARCHAR(120)", False),
                    ColumnInfo("city", "VARCHAR(80)", False),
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
                    ColumnInfo("ordered_at", "TIMESTAMPTZ", False),
                ],
                primary_keys=["id"],
                foreign_keys=[
                    ForeignKeyInfo(("customer_id",), "customers", ("id",))
                ],
            ),
            "order_items": TableSchema(
                name="order_items",
                columns=[
                    ColumnInfo("id", "BIGINT", False),
                    ColumnInfo("order_id", "BIGINT", False),
                    ColumnInfo("quantity", "INTEGER", False),
                    ColumnInfo("unit_price", "NUMERIC(10, 2)", False),
                ],
                primary_keys=["id"],
                foreign_keys=[
                    ForeignKeyInfo(("order_id",), "orders", ("id",))
                ],
            ),
            "products": TableSchema(
                name="products",
                columns=[
                    ColumnInfo("id", "BIGINT", False),
                    ColumnInfo("name", "VARCHAR(140)", False),
                    ColumnInfo("unit_price", "NUMERIC(10, 2)", False),
                ],
                primary_keys=["id"],
                foreign_keys=[],
            ),
        },
        relationships=[],
    )


def _mock_client_sequence(responses: list[dict | Exception]):
    client = MagicMock()
    side_effects = []
    for item in responses:
        if isinstance(item, Exception):
            side_effects.append(item)
        else:
            side_effects.append(
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content=json.dumps(item))
                        )
                    ]
                )
            )
    client.chat.completions.create.side_effect = side_effects
    return client


class TestAmbiguityDetector(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = _make_schema()

    def test_empty_question_and_missing_key(self) -> None:
        det = AmbiguityDetector(api_key="test", client=_mock_client_sequence([]))
        res_empty = det.analyze("   ", self.schema)
        self.assertFalse(res_empty.success)
        self.assertEqual(res_empty.error_category, "empty_question")

        det_no_key = AmbiguityDetector(api_key="", client=None)
        res_key = det_no_key.analyze("Show best customers", self.schema)
        self.assertFalse(res_key.success)
        self.assertEqual(res_key.error_category, "missing_api_key")

    def test_api_error_scrubs_secret(self) -> None:
        secret = "sk-secret-phase4-key"
        det = AmbiguityDetector(
            api_key=secret,
            client=_mock_client_sequence([RuntimeError(f"boom {secret}")]),
        )
        res = det.analyze("Show best customers", self.schema)
        self.assertFalse(res.success)
        self.assertNotIn(secret, res.error_message or "")


class TestConversationCopilot(unittest.TestCase):
    def setUp(self) -> None:
        self.schema_a = _make_schema("company_a_db")
        self.schema_b = _make_schema("company_b_db")

    def test_ambiguous_question_asks_clarification_then_resolves(self) -> None:
        detector_client = _mock_client_sequence(
            [
                {
                    "intent_type": "new_question",
                    "is_ambiguous": True,
                    "resolved_question": None,
                    "ambiguity_reason": "Unclear what 'best' means.",
                    "clarification_questions": [
                        "Do you want best customers ranked by total revenue or number of orders?"
                    ],
                },
                {
                    "intent_type": "clarification",
                    "is_ambiguous": False,
                    "resolved_question": "Show top customers ranked by total revenue.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
            ]
        )
        sql_client = _mock_client_sequence(
            [
                {
                    "can_answer": True,
                    "sql": "SELECT c.full_name, SUM(oi.quantity * oi.unit_price) AS revenue FROM customers c JOIN orders o ON c.id = o.customer_id JOIN order_items oi ON o.id = oi.order_id GROUP BY c.id, c.full_name ORDER BY revenue DESC;",
                    "explanation": "Ranks customers by total revenue.",
                    "tables_used": ["customers", "orders", "order_items"],
                    "columns_used": [
                        "customers.full_name",
                        "order_items.quantity",
                        "order_items.unit_price",
                    ],
                    "assumptions": [],
                    "error": None,
                }
            ]
        )
        copilot = ConversationCopilot(
            ambiguity_detector=AmbiguityDetector(api_key="k", client=detector_client),
            sql_generator=SQLGenerator(api_key="k", client=sql_client),
        )

        turn1 = copilot.handle_message("Show best customers", self.schema_a)
        self.assertEqual(turn1.status, "clarification_needed")
        self.assertIsNone(turn1.sql_result)
        self.assertEqual(sql_client.chat.completions.create.call_count, 0)

        turn2 = copilot.handle_message("By total revenue", self.schema_a)
        self.assertEqual(turn2.status, "sql_generated")
        self.assertEqual(turn2.intent_type, "clarification")
        self.assertEqual(sql_client.chat.completions.create.call_count, 1)

    def test_clear_question_followup_and_correction(self) -> None:
        detector_client = _mock_client_sequence(
            [
                {
                    "intent_type": "new_question",
                    "is_ambiguous": False,
                    "resolved_question": "Show top 5 customers by revenue.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
                {
                    "intent_type": "follow_up",
                    "is_ambiguous": False,
                    "resolved_question": "Show top 5 customers by revenue only from Delhi.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
                {
                    "intent_type": "correction",
                    "is_ambiguous": False,
                    "resolved_question": "Show top 3 customers by revenue only from Delhi.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
            ]
        )
        sql_payload = {
            "can_answer": True,
            "sql": "SELECT c.full_name FROM customers c LIMIT 5;",
            "explanation": "Sample query.",
            "tables_used": ["customers"],
            "columns_used": ["customers.full_name"],
            "assumptions": [],
            "error": None,
        }
        sql_client = _mock_client_sequence([sql_payload, sql_payload, sql_payload])
        copilot = ConversationCopilot(
            ambiguity_detector=AmbiguityDetector(api_key="k", client=detector_client),
            sql_generator=SQLGenerator(api_key="k", client=sql_client),
        )

        r1 = copilot.handle_message("Show top 5 customers by revenue.", self.schema_a)
        r2 = copilot.handle_message("Only from Delhi.", self.schema_a)
        r3 = copilot.handle_message("Actually make it top 3.", self.schema_a)

        self.assertEqual(r1.status, "sql_generated")
        self.assertEqual(r2.status, "sql_generated")
        self.assertEqual(r2.intent_type, "follow_up")
        self.assertIn("Delhi", r2.resolved_question or "")
        self.assertEqual(r3.status, "sql_generated")
        self.assertEqual(r3.intent_type, "correction")
        self.assertIn("top 3", (r3.resolved_question or "").lower())

    def test_separate_conversations_and_database_switch_reset(self) -> None:
        detector_client = _mock_client_sequence(
            [
                {
                    "intent_type": "new_question",
                    "is_ambiguous": True,
                    "resolved_question": None,
                    "ambiguity_reason": "Missing metric.",
                    "clarification_questions": ["Which metric?"],
                },
                {
                    "intent_type": "new_question",
                    "is_ambiguous": False,
                    "resolved_question": "List all products ordered by unit price.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
                {
                    "intent_type": "new_question",
                    "is_ambiguous": False,
                    "resolved_question": "List all customers.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
            ]
        )
        sql_payload = {
            "can_answer": True,
            "sql": "SELECT id FROM customers;",
            "explanation": "Lists customers.",
            "tables_used": ["customers"],
            "columns_used": ["customers.id"],
            "assumptions": [],
            "error": None,
        }
        sql_client = _mock_client_sequence([sql_payload, sql_payload])
        copilot = ConversationCopilot(
            ambiguity_detector=AmbiguityDetector(api_key="k", client=detector_client),
            sql_generator=SQLGenerator(api_key="k", client=sql_client),
        )

        # Conv 1 has a pending ambiguous question on DB A
        t_c1 = copilot.handle_message("Show best customers", self.schema_a, conversation_id="conv_1")
        self.assertEqual(t_c1.status, "clarification_needed")
        self.assertIsNotNone(copilot.get_context("conv_1", "company_a_db").pending_question)

        # Conv 2 is completely independent
        t_c2 = copilot.handle_message("List all products ordered by unit price.", self.schema_a, conversation_id="conv_2")
        self.assertEqual(t_c2.status, "sql_generated")
        self.assertIsNotNone(copilot.get_context("conv_1", "company_a_db").pending_question)

        # Switching conv_1 to DB B clears conv_1's previous pending question & turns
        t_switch = copilot.handle_message("List all customers.", self.schema_b, conversation_id="conv_1")
        self.assertEqual(t_switch.status, "sql_generated")
        ctx_after = copilot.get_context("conv_1", "company_b_db")
        self.assertEqual(ctx_after.database_name, "company_b_db")
        self.assertIsNone(ctx_after.pending_question)
        self.assertEqual(len(ctx_after.turns), 1)

    def test_disconnected_manager_returns_error(self) -> None:
        copilot = ConversationCopilot(
            ambiguity_detector=AmbiguityDetector(api_key="k", client=_mock_client_sequence([])),
            sql_generator=SQLGenerator(api_key="k", client=_mock_client_sequence([])),
        )
        mgr = DynamicDatabaseManager()
        res = copilot.handle_with_manager(mgr, "List customers")
        self.assertEqual(res.status, "error")
        self.assertEqual(res.error_category, "not_connected")


if __name__ == "__main__":
    unittest.main()
