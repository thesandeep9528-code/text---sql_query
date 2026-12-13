"""Unit tests for Phase 7 BenchmarkEvaluator, result comparison, and reports."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine

from app.connection_manager import ConnectionParams, DynamicDatabaseManager
from app.evaluator import (
    BenchmarkCase,
    BenchmarkEvaluator,
    compare_results,
    export_report_csv,
    export_report_json,
    load_benchmark_cases,
)


def _make_sqlite_engine():
    engine = create_engine("sqlite:///:memory:", future=True)
    md = MetaData()
    t = Table(
        "customers",
        md,
        Column("id", Integer, primary_key=True),
        Column("full_name", String(100), nullable=False),
        Column("city", String(50), nullable=True),
    )
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            t.insert(),
            [
                {"id": 1, "full_name": "Alice", "city": "Bengaluru"},
                {"id": 2, "full_name": "Bob", "city": None},
                {"id": 3, "full_name": "Cara", "city": "Bengaluru"},
            ],
        )
    return engine


class TestBenchmarkDataset(unittest.TestCase):
    def test_dataset_has_at_least_30_unique_cases_and_all_difficulties(self) -> None:
        cases = load_benchmark_cases(
            Path(__file__).resolve().parent.parent / "benchmarks" / "company_a_benchmark.json"
        )
        self.assertGreaterEqual(len(cases), 30)
        ids = [c.test_id for c in cases]
        self.assertEqual(len(ids), len(set(ids)))
        difficulties = {c.difficulty for c in cases}
        self.assertEqual(difficulties, {"Easy", "Medium", "Hard"})


class TestResultComparison(unittest.TestCase):
    def test_order_insensitive_and_duplicates_and_nulls_and_decimals(self) -> None:
        ok, _ = compare_results(
            ["city", "amt"],
            [{"city": "Bengaluru", "amt": Decimal("1200.00")}, {"city": None, "amt": 500}],
            ["city", "total"],
            [{"city": None, "total": 500.0}, {"city": "Bengaluru", "total": 1200}],
            order_sensitive=False,
        )
        self.assertTrue(ok)

        # Duplicate count mismatch must fail
        ok_dup, _ = compare_results(
            ["city"],
            [{"city": "Bengaluru"}, {"city": "Bengaluru"}],
            ["city"],
            [{"city": "Bengaluru"}],
            order_sensitive=False,
        )
        self.assertFalse(ok_dup)

        # Order-sensitive mismatch must fail
        ok_ord, _ = compare_results(
            ["id"],
            [{"id": 1}, {"id": 2}],
            ["id"],
            [{"id": 2}, {"id": 1}],
            order_sensitive=True,
        )
        self.assertFalse(ok_ord)


class TestEvaluatorEndToEndUnit(unittest.TestCase):
    def test_evaluate_cases_and_export_reports(self) -> None:
        mgr = DynamicDatabaseManager(engine_factory=lambda _p: _make_sqlite_engine())
        mgr.connect(
            ConnectionParams("localhost", 5432, "test_db", "ro_user", "pw"),
            schema_name=None,
        )
        try:
            client = MagicMock()
            responses = [
                # Case 1 (Easy answer): detector -> sql_generator
                {
                    "intent_type": "new_question",
                    "is_ambiguous": False,
                    "resolved_question": "List all customer names ordered by full_name.",
                    "ambiguity_reason": None,
                    "clarification_questions": [],
                },
                {
                    "can_answer": True,
                    "sql": "SELECT full_name FROM customers ORDER BY full_name ASC;",
                    "explanation": "Lists customers.",
                    "tables_used": ["customers"],
                    "columns_used": ["customers.full_name"],
                    "assumptions": [],
                    "error": None,
                },
                # Case 2 (Medium ambiguous): detector only
                {
                    "intent_type": "new_question",
                    "is_ambiguous": True,
                    "resolved_question": None,
                    "ambiguity_reason": "Metric unclear.",
                    "clarification_questions": ["Which metric?"],
                },
            ]
            client.chat.completions.create.side_effect = [
                SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(p)))],
                    usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
                )
                for p in responses
            ]

            evaluator = BenchmarkEvaluator(db_manager=mgr, model="gpt-4o-mini", client=client)
            cases = [
                BenchmarkCase(
                    test_id="T1",
                    difficulty="Easy",
                    category="basic_select",
                    question="List all customer names ordered by full_name.",
                    expected_behavior="answer",
                    expected_sql="SELECT full_name FROM customers ORDER BY full_name ASC;",
                    order_sensitive=True,
                ),
                BenchmarkCase(
                    test_id="T2",
                    difficulty="Medium",
                    category="ambiguity",
                    question="Show best customers",
                    expected_behavior="clarification_needed",
                ),
            ]
            report = evaluator.evaluate_cases(cases)
            self.assertEqual(report.total_cases, 2)
            self.assertEqual(report.passed_cases, 2)
            self.assertEqual(report.overall_accuracy_pct, 100.0)
            self.assertEqual(report.total_prompt_tokens, 300)
            self.assertEqual(report.total_completion_tokens, 150)
            self.assertIsNotNone(report.total_estimated_cost_usd)

            with tempfile.TemporaryDirectory() as tmpdir:
                jpath = export_report_json(report, Path(tmpdir) / "report.json")
                cpath = export_report_csv(report, Path(tmpdir) / "report.csv")
                self.assertTrue(jpath.exists())
                self.assertTrue(cpath.exists())
                loaded = json.loads(jpath.read_text(encoding="utf-8"))
                self.assertEqual(loaded["passed_cases"], 2)
                with cpath.open(encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                self.assertEqual(len(rows), 2)
        finally:
            mgr.disconnect()


if __name__ == "__main__":
    unittest.main()
