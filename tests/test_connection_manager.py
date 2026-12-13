"""Basic unit and integration tests for Phase 2 DynamicDatabaseManager."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)
from sqlalchemy.exc import OperationalError

from app.config import DatabaseConfig, load_database_config
from app.connection_manager import (
    ConnectionParams,
    DynamicDatabaseManager,
    classify_connection_error,
)


def _make_sample_sqlite_engine(database_kind: str):
    """Create an isolated in-memory SQLite engine with a distinct schema."""
    engine = create_engine("sqlite:///:memory:", future=True)
    metadata = MetaData()

    if database_kind == "db_a":
        Table(
            "departments",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("name", String(100), nullable=False),
        )
        Table(
            "employees",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("department_id", Integer, ForeignKey("departments.id"), nullable=False),
            Column("full_name", String(120), nullable=False),
        )
    else:
        Table(
            "customers",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("email", String(180), nullable=False),
        )
        Table(
            "orders",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("customer_id", Integer, ForeignKey("customers.id"), nullable=False),
            Column("status", String(30), nullable=False),
        )

    metadata.create_all(engine)
    return engine


class TestConnectionParams(unittest.TestCase):
    def test_password_hidden_from_repr_and_summary(self) -> None:
        secret = "Sup3rS3cret!Pass"
        params = ConnectionParams(
            host="localhost",
            port=5432,
            database="company_a_db",
            username="postgres",
            password=secret,
        )
        self.assertNotIn(secret, repr(params))
        self.assertNotIn(secret, params.safe_summary())
        self.assertEqual(params.build_url().drivername, "postgresql+psycopg")

    def test_from_phase1_database_config(self) -> None:
        cfg = DatabaseConfig(
            company_id="company_a",
            host="localhost",
            port=5432,
            database="company_a_db",
            username="postgres",
            password="placeholder_password",
        )
        params = ConnectionParams.from_database_config(cfg)
        self.assertEqual(params.database, "company_a_db")
        self.assertNotIn("placeholder_password", cfg.safe_summary())


class TestErrorClassification(unittest.TestCase):
    def setUp(self) -> None:
        self.params = ConnectionParams(
            host="localhost",
            port=5432,
            database="missing_db",
            username="bad_user",
            password="VerySecretPassword",
            connect_timeout=3,
        )

    def test_invalid_credentials(self) -> None:
        err = OperationalError("stmt", {}, Exception('password authentication failed for user "bad_user"'))
        res = classify_connection_error(err, self.params)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "invalid_credentials")
        self.assertNotIn(self.params.password, res.message)

    def test_missing_database(self) -> None:
        err = OperationalError("stmt", {}, Exception('database "missing_db" does not exist'))
        res = classify_connection_error(err, self.params)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "missing_database")

    def test_server_unavailable(self) -> None:
        err = OperationalError("stmt", {}, Exception("connection refused"))
        res = classify_connection_error(err, self.params)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "server_unavailable")

    def test_timeout(self) -> None:
        err = OperationalError("stmt", {}, Exception("connection timeout expired"))
        res = classify_connection_error(err, self.params)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "timeout")

    def test_fallback_scrubs_password(self) -> None:
        err = Exception(f"unexpected failure using {self.params.password}")
        res = classify_connection_error(err, self.params)
        self.assertFalse(res.success)
        self.assertEqual(res.error_category, "connection_error")
        self.assertNotIn(self.params.password, res.message)


class TestDynamicDatabaseManager(unittest.TestCase):
    def test_test_connection_does_not_change_active_state(self) -> None:
        manager = DynamicDatabaseManager(
            engine_factory=lambda _p: _make_sample_sqlite_engine("db_a")
        )
        params = ConnectionParams("localhost", 5432, "db_a", "postgres", "pw")
        res = manager.test_connection(params)
        self.assertTrue(res.success)
        self.assertFalse(manager.is_connected)
        self.assertIsNone(manager.current_schema)

    def test_inspect_schema_and_switch_clears_previous_context(self) -> None:
        engines = {
            "db_a": _make_sample_sqlite_engine("db_a"),
            "db_b": _make_sample_sqlite_engine("db_b"),
        }
        manager = DynamicDatabaseManager(
            engine_factory=lambda p: engines[p.database]
        )

        params_a = ConnectionParams("localhost", 5432, "db_a", "postgres", "pw_a")
        res_a = manager.connect(params_a, schema_name=None)
        self.assertTrue(res_a.success)
        self.assertTrue(manager.is_connected)
        self.assertEqual(manager.current_database, "db_a")

        schema_a = manager.current_schema
        self.assertIsNotNone(schema_a)
        assert schema_a is not None
        self.assertEqual(sorted(schema_a.tables.keys()), ["departments", "employees"])
        self.assertEqual(schema_a.tables["employees"].primary_keys, ["id"])
        self.assertEqual(
            [c.name for c in schema_a.tables["employees"].columns],
            ["id", "department_id", "full_name"],
        )
        self.assertEqual(len(schema_a.relationships), 1)
        self.assertEqual(schema_a.relationships[0]["from_table"], "employees")
        self.assertEqual(schema_a.relationships[0]["to_table"], "departments")

        # Switch to db_b and verify db_a schema context is completely replaced
        params_b = ConnectionParams("localhost", 5432, "db_b", "postgres", "pw_b")
        res_b = manager.connect(params_b, schema_name=None)
        self.assertTrue(res_b.success)
        self.assertEqual(manager.current_database, "db_b")

        schema_b = manager.current_schema
        self.assertIsNotNone(schema_b)
        assert schema_b is not None
        self.assertEqual(sorted(schema_b.tables.keys()), ["customers", "orders"])
        self.assertNotIn("departments", schema_b.tables)
        self.assertNotIn("employees", schema_b.tables)
        self.assertEqual(schema_b.relationships[0]["from_table"], "orders")
        self.assertEqual(schema_b.relationships[0]["to_table"], "customers")

        manager.disconnect()
        self.assertFalse(manager.is_connected)
        self.assertIsNone(manager.current_schema)

    def test_failed_switch_clears_previous_context(self) -> None:
        good_engine = _make_sample_sqlite_engine("db_a")

        def factory(params: ConnectionParams):
            if params.database == "db_bad":
                bad_engine = MagicMock()
                bad_engine.connect.side_effect = OperationalError(
                    "stmt", {}, Exception('database "db_bad" does not exist')
                )
                return bad_engine
            return good_engine

        manager = DynamicDatabaseManager(engine_factory=factory)
        res_ok = manager.connect(
            ConnectionParams("localhost", 5432, "db_a", "postgres", "pw"),
            schema_name=None,
        )
        self.assertTrue(res_ok.success)
        self.assertIsNotNone(manager.current_schema)

        res_fail = manager.connect(
            ConnectionParams("localhost", 5432, "db_bad", "postgres", "pw"),
            schema_name=None,
        )
        self.assertFalse(res_fail.success)
        self.assertEqual(res_fail.error_category, "missing_database")
        self.assertFalse(manager.is_connected)
        self.assertIsNone(manager.current_database)
        self.assertIsNone(manager.current_schema)


class TestLocalPostgresIntegration(unittest.TestCase):
    def test_live_company_a_connection_and_schema(self) -> None:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if not env_path.exists() and not os.getenv("COMPANY_A_DB_PASSWORD"):
            self.skipTest(
                "No .env file or COMPANY_A_DB_PASSWORD set; skipping live PostgreSQL test."
            )

        cfg = load_database_config("company_a")
        params = ConnectionParams.from_database_config(cfg)
        manager = DynamicDatabaseManager()
        try:
            res = manager.connect(params)
            self.assertTrue(res.success, msg=res.message)
            schema = manager.current_schema
            self.assertIsNotNone(schema)
            assert schema is not None
            self.assertGreater(len(schema.tables), 0)
        finally:
            manager.disconnect()


if __name__ == "__main__":
    unittest.main()
