"""Modular ambiguity detection and follow-up resolution service (Phase 4)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from dotenv import load_dotenv

from app.connection_manager import DatabaseSchema
from app.sql_generator import DEFAULT_OPENAI_MODEL, format_schema_context

load_dotenv()

AMBIGUITY_SYSTEM_PROMPT = """You are an ambiguity detector and query-intent resolver for a PostgreSQL Text-to-SQL assistant.
Given:
1. The connected database schema (tables, columns, keys, relationships).
2. Recent conversation turns (previous resolved questions and any pending ambiguous question).
3. The user's latest message.

Your job is to decide whether the user's request is clear enough for SQL generation, OR if important business information is missing.

Rules:
1. If the latest message is a follow-up (e.g. "Only from Delhi", "Exclude cancelled orders"), a clarification answer (e.g. "By revenue", "By quantity sold"), or a correction (e.g. "Actually top 3 instead of 5", "Use order count instead"), combine it with the conversation context (and any `Pending ambiguous question`) into a single clear standalone `resolved_question` and set `is_ambiguous = false`.
2. Mark `is_ambiguous = true` whenever the question is underspecified and has multiple reasonable interpretations in the schema that would materially change the SQL or result:
   - Examples that MUST set `is_ambiguous = true`:
     * "Show me the best-selling products." / "Show best products." (unclear whether best-selling means highest quantity sold or highest revenue generated)
     * "Show me the top customers." / "Show best customers." (unclear whether top means highest total spending, most orders, or highest quantity purchased)
     * "Show monthly sales." / "Show sales." (unclear whether sales means order count, total revenue, or quantity sold)
     * "Show top 5 products." / "Show top restaurants." / "Show top menu items." (no ranking metric given)
     * "Show customer churn." (no metric or timeframe definition given)
   - When `is_ambiguous = true`, ask 1 concise, schema-grounded clarification question listing the available interpretations (e.g. "How would you like to define best-selling products: by quantity sold or by revenue?").
   - NEVER repeatedly ask the same clarification if the user already answered it in recent turns.
3. Mark `is_ambiguous = false` (proceed directly to SQL!) when the metric or criteria IS already specified:
   - Examples that are CLEAR (`is_ambiguous = false`):
     * "Show top 5 products by revenue."
     * "Show the top 5 restaurants by total delivered order revenue in INR."
     * "Rank delivery partners within each city by number of delivered assignments using DENSE_RANK()."
     * "Count how many employees are in each department."
     * "Show each city with total orders, delivered orders, and cancelled orders."
     * "List all active products in the Software category ordered by unit price descending."
     * "Only from Bengaluru." (follow-up to a prior resolved query)
     * "Actually make it top 3." (correction to a prior resolved query)
   - When the metric IS already specified, do NOT ask nitpicky edge-case questions (e.g., active vs inactive, zero-count groups, tie-breaking, or extra date filters when no timeframe was requested).
4. NEVER invent tables, columns, metrics, or business definitions not grounded in the provided schema.
5. If the question clearly references a concept/table that does not exist in the schema (e.g. "Show all unpaid invoices" when there is no invoices table), mark `is_ambiguous = false` and pass the `resolved_question` through so the SQL generator can return a clear schema-mismatch error.
6. Return ONLY a valid JSON object matching this exact structure:
{
  "intent_type": "new_question" | "follow_up" | "clarification" | "correction",
  "is_ambiguous": true | false,
  "resolved_question": "Standalone clear question when is_ambiguous is false, otherwise null",
  "ambiguity_reason": "Short reason why clarification is needed, or null",
  "clarification_questions": ["Specific question 1", "Specific question 2"]
}
"""


@dataclass(frozen=True)
class ConversationTurn:
    """Single user/system turn stored in conversation history."""

    user_message: str
    resolved_question: str | None = None
    generated_sql: str | None = None
    clarification_asked: str | None = None


@dataclass(frozen=True)
class AmbiguityAnalysisResult:
    """Structured output from AmbiguityDetector."""

    success: bool
    is_ambiguous: bool = False
    intent_type: str = "new_question"
    resolved_question: str | None = None
    ambiguity_reason: str | None = None
    clarification_questions: list[str] = field(default_factory=list)
    error_message: str | None = None
    error_category: str | None = None


def _scrub_secret(text_value: str, secret: str | None) -> str:
    if secret:
        return text_value.replace(secret, "***")
    return text_value


def _to_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def format_conversation_history(
    history: list[ConversationTurn],
    pending_question: str | None = None,
) -> str:
    """Render recent conversation context for the ambiguity/follow-up prompt."""
    lines: list[str] = []
    if pending_question:
        lines.append(f"Pending ambiguous question awaiting clarification: {pending_question}")

    if not history:
        if not lines:
            return "(no prior conversation)"
        return "\n".join(lines)

    lines.append("Recent turns:")
    for idx, turn in enumerate(history[-6:], start=1):
        lines.append(f"Turn {idx} user: {turn.user_message}")
        if turn.resolved_question:
            lines.append(f"Turn {idx} resolved_question: {turn.resolved_question}")
        if turn.generated_sql:
            lines.append(f"Turn {idx} generated_sql: {turn.generated_sql}")
        if turn.clarification_asked:
            lines.append(f"Turn {idx} clarification_asked: {turn.clarification_asked}")
    return "\n".join(lines)


class AmbiguityDetector:
    """Detects ambiguous questions and resolves conversational follow-ups/corrections."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        client: Any | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._explicit_api_key = api_key
        self._api_key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY")
        self._model = model or os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL
        self._timeout = timeout
        self._client = client

    def _resolve_api_key(self) -> str | None:
        if self._explicit_api_key is not None:
            return self._explicit_api_key
        return os.getenv("OPENAI_API_KEY") or self._api_key

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        resolved_key = self._resolve_api_key()
        if not resolved_key or not resolved_key.strip():
            raise ValueError("OPENAI_API_KEY is missing.")
        from openai import OpenAI

        self._api_key = resolved_key.strip()
        self._client = OpenAI(api_key=self._api_key, timeout=self._timeout)
        return self._client

    def analyze(
        self,
        user_message: str,
        schema: DatabaseSchema,
        *,
        history: list[ConversationTurn] | None = None,
        pending_question: str | None = None,
    ) -> AmbiguityAnalysisResult:
        """Analyze whether a message is ambiguous or resolve it into a standalone question."""
        cleaned = (user_message or "").strip()
        if not cleaned:
            return AmbiguityAnalysisResult(
                success=False,
                error_message="Question cannot be empty.",
                error_category="empty_question",
            )

        if schema is None or not schema.tables:
            return AmbiguityAnalysisResult(
                success=False,
                error_message="Database schema is empty; cannot analyze question.",
                error_category="empty_schema",
            )

        if self._client is None and (not self._api_key or not self._api_key.strip()):
            return AmbiguityAnalysisResult(
                success=False,
                error_message="OPENAI_API_KEY is missing. Set it in your .env file.",
                error_category="missing_api_key",
            )

        schema_context = format_schema_context(schema)
        history_context = format_conversation_history(
            history or [], pending_question=pending_question
        )
        user_prompt = (
            f"Database Schema:\n{schema_context}\n\n"
            f"Conversation Context:\n{history_context}\n\n"
            f"Latest User Message:\n{cleaned}"
        )

        try:
            client = self._get_client()
            response = client.chat.completions.create(
                model=self._model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": AMBIGUITY_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
            )
        except Exception as exc:
            name = type(exc).__name__
            safe = _scrub_secret(str(exc).splitlines()[0] if str(exc) else name, self._api_key)
            return AmbiguityAnalysisResult(
                success=False,
                error_message=f"Ambiguity detection API error ({name}): {safe}",
                error_category="api_error",
            )

        try:
            content = response.choices[0].message.content
            if not content or not isinstance(content, str):
                raise ValueError("Empty response content.")
            payload = json.loads(content)
        except Exception:
            return AmbiguityAnalysisResult(
                success=False,
                error_message="Ambiguity detector returned an invalid or non-JSON response.",
                error_category="invalid_response",
            )

        if not isinstance(payload, dict) or "is_ambiguous" not in payload:
            return AmbiguityAnalysisResult(
                success=False,
                error_message="Ambiguity detector response is missing required fields.",
                error_category="invalid_response",
            )

        is_ambiguous = bool(payload.get("is_ambiguous"))
        intent_type = str(payload.get("intent_type") or "new_question").strip()
        clarification_questions = _to_str_list(payload.get("clarification_questions"))
        ambiguity_reason = (
            str(payload.get("ambiguity_reason")).strip()
            if payload.get("ambiguity_reason")
            else None
        )
        resolved_question = (
            str(payload.get("resolved_question")).strip()
            if payload.get("resolved_question")
            else None
        )

        if is_ambiguous:
            if not clarification_questions:
                clarification_questions = [
                    "Could you clarify the metric, timeframe, or filter you would like to use?"
                ]
            return AmbiguityAnalysisResult(
                success=True,
                is_ambiguous=True,
                intent_type=intent_type,
                resolved_question=None,
                ambiguity_reason=ambiguity_reason
                or "Additional details are needed before generating SQL.",
                clarification_questions=clarification_questions,
            )

        return AmbiguityAnalysisResult(
            success=True,
            is_ambiguous=False,
            intent_type=intent_type,
            resolved_question=resolved_question or cleaned,
        )
