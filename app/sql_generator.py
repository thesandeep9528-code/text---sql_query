"""Reusable Natural Language to PostgreSQL SQL generation service (Phase 3)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from dotenv import load_dotenv

from app.connection_manager import DatabaseSchema

load_dotenv()

DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

SYSTEM_PROMPT = """You are a senior PostgreSQL database engineer.
Convert the user's natural-language question into a single PostgreSQL-compatible SQL query
using STRICTLY the database schema provided below.

Rules:
1. Use ONLY the tables, columns, primary keys, and foreign keys present in the provided schema.
2. NEVER invent, guess, or assume tables or columns that are not in the schema. However, standard derived calculations using existing columns (such as computing revenue from `quantity * unit_price` when those columns exist) ARE valid and should be generated rather than rejected.
3. When filtering on status, category, or enum columns, use the EXACT string values shown in the table's CHECK constraints (for example `'paid'`, `'succeeded'`, `'delivered'`, `'active'`) — do NOT capitalize them unless the constraint shows uppercase. If a requested status (such as `'paid'`) belongs to a related table's CHECK constraint (e.g. `payments.payment_status`) rather than `orders.order_status`, JOIN that related table and filter on the column that actually allows that value.
4. For negation / exclusion questions ("never placed", "without any", "who have not"), use `NOT EXISTS (SELECT 1 FROM ...)` or `col NOT IN (SELECT ... WHERE ... IS NOT NULL)` rather than `LEFT JOIN ... HAVING COUNT(...) = 0`.
5. When using window ranking functions (`RANK()`, `DENSE_RANK()`, `ROW_NUMBER()`) for "top N" queries, `rank = 1` is the highest value (`OVER (ORDER BY metric DESC)`), so the outer `ORDER BY` MUST sort by `rank ASC` (or `metric DESC`), NEVER `rank DESC`.
3. If the question references tables, columns, or concepts that cannot be answered from the provided schema, set "can_answer": false, "sql": null, and explain clearly what is missing in "error".
4. Generate read-only PostgreSQL SQL supporting SELECT, WITH (CTEs), WHERE, JOIN, GROUP BY, HAVING, ORDER BY, LIMIT, aggregate functions, window functions (`RANK`, `DENSE_RANK`, `ROW_NUMBER`), and subqueries. For "top N per group/city" queries, use a CTE (`WITH ranked AS (...) SELECT ... WHERE rnk <= N`).
5. ONLY set `"can_answer": false` when the core tables or columns required by the question genuinely do NOT exist anywhere in the provided schema. If matching tables and columns exist (such as `delivery_partners` and `delivery_assignments`), ALWAYS set `"can_answer": true` and generate the SQL.
5. Qualify columns with table names or aliases whenever more than one table is involved. NEVER use SQL reserved keywords as table or CTE aliases (for example NEVER use `or`, `as`, `in`, `is`, `on`, `by`, `to`, `and`, `not`, `order`, `group`, `user`, `table`); always use safe aliases like `ord_rev`, `o`, `r`, `c`, `rb`.
7. CROSS-DATABASE RULE: If the question belongs to a different database/domain than the provided schema -- for example it asks about delivery partners, restaurants or menu items, SaaS subscriptions/plans/invoices, shipments/inventory, or employees/departments, and the provided schema contains no tables for that concept -- you MUST set "can_answer": false, "sql": null, and explain in "error" that the selected database does not contain the required tables/concepts. NEVER answer such a question by remapping it onto similarly named tables (such as orders, customers, products, or payments) that happen to exist in the provided schema.
6. Return ONLY a valid JSON object matching this exact structure:
{
  "can_answer": true,
  "sql": "SELECT ...",
  "explanation": "Short plain-English explanation of the query.",
  "tables_used": ["table_name"],
  "columns_used": ["table_name.column_name"],
  "assumptions": ["Any assumption made, or empty list"],
  "error": null
}
If "can_answer" is false, set "sql" to null, "tables_used" to [], "columns_used" to [], and provide a clear "error" message.
"""


@dataclass(frozen=True)
class SQLGenerationResult:
    """Structured output returned by the SQL generation service."""

    success: bool
    sql: str | None = None
    explanation: str = ""
    tables_used: list[str] = field(default_factory=list)
    columns_used: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    error_message: str | None = None
    error_category: str | None = None


def format_schema_context(schema: DatabaseSchema) -> str:
    """Render a DatabaseSchema into a structured prompt context string."""
    lines: list[str] = [f"Database: {schema.database}"]
    if schema.schema_name:
        lines.append(f"Schema: {schema.schema_name}")
    lines.append("")

    if not schema.tables:
        lines.append("Tables: (none)")
        return "\n".join(lines)

    lines.append("Tables:")
    for table_name in sorted(schema.tables.keys()):
        table = schema.tables[table_name]
        lines.append(f"- {table.name}")
        pk_set = set(table.primary_keys)
        for col in table.columns:
            flags: list[str] = []
            if col.name in pk_set:
                flags.append("PK")
            flags.append("NULL" if col.nullable else "NOT NULL")
            lines.append(f"    - {col.name}: {col.data_type} ({', '.join(flags)})")
        for fk in table.foreign_keys:
            src = ", ".join(fk.constrained_columns)
            dst = ", ".join(fk.referred_columns)
            lines.append(f"    - FK ({src}) -> {fk.referred_table}({dst})")
        for chk in getattr(table, "check_constraints", []):
            if "ARRAY[" in chk or " IN " in chk.upper():
                lines.append(f"    - CHECK: {chk}")

    if schema.relationships:
        lines.append("")
        lines.append("Relationships:")
        for rel in schema.relationships:
            from_cols = ", ".join(rel.get("from_columns", []))
            to_cols = ", ".join(rel.get("to_columns", []))
            lines.append(
                f"- {rel['from_table']}({from_cols}) -> {rel['to_table']}({to_cols})"
            )

    return "\n".join(lines)


def _scrub_secret(text_value: str, secret: str | None) -> str:
    """Remove any accidental occurrence of an API key from error strings."""
    if secret:
        return text_value.replace(secret, "***")
    return text_value


def _validate_schema_references(
    schema: DatabaseSchema,
    tables_used: list[str],
    columns_used: list[str],
) -> list[str]:
    """Verify reported tables and qualified columns exist in the supplied schema."""
    issues: list[str] = []
    table_map = {name.lower(): tbl for name, tbl in schema.tables.items()}

    for table_name in tables_used:
        if table_name.lower() not in table_map:
            issues.append(f"Unknown table referenced: '{table_name}'.")

    for col_ref in columns_used:
        if "." in col_ref:
            tbl_part, col_part = col_ref.split(".", 1)
            tbl = table_map.get(tbl_part.lower())
            if tbl is None:
                issues.append(f"Unknown table in column reference: '{col_ref}'.")
                continue
            valid_cols = {c.name.lower() for c in tbl.columns}
            if col_part != "*" and col_part.lower() not in valid_cols:
                issues.append(f"Unknown column referenced: '{col_ref}'.")

    return issues


def _to_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _sanitize_reserved_aliases(sql: str) -> str:
    """Fix accidental SQL reserved-keyword aliases (e.g. `FROM order_revenue or`) emitted by LLMs."""
    if re.search(r"\b(?:FROM|JOIN)\s+[a-zA-Z_][a-zA-Z0-9_]*\s+(?:AS\s+)?or\b", sql, flags=re.IGNORECASE):
        sql = re.sub(
            r"(\b(?:FROM|JOIN)\s+[a-zA-Z_][a-zA-Z0-9_]*\s+(?:AS\s+)?)or\b",
            r"\1ord_ref",
            sql,
            flags=re.IGNORECASE,
        )
        sql = re.sub(r"\bor\.", "ord_ref.", sql, flags=re.IGNORECASE)
    return sql


def _classify_openai_error(exc: Exception, api_key: str | None) -> SQLGenerationResult:
    """Map OpenAI SDK exceptions to safe, clear SQLGenerationResult errors."""
    name = type(exc).__name__
    raw = _scrub_secret(str(exc).splitlines()[0] if str(exc) else name, api_key)

    if name == "AuthenticationError":
        return SQLGenerationResult(
            success=False,
            error_message="OpenAI authentication failed. Check that OPENAI_API_KEY is valid.",
            error_category="authentication_error",
        )
    if name == "RateLimitError":
        return SQLGenerationResult(
            success=False,
            error_message="OpenAI rate limit or quota exceeded. Please try again later.",
            error_category="rate_limit_error",
        )
    if name in ("APITimeoutError", "TimeoutError"):
        return SQLGenerationResult(
            success=False,
            error_message="OpenAI API request timed out. Please try again.",
            error_category="timeout_error",
        )
    if name == "APIConnectionError":
        return SQLGenerationResult(
            success=False,
            error_message="Could not reach the OpenAI API. Check your internet connection.",
            error_category="connection_error",
        )
    return SQLGenerationResult(
        success=False,
        error_message=f"OpenAI API error ({name}): {raw}",
        error_category="api_error",
    )


class SQLGenerator:
    """Generates PostgreSQL SQL from natural language strictly using provided schema."""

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
        self._model = (
            model
            or os.getenv("OPENAI_MODEL")
            or DEFAULT_OPENAI_MODEL
        )
        self._timeout = timeout
        self._client = client

    @property
    def model(self) -> str:
        return self._model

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

    def generate_sql(
        self, question: str, schema: DatabaseSchema
    ) -> SQLGenerationResult:
        """Generate PostgreSQL SQL for a question using only the supplied schema."""
        cleaned_question = (question or "").strip()
        if not cleaned_question:
            return SQLGenerationResult(
                success=False,
                error_message="Question cannot be empty.",
                error_category="empty_question",
            )

        if schema is None or not schema.tables:
            return SQLGenerationResult(
                success=False,
                error_message="Database schema is empty; cannot generate SQL.",
                error_category="empty_schema",
            )

        if self._client is None and (not self._api_key or not self._api_key.strip()):
            return SQLGenerationResult(
                success=False,
                error_message="OPENAI_API_KEY is missing. Set it in your .env file.",
                error_category="missing_api_key",
            )

        schema_context = format_schema_context(schema)
        user_prompt = (
            f"Database Schema:\n{schema_context}\n\n"
            f"User Question:\n{cleaned_question}"
        )

        try:
            client = self._get_client()
            response = client.chat.completions.create(
                model=self._model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
            )
        except Exception as exc:
            return _classify_openai_error(exc, self._api_key)

        try:
            content = response.choices[0].message.content
            if not content or not isinstance(content, str):
                raise ValueError("Empty response content.")
            payload = json.loads(content)
        except Exception:
            return SQLGenerationResult(
                success=False,
                error_message="OpenAI returned an invalid or non-JSON response.",
                error_category="invalid_response",
            )

        if not isinstance(payload, dict) or "can_answer" not in payload:
            return SQLGenerationResult(
                success=False,
                error_message="OpenAI response is missing required structured fields.",
                error_category="invalid_response",
            )

        if not bool(payload.get("can_answer")):
            error_msg = (
                str(payload.get("error") or "").strip()
                or "The question cannot be answered using the provided database schema."
            )
            return SQLGenerationResult(
                success=False,
                explanation=str(payload.get("explanation") or "").strip(),
                assumptions=_to_str_list(payload.get("assumptions")),
                error_message=error_msg,
                error_category="schema_mismatch",
            )

        sql = _sanitize_reserved_aliases(str(payload.get("sql") or "").strip())
        if not sql:
            return SQLGenerationResult(
                success=False,
                error_message="OpenAI did not return a SQL query.",
                error_category="invalid_response",
            )

        tables_used = _to_str_list(payload.get("tables_used"))
        columns_used = _to_str_list(payload.get("columns_used"))
        assumptions = _to_str_list(payload.get("assumptions"))
        explanation = str(payload.get("explanation") or "").strip()

        validation_issues = _validate_schema_references(
            schema, tables_used, columns_used
        )
        if validation_issues:
            return SQLGenerationResult(
                success=False,
                explanation=explanation,
                tables_used=tables_used,
                columns_used=columns_used,
                assumptions=assumptions,
                error_message="Generated query referenced missing schema elements: "
                + " ".join(validation_issues),
                error_category="schema_mismatch",
            )

        return SQLGenerationResult(
            success=True,
            sql=sql,
            explanation=explanation,
            tables_used=tables_used,
            columns_used=columns_used,
            assumptions=assumptions,
        )
