"""Automated evaluation and benchmarking system for AI Text-to-SQL Copilot (Phase 7)."""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.ambiguity_detector import AmbiguityDetector
from app.answer_verifier import AnswerVerifier
from app.connection_manager import DynamicDatabaseManager
from app.conversation_manager import ConversationCopilot
from app.query_executor import QueryExecutor
from app.sql_generator import DEFAULT_OPENAI_MODEL, SQLGenerator
from app.sql_validator import SQLValidator

load_dotenv()

# Pricing per 1M tokens (USD) for supported OpenAI models
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


@dataclass(frozen=True)
class BenchmarkCase:
    """Single curated benchmark question with independent ground truth."""

    test_id: str
    difficulty: str  # "Easy" | "Medium" | "Hard"
    category: str
    question: str
    expected_behavior: str  # "answer" | "clarification_needed" | "cannot_determine"
    expected_sql: str | None = None
    order_sensitive: bool = False


@dataclass(frozen=True)
class CaseEvaluationResult:
    """Detailed evaluation outcome for one benchmark case."""

    test_id: str
    difficulty: str
    category: str
    question: str
    expected_behavior: str
    actual_behavior: str
    passed: bool
    sql_generated: bool
    schema_valid: bool
    execution_success: bool
    result_accurate: bool
    ambiguity_handled_correctly: bool
    generated_sql: str | None = None
    expected_sql: str | None = None
    expected_rows: list[dict[str, Any]] = field(default_factory=list)
    actual_rows: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    estimated_cost_usd: float | None = None
    failure_reason: str | None = None


@dataclass(frozen=True)
class EvaluationReport:
    """Aggregated benchmark summary and per-case details."""

    generated_at_utc: str
    database_name: str
    model: str
    total_cases: int
    executed_cases: int
    skipped_cases: int
    passed_cases: int
    failed_cases: int
    overall_accuracy_pct: float
    sql_generation_rate_pct: float
    schema_accuracy_pct: float
    execution_success_rate_pct: float
    result_accuracy_pct: float
    ambiguity_accuracy_pct: float
    difficulty_metrics: dict[str, dict[str, Any]]
    avg_latency_ms: float
    total_prompt_tokens: int | None
    total_completion_tokens: int | None
    total_estimated_cost_usd: float | None
    results: list[CaseEvaluationResult]


class _TrackingCompletions:
    def __init__(self, inner_completions: Any, tracker: "UsageTracker") -> None:
        self._inner = inner_completions
        self._tracker = tracker

    def create(self, *args: Any, **kwargs: Any) -> Any:
        response = self._inner.create(*args, **kwargs)
        usage = getattr(response, "usage", None)
        if usage is not None:
            p = getattr(usage, "prompt_tokens", None)
            c = getattr(usage, "completion_tokens", None)
            if isinstance(p, int) and isinstance(c, int):
                self._tracker.add(p, c)
        return response


class _TrackingChat:
    def __init__(self, inner_chat: Any, tracker: "UsageTracker") -> None:
        self.completions = _TrackingCompletions(inner_chat.completions, tracker)


class UsageTracker:
    """Tracks OpenAI token usage across calls within a single benchmark case."""

    def __init__(self) -> None:
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.has_usage = False

    def reset(self) -> None:
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.has_usage = False

    def add(self, prompt_tokens: int, completion_tokens: int) -> None:
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.has_usage = True


class UsageTrackingOpenAIClient:
    """Transparent wrapper around openai.OpenAI that records token usage."""

    def __init__(self, inner_client: Any, tracker: UsageTracker) -> None:
        self.chat = _TrackingChat(inner_client.chat, tracker)


def estimate_cost_usd(
    model: str, prompt_tokens: int, completion_tokens: int
) -> float | None:
    """Estimate USD cost for known OpenAI models."""
    rates = MODEL_PRICING_PER_1M.get(model)
    if rates is None:
        return None
    in_rate, out_rate = rates
    return round(
        (prompt_tokens / 1_000_000.0) * in_rate
        + (completion_tokens / 1_000_000.0) * out_rate,
        6,
    )


def load_benchmark_cases(path: str | Path) -> list[BenchmarkCase]:
    """Load curated benchmark cases from JSON."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        BenchmarkCase(
            test_id=item["test_id"],
            difficulty=item["difficulty"],
            category=item["category"],
            question=item["question"],
            expected_behavior=item["expected_behavior"],
            expected_sql=item.get("expected_sql"),
            order_sensitive=bool(item.get("order_sensitive", False)),
        )
        for item in raw
    ]


def normalize_cell(value: Any) -> Any:
    """Normalize SQL cell values for deterministic result comparison."""
    if value is None:
        return None
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float, Decimal)):
        return ("num", round(float(value), 4))
    if isinstance(value, (dt.datetime, dt.date)):
        return ("dt", value.isoformat())
    return ("str", str(value).strip())


def normalize_rows(
    columns: list[str], rows: list[dict[str, Any]]
) -> list[tuple[Any, ...]]:
    """Convert row dicts into ordered tuples of normalized cell values."""
    return [
        tuple(normalize_cell(row.get(col)) for col in columns)
        for row in rows
    ]


def compare_results(
    expected_cols: list[str],
    expected_rows: list[dict[str, Any]],
    actual_cols: list[str],
    actual_rows: list[dict[str, Any]],
    *,
    order_sensitive: bool = False,
) -> tuple[bool, str | None]:
    """Compare expected vs actual execution rows accounting for order, NULLs, duplicates, and numeric precision."""
    if len(expected_cols) != len(actual_cols):
        return (
            False,
            f"Column count mismatch: expected {len(expected_cols)} ({expected_cols}), got {len(actual_cols)} ({actual_cols}).",
        )

    exp_norm = normalize_rows(expected_cols, expected_rows)
    act_norm = normalize_rows(actual_cols, actual_rows)

    if len(exp_norm) != len(act_norm):
        return (
            False,
            f"Row count mismatch: expected {len(exp_norm)}, got {len(act_norm)}.",
        )

    if order_sensitive:
        if exp_norm != act_norm:
            return False, "Row values or ordering did not match expected output."
        return True, None

    if Counter(exp_norm) != Counter(act_norm):
        return False, "Multiset of result rows did not match expected output."
    return True, None


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


class BenchmarkEvaluator:
    """Runs curated benchmark cases through the full Phase 3-6 pipeline."""

    def __init__(
        self,
        *,
        db_manager: DynamicDatabaseManager,
        model: str | None = None,
        client: Any | None = None,
        timeout_seconds: int = 10,
        max_rows: int = 1000,
    ) -> None:
        self._db_manager = db_manager
        self._model = model or os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL
        self._tracker = UsageTracker()

        if client is None:
            api_key = os.getenv("OPENAI_API_KEY", "").strip()
            if not api_key:
                raise ValueError("OPENAI_API_KEY is missing; cannot run live benchmark.")
            from openai import OpenAI

            raw_client = OpenAI(api_key=api_key, timeout=30.0)
            tracked_client: Any = UsageTrackingOpenAIClient(raw_client, self._tracker)
        else:
            tracked_client = UsageTrackingOpenAIClient(client, self._tracker)

        self._validator = SQLValidator(max_rows=max_rows)
        self._executor = QueryExecutor(
            timeout_seconds=timeout_seconds,
            max_rows=max_rows,
            require_non_superuser=True,
            validator=self._validator,
        )
        self._detector = AmbiguityDetector(model=self._model, client=tracked_client)
        self._generator = SQLGenerator(model=self._model, client=tracked_client)
        self._verifier = AnswerVerifier(
            validator=self._validator,
            executor=self._executor,
            ambiguity_detector=self._detector,
            sql_generator=self._generator,
            correction_client=tracked_client,
            model=self._model,
        )

    def evaluate_cases(self, cases: list[BenchmarkCase]) -> EvaluationReport:
        """Execute all benchmark cases and aggregate overall & difficulty-wise metrics."""
        if not self._db_manager.is_connected or self._db_manager.current_schema is None:
            raise RuntimeError("Database manager must be connected before running benchmark.")

        results: list[CaseEvaluationResult] = []
        schema = self._db_manager.current_schema

        for case in cases:
            self._tracker.reset()
            copilot = ConversationCopilot(
                ambiguity_detector=self._detector,
                sql_generator=self._generator,
            )

            expected_rows_raw: list[dict[str, Any]] = []
            expected_rows: list[dict[str, Any]] = []
            expected_cols: list[str] = []
            if case.expected_behavior == "answer" and case.expected_sql:
                gt_exec = self._executor.execute(case.expected_sql, self._db_manager)
                if not gt_exec.success:
                    raise RuntimeError(
                        f"Ground-truth SQL failed for {case.test_id}: {gt_exec.error_message}"
                    )
                expected_cols = gt_exec.columns
                expected_rows_raw = gt_exec.rows
                expected_rows = _json_safe(gt_exec.rows)

            started = time.perf_counter()
            report = self._verifier.run_pipeline(
                case.question,
                self._db_manager,
                copilot=copilot,
                conversation_id=f"bench_{case.test_id}",
            )
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

            p_tok = self._tracker.prompt_tokens if self._tracker.has_usage else None
            c_tok = self._tracker.completion_tokens if self._tracker.has_usage else None
            cost = (
                estimate_cost_usd(self._model, p_tok, c_tok)
                if p_tok is not None and c_tok is not None
                else None
            )

            actual_behavior = report.overall_status
            generated_sql = report.final_sql
            exec_res = report.final_execution_result

            if case.expected_behavior in ("clarification_needed", "cannot_determine"):
                matched = actual_behavior == case.expected_behavior
                results.append(
                    CaseEvaluationResult(
                        test_id=case.test_id,
                        difficulty=case.difficulty,
                        category=case.category,
                        question=case.question,
                        expected_behavior=case.expected_behavior,
                        actual_behavior=actual_behavior,
                        passed=matched,
                        sql_generated=False,
                        schema_valid=True,
                        execution_success=True,
                        result_accurate=matched,
                        ambiguity_handled_correctly=matched,
                        generated_sql=generated_sql,
                        expected_sql=case.expected_sql,
                        latency_ms=latency_ms,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        estimated_cost_usd=cost,
                        failure_reason=None
                        if matched
                        else f"Expected '{case.expected_behavior}', got '{actual_behavior}' ({report.detected_issues}).",
                    )
                )
                continue

            sql_generated = bool(generated_sql)
            schema_valid = (
                bool(generated_sql)
                and self._validator.validate(generated_sql, schema).is_valid
            )
            execution_success = bool(exec_res and exec_res.success)

            actual_rows: list[dict[str, Any]] = []
            result_accurate = False
            failure_reason: str | None = None

            if not sql_generated:
                failure_reason = f"No SQL generated (status={actual_behavior}, issues={report.detected_issues})."
            elif not execution_success:
                failure_reason = (
                    exec_res.error_message
                    if exec_res and exec_res.error_message
                    else f"Execution failed (status={actual_behavior}, issues={report.detected_issues})."
                )
            else:
                assert exec_res is not None
                actual_rows = _json_safe(exec_res.rows)
                ok, cmp_msg = compare_results(
                    expected_cols,
                    expected_rows_raw,
                    exec_res.columns,
                    exec_res.rows,
                    order_sensitive=case.order_sensitive,
                )
                result_accurate = ok
                if not ok:
                    failure_reason = cmp_msg

            results.append(
                CaseEvaluationResult(
                    test_id=case.test_id,
                    difficulty=case.difficulty,
                    category=case.category,
                    question=case.question,
                    expected_behavior=case.expected_behavior,
                    actual_behavior=actual_behavior,
                    passed=result_accurate,
                    sql_generated=sql_generated,
                    schema_valid=schema_valid,
                    execution_success=execution_success,
                    result_accurate=result_accurate,
                    ambiguity_handled_correctly=True,
                    generated_sql=generated_sql,
                    expected_sql=case.expected_sql,
                    expected_rows=expected_rows,
                    actual_rows=actual_rows,
                    latency_ms=latency_ms,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    estimated_cost_usd=cost,
                    failure_reason=failure_reason,
                )
            )

        return self._build_report(schema.database, results)

    def _build_report(
        self, database_name: str, results: list[CaseEvaluationResult]
    ) -> EvaluationReport:
        total = len(results)
        passed = sum(1 for r in results if r.passed)
        failed = total - passed

        answer_cases = [r for r in results if r.expected_behavior == "answer"]
        amb_cases = [
            r
            for r in results
            if r.expected_behavior in ("clarification_needed", "cannot_determine")
        ]

        def pct(num: int, den: int) -> float:
            return round((num / den) * 100.0, 2) if den > 0 else 0.0

        difficulty_metrics: dict[str, dict[str, Any]] = {}
        for level in ("Easy", "Medium", "Hard"):
            subset = [r for r in results if r.difficulty == level]
            sub_passed = sum(1 for r in subset if r.passed)
            difficulty_metrics[level] = {
                "total": len(subset),
                "passed": sub_passed,
                "failed": len(subset) - sub_passed,
                "accuracy_pct": pct(sub_passed, len(subset)),
            }

        avg_latency = (
            round(sum(r.latency_ms for r in results) / total, 2) if total > 0 else 0.0
        )

        token_cases = [r for r in results if r.prompt_tokens is not None]
        total_p = sum(r.prompt_tokens or 0 for r in token_cases) if token_cases else None
        total_c = sum(r.completion_tokens or 0 for r in token_cases) if token_cases else None
        cost_cases = [r for r in results if r.estimated_cost_usd is not None]
        total_cost = (
            round(sum(r.estimated_cost_usd or 0.0 for r in cost_cases), 6)
            if cost_cases
            else None
        )

        return EvaluationReport(
            generated_at_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
            database_name=database_name,
            model=self._model,
            total_cases=total,
            executed_cases=total,
            skipped_cases=0,
            passed_cases=passed,
            failed_cases=failed,
            overall_accuracy_pct=pct(passed, total),
            sql_generation_rate_pct=pct(
                sum(1 for r in answer_cases if r.sql_generated), len(answer_cases)
            ),
            schema_accuracy_pct=pct(
                sum(1 for r in answer_cases if r.schema_valid), len(answer_cases)
            ),
            execution_success_rate_pct=pct(
                sum(1 for r in answer_cases if r.execution_success), len(answer_cases)
            ),
            result_accuracy_pct=pct(
                sum(1 for r in answer_cases if r.result_accurate), len(answer_cases)
            ),
            ambiguity_accuracy_pct=pct(
                sum(1 for r in amb_cases if r.ambiguity_handled_correctly),
                len(amb_cases),
            ),
            difficulty_metrics=difficulty_metrics,
            avg_latency_ms=avg_latency,
            total_prompt_tokens=total_p,
            total_completion_tokens=total_c,
            total_estimated_cost_usd=total_cost,
            results=results,
        )


def export_report_json(report: EvaluationReport, output_path: str | Path) -> Path:
    """Write structured evaluation report to JSON."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(asdict(report), indent=2, default=_json_safe),
        encoding="utf-8",
    )
    return target


def export_report_csv(report: EvaluationReport, output_path: str | Path) -> Path:
    """Write per-case evaluation results to CSV."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "test_id",
        "difficulty",
        "category",
        "question",
        "expected_behavior",
        "actual_behavior",
        "passed",
        "sql_generated",
        "schema_valid",
        "execution_success",
        "result_accurate",
        "latency_ms",
        "prompt_tokens",
        "completion_tokens",
        "estimated_cost_usd",
        "generated_sql",
        "expected_sql",
        "failure_reason",
    ]
    with target.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in report.results:
            row = asdict(r)
            writer.writerow({k: row.get(k) for k in fieldnames})
    return target
