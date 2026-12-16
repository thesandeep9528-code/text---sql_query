"""Modular answer verification and bounded self-correction service (Phase 6)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

import sqlglot
from dotenv import load_dotenv
from sqlglot import exp

from app.ambiguity_detector import AmbiguityDetector
from app.connection_manager import DatabaseSchema, DynamicDatabaseManager
from app.conversation_manager import ConversationCopilot
from app.query_executor import QueryExecutionResult, QueryExecutor
from app.sql_generator import DEFAULT_OPENAI_MODEL, SQLGenerator, format_schema_context
from app.sql_validator import SQLValidator

load_dotenv()

MAX_CORRECTION_ATTEMPTS = 2

CORRECTION_SYSTEM_PROMPT = """You are a senior PostgreSQL engineer fixing a SQL query that failed validation, execution, or structural verification.
Given the user's original question, the database schema, the previous SQL, and the specific issues or execution error, produce a corrected read-only PostgreSQL SELECT query.

Rules:
1. Use ONLY tables and columns from the provided schema.
2. NEVER invent missing tables or columns. If the question cannot be answered from the schema, set "can_answer": false and explain why in "error".
2a. CROSS-DATABASE RULE: NEVER remap a question onto similarly named tables of the selected database when its concept belongs to another database (e.g. delivery partners/restaurants, subscriptions/invoices, shipments/inventory, employees/departments) and the schema has no such tables. In that case set "can_answer": false instead of proposing SQL against unrelated tables.
3. Fix every reported issue (JOIN conditions, WHERE filters, aggregations/GROUP BY, ORDER BY direction, LIMIT, or SQL syntax/column/reserved-keyword alias errors—NEVER use `or`, `as`, `in`, `is`, `on`, `order`, `group` as aliases).
4. Return ONLY a valid JSON object:
{
  "can_answer": true,
  "sql": "SELECT ...",
  "explanation": "Brief summary of the fix.",
  "error": null
}
"""


@dataclass(frozen=True)
class VerificationReport:
    """Structured Phase 6 verification and self-correction report."""

    overall_status: str  # "checks_passed" | "warning" | "failed" | "clarification_needed" | "cannot_determine"
    checks_performed: list[str] = field(default_factory=list)
    detected_issues: list[str] = field(default_factory=list)
    corrections_attempted: int = 0
    correction_history: list[dict[str, Any]] = field(default_factory=list)
    final_sql: str | None = None
    final_execution_result: QueryExecutionResult | None = None
    clarification_questions: list[str] = field(default_factory=list)
    verification_note: str = (
        "Automated structural and execution checks only; semantic equivalence "
        "is not mathematically guaranteed without independent domain review."
    )


def _extract_top_limit(question_lower: str) -> int | None:
    match = re.search(r"\b(?:top|bottom|first|last)\s+(\d+)\b", question_lower)
    if match:
        return int(match.group(1))
    return None


def _expects_descending(question_lower: str) -> bool:
    return any(
        kw in question_lower
        for kw in ("top ", "highest", "most", "largest", "biggest", "maximum", "max ", "descending", "desc")
    )


def _expects_ascending(question_lower: str) -> bool:
    return any(
        kw in question_lower
        for kw in ("bottom ", "lowest", "least", "smallest", "minimum", "min ", "ascending", "asc")
    )


def _expects_filter(question_lower: str) -> bool:
    return bool(
        re.search(
            r"\b(only|from|where|active|paid|pending|cancelled|refunded|software|services|greater than|more than|less than|above|below|after|before|between|in \d{4})\b",
            question_lower,
        )
    )


def _expects_aggregation(question_lower: str) -> bool:
    return bool(
        re.search(
            r"\b(total|sum|average|avg|count|how many|number of|revenue|sales)\b",
            question_lower,
        )
    )


def _expects_grouping(question_lower: str) -> bool:
    return bool(
        re.search(
            r"\b(per|by|each|for every|grouped by)\b",
            question_lower,
        )
    )


def verify_sql_structure(
    question: str,
    sql: str,
    schema: DatabaseSchema,
) -> tuple[list[str], list[dict[str, str]]]:
    """Run deterministic AST checks comparing SQL against question cues and schema.

    Returns (checks_performed, issues_found).
    """
    checks: list[str] = []
    issues: list[dict[str, str]] = []
    q_lower = (question or "").lower()

    try:
        root = sqlglot.parse_one(sql, read="postgres")
    except Exception as exc:
        checks.append("ast_parse")
        issues.append(
            {
                "code": "syntax_error",
                "message": f"SQL could not be parsed for verification: {exc}",
            }
        )
        return checks, issues

    checks.append("ast_parse")

    # 1. JOIN condition check
    checks.append("join_conditions")
    for join in root.find_all(exp.Join):
        kind = (join.kind or "").upper()
        has_on = join.args.get("on") is not None
        has_using = join.args.get("using") is not None
        if kind != "NATURAL" and not has_on and not has_using:
            issues.append(
                {
                    "code": "incorrect_join",
                    "message": "JOIN is missing an ON or USING condition (possible Cartesian product).",
                }
            )
            break

    # Comma-separated FROM tables without any WHERE clause
    from_clause = root.args.get("from_")
    if from_clause is not None and isinstance(from_clause, exp.From):
        extra_exprs = from_clause.args.get("expressions") or []
        if len(extra_exprs) > 1 and root.args.get("where") is None:
            issues.append(
                {
                    "code": "incorrect_join",
                    "message": "Multiple tables in FROM clause without a WHERE join condition.",
                }
            )

    # 2. WHERE filter check
    checks.append("where_filters")
    has_where = root.find(exp.Where) is not None
    has_having = root.find(exp.Having) is not None
    if _expects_filter(q_lower) and not has_where and not has_having:
        issues.append(
            {
                "code": "missing_where_filter",
                "message": "Question specifies filtering criteria, but the SQL has no WHERE or HAVING clause.",
            }
        )

    # 3. Aggregation & GROUP BY check
    checks.append("aggregations_and_grouping")
    agg_nodes = list(root.find_all((exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)))
    has_group_by = root.find(exp.Group) is not None
    if _expects_aggregation(q_lower) and not agg_nodes:
        issues.append(
            {
                "code": "wrong_aggregation",
                "message": "Question asks for an aggregated metric (e.g., total, count, average), but no aggregate function was found.",
            }
        )
    if _expects_grouping(q_lower) and agg_nodes and not has_group_by:
        issues.append(
            {
                "code": "wrong_aggregation",
                "message": "Question requests a grouped breakdown ('per'/'by'/'each'), but the SQL has no GROUP BY clause.",
            }
        )

    # 4. Sorting & LIMIT check
    checks.append("sorting_and_limit")
    order_node = root.args.get("order")
    limit_node = root.args.get("limit")
    expected_limit = _extract_top_limit(q_lower)
    has_window_rank = any(
        isinstance(w.this, (exp.RowNumber,)) or "RANK" in w.sql(dialect="postgres").upper()
        for w in root.find_all(exp.Window)
    )
    is_per_group_top_n = has_window_rank and _expects_grouping(q_lower)

    if expected_limit is not None and not is_per_group_top_n:
        if order_node is None:
            issues.append(
                {
                    "code": "incorrect_order_by",
                    "message": f"Question asks for top/bottom {expected_limit}, but SQL has no ORDER BY clause.",
                }
            )
        if limit_node is None:
            issues.append(
                {
                    "code": "missing_limit",
                    "message": f"Question asks for top/bottom {expected_limit}, but SQL has no LIMIT clause.",
                }
            )
        elif isinstance(limit_node.expression, exp.Literal):
            try:
                actual_limit = int(limit_node.expression.this)
                if actual_limit != expected_limit:
                    issues.append(
                        {
                            "code": "incorrect_limit",
                            "message": f"Question asks for {expected_limit} rows, but SQL uses LIMIT {actual_limit}.",
                        }
                    )
            except (TypeError, ValueError):
                pass

    if order_node is not None and isinstance(order_node, exp.Order):
        ordered_exprs = order_node.expressions or []
        if ordered_exprs:
            for ord_expr in ordered_exprs:
                ord_sql = ord_expr.this.sql(dialect="postgres").lower() if ord_expr.this else ""
                ord_is_desc = bool(ord_expr.args.get("desc"))
                if has_window_rank and any(tok in ord_sql for tok in ("rank", "rnk", "row_num")) and ord_is_desc and _expects_descending(q_lower):
                    issues.append(
                        {
                            "code": "incorrect_order_by",
                            "message": "Window ranking assigns rank 1 to the top item; outer ORDER BY rank must be ASC (or ORDER BY metric DESC), not rank DESC.",
                        }
                    )
                    break

            first_ord = ordered_exprs[0]
            is_desc = bool(first_ord.args.get("desc"))
            first_ord_sql = first_ord.this.sql(dialect="postgres").lower() if first_ord.this else ""
            ordering_by_rank_col = any(tok in first_ord_sql for tok in ("rank", "rnk", "row_num"))
            if not is_per_group_top_n:
                if _expects_descending(q_lower) and not is_desc and not (has_window_rank and ordering_by_rank_col):
                    issues.append(
                        {
                            "code": "incorrect_order_by",
                            "message": "Question asks for highest/top/descending order, but ORDER BY is ascending.",
                        }
                    )
                elif _expects_ascending(q_lower) and is_desc:
                    issues.append(
                        {
                            "code": "incorrect_order_by",
                            "message": "Question asks for lowest/bottom/ascending order, but ORDER BY is descending.",
                        }
                    )
    elif ("ordered by" in q_lower or "sorted by" in q_lower) and order_node is None:
        issues.append(
            {
                "code": "incorrect_order_by",
                "message": "Question requests sorting, but SQL has no ORDER BY clause.",
            }
        )

    # 5. Schema reference check (via SQLValidator)
    checks.append("schema_tables_and_columns")
    val_res = SQLValidator().validate(sql, schema)
    if not val_res.is_valid:
        issues.append(
            {
                "code": val_res.error_category or "schema_error",
                "message": val_res.error_message or "SQL failed schema/safety validation.",
            }
        )

    # 6. Check enum/status string literals against PostgreSQL CHECK constraints
    checks.append("check_constraint_literals")
    alias_to_tbl: dict[str, Any] = {}
    tbl_map = {name.lower(): tbl for name, tbl in schema.tables.items()}
    for tbl_node in root.find_all(exp.Table):
        tname = (tbl_node.name or "").lower()
        if tname in tbl_map:
            alias_to_tbl[tname] = tbl_map[tname]
            if tbl_node.alias:
                alias_to_tbl[tbl_node.alias.lower()] = tbl_map[tname]

    for eq_node in root.find_all(exp.EQ):
        col_side = eq_node.left if isinstance(eq_node.left, exp.Column) else (eq_node.right if isinstance(eq_node.right, exp.Column) else None)
        lit_side = eq_node.right if isinstance(eq_node.right, exp.Literal) else (eq_node.left if isinstance(eq_node.left, exp.Literal) else None)
        if col_side is None or lit_side is None or not lit_side.is_string:
            continue
        col_name = (col_side.name or "").lower()
        val_str = str(lit_side.this)
        target_tbl = alias_to_tbl.get((col_side.table or "").lower()) if col_side.table else None
        candidate_tbls = [target_tbl] if target_tbl else list({t.name: t for t in alias_to_tbl.values()}.values())
        for tbl in candidate_tbls:
            for chk in getattr(tbl, "check_constraints", []):
                if col_name in chk.lower() and "ARRAY[" in chk:
                    allowed = re.findall(r"'([^']+)'", chk)
                    if allowed and val_str not in allowed:
                        issues.append(
                            {
                                "code": "invalid_status_literal",
                                "message": f"Value '{val_str}' is not valid for {tbl.name}.{col_name} (allowed: {allowed}).",
                            }
                        )
                        break

    return checks, issues


def validate_execution_results(
    question: str,
    exec_result: QueryExecutionResult,
) -> tuple[list[str], list[str]]:
    """Inspect executed rows for empty sets, NULLs, duplicates, and structure."""
    checks = [
        "result_not_empty",
        "result_null_values",
        "result_duplicate_rows",
        "result_structure",
    ]
    warnings: list[str] = []

    if not exec_result.success:
        return checks, [exec_result.error_message or "Execution failed."]

    if not exec_result.columns:
        warnings.append("Query returned no columns.")
        return checks, warnings

    if exec_result.total_rows == 0:
        warnings.append("Query returned 0 rows (empty result set).")
        return checks, warnings

    # Check NULLs per column
    null_counts: dict[str, int] = {}
    for row in exec_result.rows:
        for col in exec_result.columns:
            if row.get(col) is None:
                null_counts[col] = null_counts.get(col, 0) + 1
    if null_counts:
        summary = ", ".join(f"{col} ({cnt})" for col, cnt in null_counts.items())
        warnings.append(f"Result contains NULL values in: {summary}.")

    # Check exact duplicate rows
    seen: set[tuple[Any, ...]] = set()
    dup_count = 0
    for row in exec_result.rows:
        key = tuple(row.get(col) for col in exec_result.columns)
        if key in seen:
            dup_count += 1
        else:
            seen.add(key)
    if dup_count > 0:
        warnings.append(f"Result contains {dup_count} duplicate row(s).")

    # Check unexpected row count for global top-N requests (skip per-group top-N like "top 2 per city")
    q_lower = (question or "").lower()
    expected_limit = _extract_top_limit(q_lower)
    if (
        expected_limit is not None
        and not _expects_grouping(q_lower)
        and exec_result.total_rows > expected_limit
    ):
        warnings.append(
            f"Expected at most {expected_limit} rows, but got {exec_result.total_rows}."
        )

    return checks, warnings


class AnswerVerifier:
    """Verifies generated SQL and execution results with bounded self-correction."""

    def __init__(
        self,
        *,
        validator: SQLValidator | None = None,
        executor: QueryExecutor | None = None,
        ambiguity_detector: AmbiguityDetector | None = None,
        sql_generator: SQLGenerator | None = None,
        max_corrections: int = MAX_CORRECTION_ATTEMPTS,
        correction_client: Any | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        if not (0 <= int(max_corrections) <= MAX_CORRECTION_ATTEMPTS):
            raise ValueError(
                f"max_corrections must be between 0 and {MAX_CORRECTION_ATTEMPTS}."
            )
        self.max_corrections = int(max_corrections)
        self._validator = validator or SQLValidator()
        self._executor = executor or QueryExecutor(validator=self._validator)
        self._detector = ambiguity_detector or AmbiguityDetector()
        self._generator = sql_generator or SQLGenerator()
        self._correction_client = correction_client
        self._explicit_api_key = api_key
        self._api_key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY")
        self._model = model or os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL

    def _resolve_api_key(self) -> str | None:
        if self._explicit_api_key is not None:
            return self._explicit_api_key
        return os.getenv("OPENAI_API_KEY") or self._api_key

    def _get_correction_client(self) -> Any:
        if self._correction_client is not None:
            return self._correction_client
        resolved_key = self._resolve_api_key()
        if not resolved_key or not resolved_key.strip():
            raise ValueError("OPENAI_API_KEY is missing for self-correction.")
        from openai import OpenAI

        self._api_key = resolved_key.strip()
        self._correction_client = OpenAI(
            api_key=self._api_key, timeout=30.0
        )
        return self._correction_client

    def _propose_correction(
        self,
        question: str,
        schema: DatabaseSchema,
        previous_sql: str,
        issues: list[str],
    ) -> tuple[bool, str | None, str | None]:
        """Request a single SQL correction from the LLM. Returns (can_answer, sql, error)."""
        resolved_key = self._resolve_api_key()
        if self._correction_client is None and (
            not resolved_key or not resolved_key.strip()
        ):
            return False, None, "OPENAI_API_KEY is missing; cannot attempt correction."

        prompt = (
            f"Database Schema:\n{format_schema_context(schema)}\n\n"
            f"Original Question:\n{question}\n\n"
            f"Previous SQL:\n{previous_sql}\n\n"
            f"Issues / Error to Fix:\n- " + "\n- ".join(issues)
        )
        try:
            client = self._get_correction_client()
            resp = client.chat.completions.create(
                model=self._model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": CORRECTION_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
            )
            payload = json.loads(resp.choices[0].message.content or "")
        except Exception as exc:
            return False, None, f"Correction request failed: {type(exc).__name__}"

        if not isinstance(payload, dict) or not payload.get("can_answer"):
            err = (
                str(payload.get("error") or "").strip()
                if isinstance(payload, dict)
                else ""
            )
            return False, None, err or "Query cannot be answered from the schema."

        fixed_sql = str(payload.get("sql") or "").strip()
        if not fixed_sql:
            return False, None, "Correction returned empty SQL."
        return True, fixed_sql, None

    def verify_sql_and_execute(
        self,
        question: str,
        candidate_sql: str,
        db_manager: DynamicDatabaseManager,
    ) -> VerificationReport:
        """Verify candidate SQL, self-correct up to max_corrections if needed, and inspect results."""
        if (
            not db_manager.is_connected
            or db_manager.current_schema is None
            or db_manager.current_database != db_manager.current_schema.database
        ):
            return VerificationReport(
                overall_status="failed",
                checks_performed=["connection_context"],
                detected_issues=["No active database connection or schema context."],
                final_sql=candidate_sql,
            )

        schema = db_manager.current_schema
        current_sql = candidate_sql
        checks_performed: list[str] = []
        correction_history: list[dict[str, Any]] = []
        attempts = 0
        final_exec: QueryExecutionResult | None = None

        while True:
            ast_checks, ast_issues = verify_sql_structure(question, current_sql, schema)
            for chk in ast_checks:
                if chk not in checks_performed:
                    checks_performed.append(chk)

            # Revalidate through Phase 5 SQL safety validator before any execution
            val_res = self._validator.validate(current_sql, schema)
            if "safety_validation" not in checks_performed:
                checks_performed.append("safety_validation")

            issue_messages = [item["message"] for item in ast_issues]
            if not val_res.is_valid and val_res.error_message:
                if val_res.error_message not in issue_messages:
                    issue_messages.append(val_res.error_message)

            # Execute only if SQL passes safety validation
            if val_res.is_valid and val_res.validated_sql:
                exec_res = self._executor.execute(val_res.validated_sql, db_manager)
                final_exec = exec_res
                if "sql_execution" not in checks_performed:
                    checks_performed.append("sql_execution")

                if exec_res.success and not issue_messages:
                    # Validate execution results (empty set, NULLs, duplicates, structure)
                    res_checks, res_warnings = validate_execution_results(
                        question, exec_res
                    )
                    for chk in res_checks:
                        if chk not in checks_performed:
                            checks_performed.append(chk)

                    status = "warning" if res_warnings else "checks_passed"
                    return VerificationReport(
                        overall_status=status,
                        checks_performed=checks_performed,
                        detected_issues=res_warnings,
                        corrections_attempted=attempts,
                        correction_history=correction_history,
                        final_sql=exec_res.executed_sql or val_res.validated_sql,
                        final_execution_result=exec_res,
                    )

                if not exec_res.success:
                    # Non-correctable environment/security errors stop immediately
                    if exec_res.error_category in (
                        "not_connected",
                        "superuser_blocked",
                        "permission_error",
                        "timeout",
                        "connection_error",
                    ):
                        return VerificationReport(
                            overall_status="failed",
                            checks_performed=checks_performed,
                            detected_issues=[
                                exec_res.error_message or "Execution blocked."
                            ],
                            corrections_attempted=attempts,
                            correction_history=correction_history,
                            final_sql=val_res.validated_sql,
                            final_execution_result=exec_res,
                        )
                    if exec_res.error_message:
                        issue_messages.append(exec_res.error_message)

            # Decide whether to attempt bounded self-correction
            if attempts >= self.max_corrections:
                return VerificationReport(
                    overall_status="failed",
                    checks_performed=checks_performed,
                    detected_issues=issue_messages or ["Verification failed."],
                    corrections_attempted=attempts,
                    correction_history=correction_history,
                    final_sql=current_sql,
                    final_execution_result=final_exec,
                )

            attempts += 1
            can_answer, fixed_sql, corr_err = self._propose_correction(
                question, schema, current_sql, issue_messages
            )
            correction_history.append(
                {
                    "attempt": attempts,
                    "reasons": issue_messages,
                    "proposed_sql": fixed_sql,
                    "error": corr_err,
                }
            )
            if not can_answer or not fixed_sql:
                return VerificationReport(
                    overall_status="cannot_determine",
                    checks_performed=checks_performed,
                    detected_issues=issue_messages + ([corr_err] if corr_err else []),
                    corrections_attempted=attempts,
                    correction_history=correction_history,
                    final_sql=current_sql,
                    final_execution_result=final_exec,
                )

            current_sql = fixed_sql

    def run_pipeline(
        self,
        user_message: str,
        db_manager: DynamicDatabaseManager,
        *,
        copilot: ConversationCopilot | None = None,
        conversation_id: str = "default",
    ) -> VerificationReport:
        """Full Phase 4 -> Phase 3 -> Phase 5 -> Phase 6 pipeline."""
        if (
            not db_manager.is_connected
            or db_manager.current_schema is None
            or db_manager.current_database != db_manager.current_schema.database
        ):
            return VerificationReport(
                overall_status="failed",
                checks_performed=["connection_context"],
                detected_issues=["No active database connection or schema context."],
            )

        active_copilot = copilot or ConversationCopilot(
            ambiguity_detector=self._detector,
            sql_generator=self._generator,
        )
        turn = active_copilot.handle_with_manager(
            db_manager, user_message, conversation_id=conversation_id
        )

        if turn.status == "clarification_needed":
            return VerificationReport(
                overall_status="clarification_needed",
                checks_performed=["ambiguity_detection"],
                detected_issues=[
                    turn.ambiguity_reason
                    or "Question is ambiguous and requires clarification."
                ],
                clarification_questions=turn.clarification_questions,
            )

        if turn.status == "error" or turn.sql_result is None or not turn.sql_result.sql:
            status = (
                "cannot_determine"
                if turn.error_category == "schema_mismatch"
                else "failed"
            )
            return VerificationReport(
                overall_status=status,
                checks_performed=["ambiguity_detection", "sql_generation"],
                detected_issues=[turn.error_message or "SQL generation failed."],
            )

        resolved_question = turn.resolved_question or user_message
        return self.verify_sql_and_execute(
            resolved_question, turn.sql_result.sql, db_manager
        )
