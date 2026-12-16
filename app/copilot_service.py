"""Session-isolated backend integration service for Streamlit frontend (Phase 8)."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.ambiguity_detector import AmbiguityDetector
from app.answer_verifier import AnswerVerifier, VerificationReport
from app.connection_manager import (
    ConnectionParams,
    ConnectionTestResult,
    DatabaseSchema,
    DynamicDatabaseManager,
)
from app.conversation_manager import ConversationCopilot
from app.query_executor import QueryExecutor
from app.schema_guard import check_database_mismatch, mismatch_message
from app.sql_generator import SQLGenerator
from app.sql_validator import SQLValidator


def _looks_like_missing_schema(issues: list[str]) -> bool:
    """True when verifier issues show the SQL needs tables/columns of another DB."""
    markers = (
        "does not exist in database",
        "does not exist on table",
        "does not exist in referenced tables",
    )
    return any(marker in issue.lower() for issue in issues for marker in markers)


@dataclass(frozen=True)
class QueryHistoryEntry:
    """Safe, credential-free record of one user query in a session."""

    timestamp_utc: str
    database_name: str
    question: str
    status: str
    sql: str | None = None
    row_count: int = 0
    execution_time_ms: float = 0.0
    error_message: str | None = None


@dataclass(frozen=True)
class CopilotResponse:
    """Combined Phase 3-6 response returned to the Streamlit UI."""

    status: str  # "checks_passed" | "warning" | "clarification_needed" | "cannot_determine" | "failed"
    user_question: str
    resolved_question: str | None = None
    intent_type: str = "new_question"
    generated_sql: str | None = None
    explanation: str = ""
    tables_used: list[str] = field(default_factory=list)
    columns_used: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    clarification_questions: list[str] = field(default_factory=list)
    ambiguity_reason: str | None = None
    verification_report: VerificationReport | None = None
    error_message: str | None = None
    toast_message: str | None = None


class CopilotSessionService:
    """Isolated per-session coordinator integrating Phases 2 through 6."""

    def __init__(
        self,
        *,
        session_id: str | None = None,
        db_manager: DynamicDatabaseManager | None = None,
        detector: AmbiguityDetector | None = None,
        generator: SQLGenerator | None = None,
        validator: SQLValidator | None = None,
        executor: QueryExecutor | None = None,
        verifier: AnswerVerifier | None = None,
        timeout_seconds: int = 10,
        max_rows: int = 1000,
    ) -> None:
        self.session_id = session_id or uuid.uuid4().hex
        self.db_manager = db_manager or DynamicDatabaseManager()
        self._validator = validator or SQLValidator(max_rows=max_rows)
        self._executor = executor or QueryExecutor(
            timeout_seconds=timeout_seconds,
            max_rows=max_rows,
            require_non_superuser=True,
            validator=self._validator,
        )
        self._detector = detector or AmbiguityDetector()
        self._generator = generator or SQLGenerator()
        self.copilot = ConversationCopilot(
            ambiguity_detector=self._detector,
            sql_generator=self._generator,
        )
        self.verifier = verifier or AnswerVerifier(
            validator=self._validator,
            executor=self._executor,
            ambiguity_detector=self._detector,
            sql_generator=self._generator,
        )
        self.history: list[QueryHistoryEntry] = []
        self.chat_log: list[dict[str, Any]] = []

    @property
    def is_connected(self) -> bool:
        return self.db_manager.is_connected

    @property
    def current_database(self) -> str | None:
        return self.db_manager.current_database

    @property
    def current_connection_summary(self) -> str | None:
        return self.db_manager.current_connection_summary

    @property
    def current_schema(self) -> DatabaseSchema | None:
        return self.db_manager.current_schema

    def test_connection(self, params: ConnectionParams) -> ConnectionTestResult:
        """Test PostgreSQL connectivity without altering active session state."""
        return self.db_manager.test_connection(params)

    def connect_database(self, params: ConnectionParams) -> ConnectionTestResult:
        """Switch/connect to a database, clearing previous schema and conversation context."""
        self.copilot.reset_conversation(self.session_id)
        self.history.clear()
        self.chat_log.clear()
        return self.db_manager.connect(params)

    def disconnect_database(self) -> None:
        """Disconnect and clear all session schema, conversation, and query history."""
        self.copilot.reset_conversation(self.session_id)
        self.history.clear()
        self.chat_log.clear()
        self.db_manager.disconnect()

    def clear_conversation(self) -> None:
        """Reset conversation context while preserving the active database connection."""
        self.copilot.reset_conversation(self.session_id)
        self.chat_log.clear()

    def _available_tables_suffix(self) -> str:
        """List tables of the selected database so wrong-database errors are obvious."""
        schema = self.db_manager.current_schema
        if schema is None or not schema.tables:
            return ""
        names = sorted(schema.tables.keys())
        shown = ", ".join(names[:15])
        if len(names) > 15:
            shown += ", …"
        return f" Tables available in selected database '{schema.database}': {shown}."

    def _mismatch_error(self, requirement: str, detail: str | None = None) -> str:
        """Cross-database error naming the selected database and its tables."""
        base = mismatch_message(
            self.db_manager.current_database or "", requirement, detail=detail
        )
        return base + self._available_tables_suffix()

    def ask(self, question: str) -> CopilotResponse:
        """Run Phase 4 -> Phase 3 -> Phase 5 -> Phase 6 for one user question."""
        cleaned = (question or "").strip()
        if not self.db_manager.is_connected or self.db_manager.current_schema is None:
            return CopilotResponse(
                status="failed",
                user_question=cleaned,
                error_message="Connect to a PostgreSQL database first.",
            )

        # Empty database (common on Streamlit Cloud when the Neon default
        # database 'neondb' is selected): nothing can be answered from it.
        if not self.db_manager.current_schema.tables:
            resp = CopilotResponse(
                status="cannot_determine",
                user_question=cleaned,
                toast_message=(
                    f"Selected database '{self.db_manager.current_database}' has no tables. "
                    "Please switch to a seeded database."
                ),
                error_message=(
                    f"Selected database '{self.db_manager.current_database}' has no tables, "
                    "so no question can be answered from it. On Neon, 'neondb' is the default "
                    "empty database — connect to a seeded database instead, such as "
                    "company_a_db, food_delivery_db, shopsphere_db or saas_business_db, "
                    "and make sure its schema and seed data were created on the remote server."
                ),
            )
            self._record_turn(resp)
            return resp

        # Cross-database guard: a question belonging to another database
        # gets an error only -- no SQL generation, no execution, no result.
        guard = check_database_mismatch(cleaned, self.db_manager.current_schema)
        if guard.is_mismatch:
            resp = CopilotResponse(
                status="cannot_determine",
                user_question=cleaned,
                toast_message=guard.toast_message,
                error_message=(
                    guard.message
                    or "This question does not belong to the selected database."
                )
                + self._available_tables_suffix(),
            )
            self._record_turn(resp)
            return resp

        turn = self.copilot.handle_with_manager(
            self.db_manager,
            cleaned,
            conversation_id=self.session_id,
        )

        if turn.status == "clarification_needed":
            resp = CopilotResponse(
                status="clarification_needed",
                user_question=cleaned,
                intent_type=turn.intent_type,
                clarification_questions=turn.clarification_questions,
                ambiguity_reason=turn.ambiguity_reason,
            )
            self._record_turn(resp)
            return resp

        if turn.status == "error" or turn.sql_result is None or not turn.sql_result.sql:
            status = (
                "cannot_determine"
                if turn.error_category == "schema_mismatch"
                else "failed"
            )
            err_detail = turn.error_message or "SQL generation failed."
            if status == "cannot_determine":
                err_detail = self._mismatch_error(
                    "the tables/columns required by this question",
                    detail=err_detail,
                )
            resp = CopilotResponse(
                status=status,
                user_question=cleaned,
                resolved_question=turn.resolved_question,
                intent_type=turn.intent_type,
                error_message=err_detail,
            )
            self._record_turn(resp)
            return resp

        sql_res = turn.sql_result
        resolved_q = turn.resolved_question or cleaned

        # If the generated SQL references tables of another database, reject
        # it here: error only, and never let self-correction remap the
        # question onto unrelated tables of the selected database.
        pre_validation = self._validator.validate(
            sql_res.sql, self.db_manager.current_schema
        )
        if (
            not pre_validation.is_valid
            and pre_validation.error_category == "missing_table"
        ):
            resp = CopilotResponse(
                status="cannot_determine",
                user_question=cleaned,
                resolved_question=resolved_q,
                intent_type=turn.intent_type,
                error_message=self._mismatch_error(
                    "the tables required by this question",
                    detail=pre_validation.error_message,
                ),
            )
            self._record_turn(resp)
            return resp

        report = self.verifier.verify_sql_and_execute(
            resolved_q,
            sql_res.sql,
            self.db_manager,
        )

        exec_res = report.final_execution_result
        final_sql = report.final_sql or sql_res.sql
        err_msg = None
        if report.overall_status in ("failed", "cannot_determine"):
            err_msg = "; ".join(report.detected_issues) or (
                exec_res.error_message if exec_res else "Verification failed."
            )

        # Cross-database outcome: strip every trace of SQL/result so the UI
        # shows only the error (no query, no rows, no correction attempts).
        if report.overall_status == "cannot_determine" or (
            report.overall_status == "failed" and _looks_like_missing_schema(report.detected_issues)
        ):
            resp = CopilotResponse(
                status="cannot_determine",
                user_question=cleaned,
                resolved_question=resolved_q,
                intent_type=turn.intent_type,
                error_message=self._mismatch_error(
                    "the tables/columns required by this question",
                    detail=err_msg,
                ),
            )
            self._record_turn(resp)
            return resp

        resp = CopilotResponse(
            status=report.overall_status,
            user_question=cleaned,
            resolved_question=resolved_q,
            intent_type=turn.intent_type,
            generated_sql=final_sql,
            explanation=sql_res.explanation,
            tables_used=sql_res.tables_used,
            columns_used=sql_res.columns_used,
            assumptions=sql_res.assumptions,
            verification_report=report,
            error_message=err_msg,
        )
        self._record_turn(resp)
        return resp

    def _record_turn(self, resp: CopilotResponse) -> None:
        exec_res = (
            resp.verification_report.final_execution_result
            if resp.verification_report
            else None
        )
        self.chat_log.append(
            {
                "question": resp.user_question,
                "response": resp,
            }
        )
        self.history.insert(
            0,
            QueryHistoryEntry(
                timestamp_utc=dt.datetime.now(dt.timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S UTC"
                ),
                database_name=self.db_manager.current_database or "",
                question=resp.user_question,
                status=resp.status,
                sql=resp.generated_sql,
                row_count=exec_res.total_rows if exec_res else 0,
                execution_time_ms=exec_res.execution_time_ms if exec_res else 0.0,
                error_message=resp.error_message,
            ),
        )
