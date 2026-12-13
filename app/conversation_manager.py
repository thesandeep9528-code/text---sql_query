"""Conversation context manager integrating ambiguity detection and SQL generation (Phase 4)."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.ambiguity_detector import (
    AmbiguityAnalysisResult,
    AmbiguityDetector,
    ConversationTurn,
)
from app.connection_manager import DatabaseSchema, DynamicDatabaseManager
from app.sql_generator import SQLGenerationResult, SQLGenerator


@dataclass
class ConversationContext:
    """Isolated conversation state bound to a single conversation and database."""

    conversation_id: str
    database_name: str
    turns: list[ConversationTurn] = field(default_factory=list)
    pending_question: str | None = None

    def clear(self) -> None:
        self.turns.clear()
        self.pending_question = None


@dataclass(frozen=True)
class CopilotTurnResult:
    """Result of handling one conversational user message."""

    status: str  # "clarification_needed" | "sql_generated" | "error"
    conversation_id: str
    database_name: str
    intent_type: str = "new_question"
    resolved_question: str | None = None
    ambiguity_reason: str | None = None
    clarification_questions: list[str] = field(default_factory=list)
    sql_result: SQLGenerationResult | None = None
    error_message: str | None = None
    error_category: str | None = None


class ConversationCopilot:
    """Coordinates ambiguity detection, follow-up context, and Phase 3 SQL generation."""

    def __init__(
        self,
        *,
        ambiguity_detector: AmbiguityDetector | None = None,
        sql_generator: SQLGenerator | None = None,
    ) -> None:
        self._detector = ambiguity_detector or AmbiguityDetector()
        self._generator = sql_generator or SQLGenerator()
        self._contexts: dict[str, ConversationContext] = {}

    def get_context(
        self, conversation_id: str, database_name: str
    ) -> ConversationContext:
        """Return context for conversation_id, resetting if the database changed."""
        conv_key = (conversation_id or "default").strip() or "default"
        db_name = (database_name or "").strip()

        existing = self._contexts.get(conv_key)
        if existing is None or existing.database_name != db_name:
            ctx = ConversationContext(
                conversation_id=conv_key,
                database_name=db_name,
            )
            self._contexts[conv_key] = ctx
            return ctx
        return existing

    def reset_conversation(self, conversation_id: str = "default") -> None:
        """Clear stored turns and pending ambiguity for a conversation."""
        conv_key = (conversation_id or "default").strip() or "default"
        self._contexts.pop(conv_key, None)

    def clear_all(self) -> None:
        """Clear all conversation contexts."""
        self._contexts.clear()

    def handle_message(
        self,
        user_message: str,
        schema: DatabaseSchema,
        *,
        conversation_id: str = "default",
    ) -> CopilotTurnResult:
        """Process a user message: detect ambiguity or resolve follow-up, then generate SQL."""
        if schema is None or not schema.tables:
            return CopilotTurnResult(
                status="error",
                conversation_id=conversation_id,
                database_name=schema.database if schema else "",
                error_message="No active database schema is loaded.",
                error_category="empty_schema",
            )

        ctx = self.get_context(conversation_id, schema.database)

        analysis: AmbiguityAnalysisResult = self._detector.analyze(
            user_message,
            schema,
            history=ctx.turns,
            pending_question=ctx.pending_question,
        )

        if not analysis.success:
            return CopilotTurnResult(
                status="error",
                conversation_id=ctx.conversation_id,
                database_name=ctx.database_name,
                error_message=analysis.error_message,
                error_category=analysis.error_category,
            )

        if analysis.is_ambiguous:
            ctx.pending_question = (
                f"{ctx.pending_question} ({user_message.strip()})"
                if ctx.pending_question
                else user_message.strip()
            )
            ctx.turns.append(
                ConversationTurn(
                    user_message=user_message.strip(),
                    clarification_asked="; ".join(analysis.clarification_questions),
                )
            )
            return CopilotTurnResult(
                status="clarification_needed",
                conversation_id=ctx.conversation_id,
                database_name=ctx.database_name,
                intent_type=analysis.intent_type,
                ambiguity_reason=analysis.ambiguity_reason,
                clarification_questions=analysis.clarification_questions,
            )

        resolved_question = analysis.resolved_question or user_message.strip()
        sql_result = self._generator.generate_sql(resolved_question, schema)

        if not sql_result.success:
            return CopilotTurnResult(
                status="error",
                conversation_id=ctx.conversation_id,
                database_name=ctx.database_name,
                intent_type=analysis.intent_type,
                resolved_question=resolved_question,
                sql_result=sql_result,
                error_message=sql_result.error_message,
                error_category=sql_result.error_category,
            )

        ctx.pending_question = None
        ctx.turns.append(
            ConversationTurn(
                user_message=user_message.strip(),
                resolved_question=resolved_question,
                generated_sql=sql_result.sql,
            )
        )

        return CopilotTurnResult(
            status="sql_generated",
            conversation_id=ctx.conversation_id,
            database_name=ctx.database_name,
            intent_type=analysis.intent_type,
            resolved_question=resolved_question,
            sql_result=sql_result,
        )

    def handle_with_manager(
        self,
        db_manager: DynamicDatabaseManager,
        user_message: str,
        *,
        conversation_id: str = "default",
    ) -> CopilotTurnResult:
        """Convenience wrapper using DynamicDatabaseManager's active schema."""
        if not db_manager.is_connected or db_manager.current_schema is None:
            return CopilotTurnResult(
                status="error",
                conversation_id=conversation_id,
                database_name=db_manager.current_database or "",
                error_message="Database is not connected or schema has not been inspected.",
                error_category="not_connected",
            )
        return self.handle_message(
            user_message,
            db_manager.current_schema,
            conversation_id=conversation_id,
        )
