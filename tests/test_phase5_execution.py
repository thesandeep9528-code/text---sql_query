"""Unit and live PostgreSQL integration tests for Phase 5 SQL safety and execution."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    text,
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
from app.query_executor import QueryExecutor
from app.sql_validator import SQLValidator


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
                    ColumnInfo("city", "TEXT", False),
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
                ],
                primary_keys=["id"],
                foreign_keys=[
                    ForeignKeyInfo(("customer_id",), "customers", ("id",))
                ],
            ),
        },
        relationships=[],
    )


def _make_sqlite_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    md = MetaData()
    customers = Table(
        "customers",
        md,
        Column("id", Integer, primary_key=True),
        Column("full_name", String(100), nullable=False),
        Column("city", String(50), nullable=False),
    )
    orders = Table(
        "orders",
        md,
        Column("id", Integer, primary_key=True),
        Column("customer_id", Integer, ForeignKey("customers.id"), nullable=False),
        Column("amount", Integer, nullable=False),
    )
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            customers.insert(),
            [
                {"id": 1, "full_name": "Alice", "city": "Bengaluru"},
                {"id": 2, "full_name": "Bob", "city": "Mumbai"},
                {"id": 3, "full_name": "Cara", "city": "Delhi"},
            ],
        )
        conn.execute(
            orders.insert(),
            [
                {"id": 10, "customer_id": 1, "amount": 500},
                {"id": 11, "customer_id": 1, "amount": 700},
                {"id": 12, "customer_id": 2, "amount": 300},
            ],
        )
    return engine


class TestSQLValidator(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = _make_schema()
        self.validator = SQLValidator(max_rows=100)

    def test_allows_select_join_aggregation_subquery_and_cte(self) -> None:
        queries = [
            "SELECT id, full_name FROM customers WHERE city = 'Bengaluru' ORDER BY id;",
            "SELECT c.full_name, SUM(o.amount) AS total FROM customers c JOIN orders o ON c.id = o.customer_id GROUP BY c.id, c.full_name HAVING SUM(o.amount) > 400;",
            "SELECT full_name FROM customers WHERE id IN (SELECT customer_id FROM orders WHERE amount >= 500);",
            "WITH big_orders AS (SELECT customer_id, amount FROM orders WHERE amount >= 500) SELECT c.full_name, b.amount FROM customers c JOIN big_orders b ON c.id = b.customer_id;",
        ]
        for sql in queries:
            res = self.validator.validate(sql, self.schema)
            self.assertTrue(res.is_valid, msg=f"Should allow: {sql} -> {res.error_message}")
            self.assertIn("LIMIT", (res.validated_sql or "").upper())

    def test_blocks_dml_ddl_and_unsafe_statements(self) -> None:
        unsafe = [
            ("INSERT INTO customers (id, full_name, city) VALUES (9, 'X', 'Y');", "forbidden_statement"),
            ("UPDATE customers SET city = 'Pune' WHERE id = 1;", "forbidden_statement"),
            ("DELETE FROM orders WHERE id = 10;", "forbidden_statement"),
            ("DROP TABLE customers;", "forbidden_statement"),
            ("ALTER TABLE customers ADD COLUMN phone TEXT;", "forbidden_statement"),
            ("TRUNCATE TABLE orders;", "forbidden_statement"),
            ("CREATE TABLE evil (id INT);", "forbidden_statement"),
            ("SELECT id FROM customers; DROP TABLE customers;", "multiple_statements"),
            ("SELECT id FROM customers -- bypass", "forbidden_comment"),
            ("SELECT /* bypass */ id FROM customers", "forbidden_comment"),
            ("SELECT pg_sleep(5) FROM customers;", "forbidden_function"),
        ]
        for sql, expected_cat in unsafe:
            res = self.validator.validate(sql, self.schema)
            self.assertFalse(res.is_valid, msg=f"Should block: {sql}")
            self.assertEqual(res.error_category, expected_cat, msg=f"Wrong category for: {sql}")

    def test_allows_comment_like_text_inside_string_literal(self) -> None:
        res = self.validator.validate(
            "SELECT id FROM customers WHERE full_name = 'a--b /*c*/';",
            self.schema,
        )
        self.assertTrue(res.is_valid, msg=res.error_message)

    def test_rejects_missing_table_and_missing_column(self) -> None:
        res_tbl = self.validator.validate("SELECT id FROM invoices;", self.schema)
        self.assertFalse(res_tbl.is_valid)
        self.assertEqual(res_tbl.error_category, "missing_table")

        res_col = self.validator.validate("SELECT phone FROM customers;", self.schema)
        self.assertFalse(res_col.is_valid)
        self.assertEqual(res_col.error_category, "missing_column")


class TestQueryExecutorUnit(unittest.TestCase):
    def test_executes_safe_query_and_enforces_row_limit(self) -> None:
        mgr = DynamicDatabaseManager(engine_factory=lambda _p: _make_sqlite_db())
        conn_res = mgr.connect(
            ConnectionParams("localhost", 5432, "test_db", "ro_user", "pw"),
            schema_name=None,
        )
        self.assertTrue(conn_res.success)

        executor = QueryExecutor(timeout_seconds=10, max_rows=2, require_non_superuser=False)
        res = executor.execute("SELECT id, full_name FROM customers ORDER BY id;", mgr)
        self.assertTrue(res.success, msg=res.error_message)
        self.assertEqual(res.total_rows, 2)
        self.assertEqual(res.columns, ["id", "full_name"])
        self.assertEqual([r["full_name"] for r in res.rows], ["Alice", "Bob"])

        # Unsafe query is blocked before execution
        blocked = executor.execute("DELETE FROM customers WHERE id = 1;", mgr)
        self.assertFalse(blocked.success)
        self.assertEqual(blocked.error_category, "forbidden_statement")

        # Disconnect clears context
        mgr.disconnect()
        after_disc = executor.execute("SELECT id FROM customers;", mgr)
        self.assertFalse(after_disc.success)
        self.assertEqual(after_disc.error_category, "not_connected")


class TestLivePostgresPhase5(unittest.TestCase):
    def _get_ro_params(self) -> ConnectionParams:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
        ro_user = os.getenv("COMPANY_A_RO_DB_USER")
        ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD")
        if not ro_user or not ro_pw:
            self.skipTest("COMPANY_A_RO_DB_USER/PASSWORD not configured; skipping live Phase 5 PG tests.")
        cfg = load_database_config("company_a")
        return ConnectionParams(
            host=cfg.host,
            port=cfg.port,
            database=cfg.database,
            username=ro_user,
            password=ro_pw,
        )

    def test_live_safe_queries_and_row_limit(self) -> None:
        params = self._get_ro_params()
        mgr = DynamicDatabaseManager()
        try:
            self.assertTrue(mgr.connect(params).success)
            executor = QueryExecutor(timeout_seconds=10, max_rows=3, require_non_superuser=True)

            # 1. SELECT + LIMIT enforcement (order_items has 11 rows, capped at 3)
            r_sel = executor.execute("SELECT id, sku, unit_price FROM products ORDER BY id;", mgr)
            self.assertTrue(r_sel.success, msg=r_sel.error_message)
            self.assertEqual(r_sel.total_rows, 3)

            # 2. JOIN + Aggregation
            r_agg = executor.execute(
                "SELECT c.full_name, SUM(oi.quantity * oi.unit_price) AS revenue "
                "FROM customers c "
                "JOIN orders o ON c.id = o.customer_id "
                "JOIN order_items oi ON o.id = oi.order_id "
                "WHERE o.status = 'paid' "
                "GROUP BY c.id, c.full_name "
                "ORDER BY revenue DESC;",
                mgr,
            )
            self.assertTrue(r_agg.success, msg=r_agg.error_message)
            self.assertGreater(r_agg.total_rows, 0)
            self.assertEqual(r_agg.columns, ["full_name", "revenue"])

            # 3. Subquery
            r_sub = executor.execute(
                "SELECT full_name, salary FROM employees "
                "WHERE salary > (SELECT AVG(salary) FROM employees) "
                "ORDER BY salary DESC;",
                mgr,
            )
            self.assertTrue(r_sub.success, msg=r_sub.error_message)
            self.assertGreater(r_sub.total_rows, 0)

            # 4. Unsafe blocked
            r_drop = executor.execute("DROP TABLE orders;", mgr)
            self.assertFalse(r_drop.success)
            self.assertEqual(r_drop.error_category, "forbidden_statement")
        finally:
            mgr.disconnect()

    def test_live_timeout_enforcement(self) -> None:
        params = self._get_ro_params()
        mgr = DynamicDatabaseManager()
        try:
            self.assertTrue(mgr.connect(params).success)
            executor = QueryExecutor(timeout_seconds=1, max_rows=10, require_non_superuser=True)
            heavy_sql = (
                "SELECT COUNT(*) AS cnt FROM customers c1 "
                "CROSS JOIN customers c2 CROSS JOIN customers c3 "
                "CROSS JOIN customers c4 CROSS JOIN customers c5 "
                "CROSS JOIN customers c6 CROSS JOIN customers c7 "
                "CROSS JOIN customers c8 CROSS JOIN customers c9 "
                "CROSS JOIN customers c10;"
            )
            res = executor.execute(heavy_sql, mgr)
            self.assertFalse(res.success)
            self.assertEqual(res.error_category, "timeout")
        finally:
            mgr.disconnect()

    def test_blocks_superuser_execution(self) -> None:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if not env_path.exists() and not os.getenv("COMPANY_A_DB_PASSWORD"):
            self.skipTest("No .env configured; skipping superuser guard test.")
        cfg = load_database_config("company_a")
        mgr = DynamicDatabaseManager()
        try:
            self.assertTrue(mgr.connect(ConnectionParams.from_database_config(cfg)).success)
            executor = QueryExecutor(timeout_seconds=10, max_rows=10, require_non_superuser=True)
            res = executor.execute("SELECT id, name FROM departments;", mgr)
            self.assertFalse(res.success)
            self.assertEqual(res.error_category, "superuser_blocked")
        finally:
            mgr.disconnect()


if __name__ == "__main__":
    unittest.main()
