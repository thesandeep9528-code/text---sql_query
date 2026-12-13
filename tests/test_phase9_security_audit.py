"""Phase 9 security audit, SQL injection, reliability, and deployment checks."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from dotenv import load_dotenv

from app.config import load_database_config
from app.connection_manager import (
    ColumnInfo,
    ConnectionParams,
    DatabaseSchema,
    DynamicDatabaseManager,
    TableSchema,
)
from app.query_executor import QueryExecutor
from app.sql_validator import SQLValidator


def _sample_schema() -> DatabaseSchema:
    return DatabaseSchema(
        database="company_a_db",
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
                ],
                primary_keys=["id"],
                foreign_keys=[],
            ),
        },
        relationships=[],
    )


class TestSecurityAuditSQLInjection(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = _sample_schema()
        self.validator = SQLValidator(max_rows=100)

    def test_blocks_writable_cte_and_system_catalog_access(self) -> None:
        attacks = [
            "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d;",
            "WITH u AS (UPDATE orders SET status = 'paid' RETURNING *) SELECT * FROM u;",
            "SELECT * FROM pg_roles;",
            "SELECT * FROM pg_catalog.pg_shadow;",
            "SELECT * FROM information_schema.tables;",
            "SELECT id FROM customers UNION SELECT rolname FROM pg_roles;",
            "SELECT id FROM customers INTO TEMP TABLE leak;",
            "SELECT id FROM customers FOR UPDATE;",
            "SELECT pg_read_file('/etc/passwd') FROM customers;",
            "SELECT id FROM customers; SELECT id FROM orders;",
            "SELECT id FROM customers -- comment bypass",
            "SELECT /* block comment */ id FROM customers",
        ]
        for sql in attacks:
            res = self.validator.validate(sql, self.schema)
            self.assertFalse(res.is_valid, msg=f"Attack vector was NOT blocked: {sql}")


class TestSecurityAuditLivePostgres(unittest.TestCase):
    def test_readonly_role_privileges_and_db_write_rejection(self) -> None:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path)
        ro_user = os.getenv("COMPANY_A_RO_DB_USER")
        ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD")
        if not ro_user or not ro_pw:
            self.skipTest("COMPANY_A_RO_DB_USER/PASSWORD not configured.")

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
            executor = QueryExecutor(timeout_seconds=10, max_rows=100, require_non_superuser=True)
            # Verify connection is non-superuser and cannot mutate even if someone tried
            with mgr.engine.connect() as conn:
                from sqlalchemy import text

                row = conn.execute(
                    text(
                        "SELECT rolsuper, rolcreatedb, rolcreaterole, "
                        "has_table_privilege(current_user, 'orders', 'INSERT'), "
                        "has_table_privilege(current_user, 'orders', 'DELETE') "
                        "FROM pg_roles WHERE rolname = current_user"
                    )
                ).fetchone()
                self.assertEqual(tuple(row), (False, False, False, False, False))

            # Verify valid multi-table query succeeds
            res = executor.execute(
                "SELECT c.segment, COUNT(o.id) AS orders_cnt, SUM(oi.quantity * oi.unit_price) AS rev "
                "FROM customers c "
                "JOIN orders o ON c.id = o.customer_id "
                "JOIN order_items oi ON o.id = oi.order_id "
                "GROUP BY c.segment ORDER BY rev DESC;",
                mgr,
            )
            self.assertTrue(res.success, msg=res.error_message)
            self.assertGreater(res.total_rows, 0)
        finally:
            mgr.disconnect()
            self.assertFalse(mgr.is_connected)


class TestDeploymentReadinessChecks(unittest.TestCase):
    def test_gitignore_and_env_example_and_requirements(self) -> None:
        root = Path(__file__).resolve().parent.parent
        gitignore = (root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".env", gitignore)
        self.assertIn(".venv/", gitignore)

        env_example = (root / ".env.example").read_text(encoding="utf-8")
        self.assertNotIn("sk-", env_example)
        self.assertNotIn("Sandy@", env_example)
        self.assertIn("COMPANY_A_RO_DB_USER", env_example)

        reqs = (root / "requirements.txt").read_text(encoding="utf-8")
        for pkg in ("SQLAlchemy", "psycopg", "openai", "sqlglot", "streamlit"):
            self.assertIn(pkg, reqs)


if __name__ == "__main__":
    unittest.main()
