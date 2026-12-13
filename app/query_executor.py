"""Safe read-only SQL execution service using SQLGlot validation and SQLAlchemy (Phase 5)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import OperationalError, ProgrammingError, SQLAlchemyError

from app.connection_manager import DynamicDatabaseManager
from app.sql_validator import DEFAULT_MAX_ROWS, SQLValidationResult, SQLValidator

DEFAULT_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class QueryExecutionResult:
    """Structured result returned after validating and executing a SQL query."""

    success: bool
    executed_sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    total_rows: int = 0
    execution_time_ms: float = 0.0
    error_message: str | None = None
    error_category: str | None = None


def _classify_execution_error(exc: Exception, timeout_seconds: int) -> tuple[str, str]:
    """Map database execution errors into safe, actionable categories."""
    raw = str(exc).lower()
    first_line = str(exc).splitlines()[0] if str(exc) else type(exc).__name__

    if any(
        token in raw
        for token in (
            "canceling statement due to statement timeout",
            "statement timeout",
            "query canceled",
            "timeout",
            "timed out",
        )
    ):
        return (
            "timeout",
            f"Query exceeded the {timeout_seconds}s execution timeout and was cancelled.",
        )

    if any(
        token in raw
        for token in (
            "permission denied",
            "insufficient privilege",
            "must be owner",
            "read-only transaction",
        )
    ):
        return (
            "permission_error",
            f"Database permission denied: {first_line}",
        )

    if "does not exist" in raw and "relation" in raw:
        return ("missing_table", f"Missing table: {first_line}")

    if "does not exist" in raw and "column" in raw:
        return ("missing_column", f"Missing column: {first_line}")

    if any(
        token in raw
        for token in (
            "connection refused",
            "could not connect",
            "server closed the connection",
            "connection lost",
        )
    ):
        return ("connection_error", f"Database connection error: {first_line}")

    return ("execution_error", f"Query execution failed: {first_line}")


class QueryExecutor:
    """Validates SQL via SQLValidator and executes it inside a read-only transaction."""

    def __init__(
        self,
        *,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        max_rows: int = DEFAULT_MAX_ROWS,
        require_non_superuser: bool = True,
        validator: SQLValidator | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")
        if max_rows <= 0:
            raise ValueError("max_rows must be positive.")

        self.timeout_seconds = int(timeout_seconds)
        self.max_rows = int(max_rows)
        self.require_non_superuser = require_non_superuser
        self._validator = validator or SQLValidator(max_rows=self.max_rows)

    def execute(
        self,
        sql: str,
        db_manager: DynamicDatabaseManager,
    ) -> QueryExecutionResult:
        """Validate SQL against active schema and execute in a read-only transaction."""
        if (
            not db_manager.is_connected
            or db_manager.engine is None
            or db_manager.current_schema is None
            or db_manager.current_database != db_manager.current_schema.database
        ):
            return QueryExecutionResult(
                success=False,
                error_message="No active database connection or schema context is loaded.",
                error_category="not_connected",
            )

        validation: SQLValidationResult = self._validator.validate(
            sql, db_manager.current_schema
        )
        if not validation.is_valid or not validation.validated_sql:
            return QueryExecutionResult(
                success=False,
                error_message=validation.error_message or "SQL validation failed.",
                error_category=validation.error_category or "validation_error",
            )

        safe_sql = validation.validated_sql
        engine = db_manager.engine
        dialect_name = engine.dialect.name.lower()
        started = time.perf_counter()

        try:
            with engine.connect() as conn:
                with conn.begin():
                    if dialect_name == "postgresql":
                        conn.execute(text("SET LOCAL TRANSACTION READ ONLY"))
                        timeout_ms = self.timeout_seconds * 1000
                        conn.execute(
                            text(f"SET LOCAL statement_timeout = {timeout_ms}")
                        )
                        if self.require_non_superuser:
                            is_super = conn.execute(
                                text("SELECT current_setting('is_superuser')")
                            ).scalar_one()
                            if str(is_super).lower() == "on":
                                return QueryExecutionResult(
                                    success=False,
                                    executed_sql=safe_sql,
                                    error_message="Refusing to execute query as a PostgreSQL superuser. Use a dedicated read-only role.",
                                    error_category="superuser_blocked",
                                )

                    result = conn.execute(text(safe_sql))
                    columns = list(result.keys())
                    fetched = result.fetchmany(self.max_rows)
                    rows = [dict(zip(columns, row)) for row in fetched]

                    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                    return QueryExecutionResult(
                        success=True,
                        executed_sql=safe_sql,
                        columns=columns,
                        rows=rows,
                        total_rows=len(rows),
                        execution_time_ms=elapsed_ms,
                    )
        except (OperationalError, ProgrammingError, SQLAlchemyError, TimeoutError) as exc:
            category, message = _classify_execution_error(exc, self.timeout_seconds)
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return QueryExecutionResult(
                success=False,
                executed_sql=safe_sql,
                execution_time_ms=elapsed_ms,
                error_message=message,
                error_category=category,
            )
        except Exception as exc:
            category, message = _classify_execution_error(exc, self.timeout_seconds)
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return QueryExecutionResult(
                success=False,
                executed_sql=safe_sql,
                execution_time_ms=elapsed_ms,
                error_message=message,
                error_category=category,
            )
