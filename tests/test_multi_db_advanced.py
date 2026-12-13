"""Verification tests for multi-database setup, switching, isolation, and advanced SQL."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from dotenv import load_dotenv

from app.config import load_database_config
from app.connection_manager import ConnectionParams, DynamicDatabaseManager
from app.copilot_service import CopilotSessionService
from app.query_executor import QueryExecutor
from app.sql_validator import SQLValidator

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestMultiDatabaseSuite(unittest.TestCase):
    def _ro_params(self, db_name: str) -> ConnectionParams:
        env_path = PROJECT_ROOT / ".env"
        if env_path.exists():
            load_dotenv(env_path)
        ro_user = os.getenv("COMPANY_A_RO_DB_USER")
        ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD")
        if not ro_user or not ro_pw:
            self.skipTest("COMPANY_A_RO_DB_USER/PASSWORD not configured.")
        cfg = load_database_config("company_a")
        return ConnectionParams(
            host=cfg.host,
            port=cfg.port,
            database=db_name,
            username=ro_user,
            password=ro_pw,
        )

    def test_advanced_question_bank_has_15_per_db(self) -> None:
        data = json.loads(
            (PROJECT_ROOT / "benchmarks" / "multi_db_advanced_questions.json").read_text(
                encoding="utf-8"
            )
        )
        for db in ("shopsphere_db", "food_delivery_db", "saas_business_db"):
            self.assertIn(db, data)
            self.assertGreaterEqual(len(data[db]), 15)

    def test_all_three_databases_tables_rows_fks_and_complex_queries(self) -> None:
        expected_tables = {
            "shopsphere_db": {
                "categories", "customers", "products", "inventory", "orders",
                "order_items", "payments", "shipments", "reviews", "returns",
            },
            "food_delivery_db": {
                "customers", "restaurants", "restaurant_branches", "menu_categories",
                "menu_items", "coupons", "orders", "order_items",
                "delivery_partners", "delivery_assignments", "payments",
                "refunds", "reviews",
            },
            "saas_business_db": {
                "companies", "users", "subscription_plans", "plan_features",
                "subscriptions", "invoices", "payments", "refunds",
                "usage_events", "support_tickets",
            },
        }
        complex_queries = {
            "shopsphere_db": (
                "SELECT c.name, DENSE_RANK() OVER (ORDER BY SUM(oi.line_total_inr) DESC) AS rnk, "
                "SUM(oi.line_total_inr) AS rev "
                "FROM categories c "
                "JOIN products p ON c.category_id = p.category_id "
                "JOIN order_items oi ON p.product_id = oi.product_id "
                "JOIN orders o ON oi.order_id = o.order_id "
                "WHERE o.order_status = 'delivered' "
                "GROUP BY c.category_id, c.name;"
            ),
            "food_delivery_db": (
                "SELECT r.name, COUNT(o.order_id) AS total_orders, "
                "SUM(CASE WHEN o.order_status = 'delivered' THEN 1 ELSE 0 END) AS delivered_orders "
                "FROM restaurants r "
                "JOIN restaurant_branches rb ON r.restaurant_id = rb.restaurant_id "
                "JOIN orders o ON rb.branch_id = o.branch_id "
                "GROUP BY r.restaurant_id, r.name "
                "HAVING COUNT(o.order_id) > 10 "
                "ORDER BY delivered_orders DESC;"
            ),
            "saas_business_db": (
                "SELECT sp.plan_name, COUNT(DISTINCT s.company_id) AS companies_cnt, "
                "SUM(p.amount_inr) AS total_paid_inr "
                "FROM subscription_plans sp "
                "JOIN subscriptions s ON sp.plan_id = s.plan_id "
                "JOIN invoices i ON s.subscription_id = i.subscription_id "
                "JOIN payments p ON i.invoice_id = p.invoice_id "
                "WHERE p.payment_status = 'succeeded' "
                "GROUP BY sp.plan_id, sp.plan_name "
                "ORDER BY total_paid_inr DESC;"
            ),
        }

        mgr = DynamicDatabaseManager()
        executor = QueryExecutor(timeout_seconds=10, max_rows=100, require_non_superuser=True)
        try:
            for db_name, exp_tbls in expected_tables.items():
                res = mgr.connect(self._ro_params(db_name))
                self.assertTrue(res.success, msg=f"{db_name}: {res.message}")
                self.assertEqual(set(mgr.current_schema.tables.keys()), exp_tbls)
                q_res = executor.execute(complex_queries[db_name], mgr)
                self.assertTrue(q_res.success, msg=f"{db_name} query failed: {q_res.error_message}")
                self.assertGreater(q_res.total_rows, 0)
        finally:
            mgr.disconnect()

    def test_live_switching_clears_schema_and_conversation_context(self) -> None:
        svc_user_1 = CopilotSessionService(session_id="user_1")
        svc_user_2 = CopilotSessionService(session_id="user_2")
        try:
            # User 1 connects to shopsphere_db and asks a question
            self.assertTrue(svc_user_1.connect_database(self._ro_params("shopsphere_db")).success)
            self.assertIn("shipments", svc_user_1.current_schema.tables)
            self.assertNotIn("restaurants", svc_user_1.current_schema.tables)

            # User 2 connects to food_delivery_db independently (session isolation)
            self.assertTrue(svc_user_2.connect_database(self._ro_params("food_delivery_db")).success)
            self.assertIn("restaurants", svc_user_2.current_schema.tables)
            self.assertNotIn("shipments", svc_user_2.current_schema.tables)

            # User 1 runs a read-only query, then switches to saas_business_db
            exec_res = svc_user_1.verifier._executor.execute(
                "SELECT COUNT(*) AS cnt FROM shipments;", svc_user_1.db_manager
            )
            self.assertTrue(exec_res.success)
            svc_user_1.copilot.get_context("user_1", "shopsphere_db").pending_question = "old context"

            # Switch User 1 to saas_business_db -> old schema and conversation context must vanish
            self.assertTrue(svc_user_1.connect_database(self._ro_params("saas_business_db")).success)
            self.assertEqual(svc_user_1.current_database, "saas_business_db")
            self.assertIn("support_tickets", svc_user_1.current_schema.tables)
            self.assertNotIn("shipments", svc_user_1.current_schema.tables)
            self.assertIsNone(
                svc_user_1.copilot.get_context("user_1", "saas_business_db").pending_question
            )
            self.assertEqual(len(svc_user_1.history), 0)

            # Old SQL from shopsphere_db ('shipments') must now be rejected against saas_business_db
            val_res = SQLValidator().validate(
                "SELECT COUNT(*) FROM shipments;", svc_user_1.current_schema
            )
            self.assertFalse(val_res.is_valid)
            self.assertEqual(val_res.error_category, "missing_table")
        finally:
            svc_user_1.disconnect_database()
            svc_user_2.disconnect_database()


if __name__ == "__main__":
    unittest.main()
