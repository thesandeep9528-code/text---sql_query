"""SQLGlot-based PostgreSQL AST safety validator (Phase 5)."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from app.connection_manager import DatabaseSchema, TableSchema

DEFAULT_MAX_ROWS = 1000

FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = tuple(
    cls
    for cls in (
        getattr(exp, "Insert", None),
        getattr(exp, "Update", None),
        getattr(exp, "Delete", None),
        getattr(exp, "Drop", None),
        getattr(exp, "Alter", None),
        getattr(exp, "Create", None),
        getattr(exp, "Command", None),
        getattr(exp, "Merge", None),
        getattr(exp, "Into", None),
        getattr(exp, "Lock", None),
        getattr(exp, "Transaction", None),
        getattr(exp, "Commit", None),
        getattr(exp, "Rollback", None),
        getattr(exp, "Grant", None),
        getattr(exp, "Revoke", None),
        getattr(exp, "Copy", None),
        getattr(exp, "Set", None),
        getattr(exp, "Analyze", None),
        getattr(exp, "Cache", None),
        getattr(exp, "LoadData", None),
        getattr(exp, "Show", None),
        getattr(exp, "TruncateTable", None),
    )
    if cls is not None
)

FORBIDDEN_FUNCTIONS = frozenset(
    {
        "pg_sleep",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "lo_import",
        "lo_export",
        "dblink",
        "dblink_exec",
        "query_to_xml",
    }
)


@dataclass(frozen=True)
class SQLValidationResult:
    """Result of validating a SQL query before execution."""

    is_valid: bool
    validated_sql: str | None = None
    tables_referenced: list[str] = field(default_factory=list)
    error_message: str | None = None
    error_category: str | None = None


def _contains_sql_comments(sql: str) -> bool:
    """Detect -- or /* */ SQL comments outside single/double quoted literals."""
    in_single = False
    in_double = False
    i = 0
    n = len(sql)

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        if in_single:
            if ch == "'" and nxt == "'":
                i += 2
                continue
            if ch == "'":
                in_single = False
        elif in_double:
            if ch == '"' and nxt == '"':
                i += 2
                continue
            if ch == '"':
                in_double = False
        else:
            if ch == "'":
                in_single = True
            elif ch == '"':
                in_double = True
            elif ch == "-" and nxt == "-":
                return True
            elif ch == "/" and nxt == "*":
                return True
            elif ch == "*" and nxt == "/":
                return True
        i += 1

    return False


def _is_select_only_root(node: exp.Expression) -> bool:
    """Return True only for SELECT or set operations composed purely of SELECTs."""
    if isinstance(node, exp.Select):
        return True
    if isinstance(node, (exp.Union, exp.Intersect, exp.Except)):
        left_ok = node.left is not None and _is_select_only_root(node.left)
        right_ok = node.right is not None and _is_select_only_root(node.right)
        return left_ok and right_ok
    return False


def _apply_row_limit(root: exp.Expression, max_rows: int) -> str:
    """Ensure the rendered PostgreSQL query is pretty-formatted and capped at max_rows."""
    if isinstance(root, exp.Select):
        limit_node = root.args.get("limit")
        if limit_node is not None and isinstance(limit_node.expression, exp.Literal):
            try:
                existing_limit = int(limit_node.expression.this)
                if 0 < existing_limit <= max_rows:
                    return root.sql(dialect="postgres", pretty=True)
            except (TypeError, ValueError):
                pass
        if limit_node is None:
            limited = root.copy()
            limited.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
            return limited.sql(dialect="postgres", pretty=True)

    inner_sql = root.sql(dialect="postgres", pretty=True)
    return f"SELECT *\nFROM (\n{inner_sql}\n) AS _copilot_limited\nLIMIT {max_rows}"


class SQLValidator:
    """Validates generated or user-supplied SQL strictly for read-only PostgreSQL."""

    def __init__(self, *, max_rows: int = DEFAULT_MAX_ROWS) -> None:
        if max_rows <= 0:
            raise ValueError("max_rows must be a positive integer.")
        self.max_rows = int(max_rows)

    def validate(
        self, sql: str, schema: DatabaseSchema
    ) -> SQLValidationResult:
        """Validate SQL syntax, read-only safety, single statement, and schema references."""
        cleaned = (sql or "").strip()
        if not cleaned:
            return SQLValidationResult(
                is_valid=False,
                error_message="SQL query cannot be empty.",
                error_category="empty_sql",
            )

        if schema is None or not schema.tables:
            return SQLValidationResult(
                is_valid=False,
                error_message="Connected database schema is empty; cannot validate SQL.",
                error_category="empty_schema",
            )

        if _contains_sql_comments(cleaned):
            return SQLValidationResult(
                is_valid=False,
                error_message="SQL comments (-- or /* */) are not permitted.",
                error_category="forbidden_comment",
            )

        try:
            parsed = sqlglot.parse(cleaned, read="postgres")
        except ParseError as exc:
            clean_err = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
            return SQLValidationResult(
                is_valid=False,
                error_message=f"Invalid PostgreSQL SQL syntax: {clean_err}",
                error_category="syntax_error",
            )

        statements = [stmt for stmt in parsed if stmt is not None]
        if len(statements) == 0:
            return SQLValidationResult(
                is_valid=False,
                error_message="SQL query cannot be empty.",
                error_category="empty_sql",
            )
        if len(statements) > 1:
            return SQLValidationResult(
                is_valid=False,
                error_message="Multiple SQL statements are not allowed.",
                error_category="multiple_statements",
            )

        root = statements[0]
        if not _is_select_only_root(root):
            return SQLValidationResult(
                is_valid=False,
                error_message="Only read-only SELECT queries are allowed.",
                error_category="forbidden_statement",
            )

        for node in root.walk():
            if FORBIDDEN_NODE_TYPES and isinstance(node, FORBIDDEN_NODE_TYPES):
                return SQLValidationResult(
                    is_valid=False,
                    error_message=f"Forbidden SQL operation detected: {type(node).__name__}.",
                    error_category="forbidden_statement",
                )
            if isinstance(node, exp.Anonymous):
                fn_name = str(node.name or "").lower()
                if fn_name in FORBIDDEN_FUNCTIONS:
                    return SQLValidationResult(
                        is_valid=False,
                        error_message=f"Forbidden PostgreSQL function: '{fn_name}'.",
                        error_category="forbidden_function",
                    )
            if isinstance(node, exp.Func):
                fn_name = str(node.sql_name() or "").lower()
                if fn_name in FORBIDDEN_FUNCTIONS:
                    return SQLValidationResult(
                        is_valid=False,
                        error_message=f"Forbidden PostgreSQL function: '{fn_name}'.",
                        error_category="forbidden_function",
                    )

        schema_table_map: dict[str, TableSchema] = {
            name.lower(): tbl for name, tbl in schema.tables.items()
        }

        cte_names: set[str] = {
            cte.alias_or_name.lower()
            for cte in root.find_all(exp.CTE)
            if cte.alias_or_name
        }
        derived_aliases: set[str] = set(cte_names) | {
            sub.alias.lower()
            for sub in root.find_all(exp.Subquery)
            if sub.alias
        }

        alias_to_table: dict[str, TableSchema] = {}
        referenced_tables: list[str] = []

        for tbl_node in root.find_all(exp.Table):
            tbl_name = (tbl_node.name or "").strip()
            if not tbl_name:
                continue
            tbl_lower = tbl_name.lower()

            if tbl_lower in cte_names and not tbl_node.db:
                if tbl_node.alias:
                    derived_aliases.add(tbl_node.alias.lower())
                continue

            if tbl_node.db and schema.schema_name:
                if tbl_node.db.lower() != schema.schema_name.lower():
                    return SQLValidationResult(
                        is_valid=False,
                        error_message=f"Schema '{tbl_node.db}' is not allowed; only '{schema.schema_name}' is permitted.",
                        error_category="missing_table",
                    )

            matched = schema_table_map.get(tbl_lower)
            if matched is None:
                return SQLValidationResult(
                    is_valid=False,
                    error_message=f"Table '{tbl_name}' does not exist in database '{schema.database}'.",
                    error_category="missing_table",
                )

            if matched.name not in referenced_tables:
                referenced_tables.append(matched.name)

            alias_to_table[tbl_lower] = matched
            if tbl_node.alias:
                alias_to_table[tbl_node.alias.lower()] = matched

        select_aliases: set[str] = {
            alias.alias.lower()
            for alias in root.find_all(exp.Alias)
            if alias.alias
        }

        for col_node in root.find_all(exp.Column):
            if isinstance(col_node.this, exp.Star):
                continue
            col_name = (col_node.name or "").strip()
            if not col_name:
                continue
            col_lower = col_name.lower()

            if col_node.table:
                qualifier = col_node.table.lower()
                if qualifier in derived_aliases:
                    continue
                target_table = alias_to_table.get(qualifier)
                if target_table is None:
                    return SQLValidationResult(
                        is_valid=False,
                        error_message=f"Unknown table or alias '{col_node.table}' for column '{col_name}'.",
                        error_category="missing_table",
                    )
                valid_cols = {c.name.lower() for c in target_table.columns}
                if col_lower not in valid_cols:
                    return SQLValidationResult(
                        is_valid=False,
                        error_message=f"Column '{col_name}' does not exist on table '{target_table.name}'.",
                        error_category="missing_column",
                    )
            else:
                if col_lower in select_aliases:
                    continue
                if referenced_tables:
                    all_valid_cols = {
                        c.name.lower()
                        for tbl_name in referenced_tables
                        for c in schema_table_map[tbl_name.lower()].columns
                    }
                    if col_lower not in all_valid_cols:
                        return SQLValidationResult(
                            is_valid=False,
                            error_message=f"Column '{col_name}' does not exist in referenced tables.",
                            error_category="missing_column",
                        )

        safe_sql = _apply_row_limit(root, self.max_rows)
        return SQLValidationResult(
            is_valid=True,
            validated_sql=safe_sql,
            tables_referenced=referenced_tables,
        )
