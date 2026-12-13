"""CLI script to run the Phase 7 benchmark suite against controlled company_a_db."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import load_database_config
from app.connection_manager import ConnectionParams, DynamicDatabaseManager
from app.evaluator import (
    BenchmarkEvaluator,
    export_report_csv,
    export_report_json,
    load_benchmark_cases,
)


def main() -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    ro_user = os.getenv("COMPANY_A_RO_DB_USER")
    ro_pw = os.getenv("COMPANY_A_RO_DB_PASSWORD")
    if not ro_user or not ro_pw:
        print("Missing COMPANY_A_RO_DB_USER or COMPANY_A_RO_DB_PASSWORD in .env.")
        return 1

    cfg = load_database_config("company_a")
    params = ConnectionParams(
        host=cfg.host,
        port=cfg.port,
        database=cfg.database,
        username=ro_user,
        password=ro_pw,
    )

    mgr = DynamicDatabaseManager()
    conn_res = mgr.connect(params)
    if not conn_res.success:
        print(f"Database connection failed: {conn_res.message}")
        return 1

    try:
        cases = load_benchmark_cases(PROJECT_ROOT / "benchmarks" / "company_a_benchmark.json")
        evaluator = BenchmarkEvaluator(db_manager=mgr)
        report = evaluator.evaluate_cases(cases)

        json_path = export_report_json(
            report, PROJECT_ROOT / "reports" / "company_a_benchmark_report.json"
        )
        csv_path = export_report_csv(
            report, PROJECT_ROOT / "reports" / "company_a_benchmark_report.csv"
        )

        print(f"Benchmark completed: {report.passed_cases}/{report.total_cases} passed ({report.overall_accuracy_pct}%)")
        print(f"SQL generation rate: {report.sql_generation_rate_pct}%")
        print(f"Schema accuracy:     {report.schema_accuracy_pct}%")
        print(f"Execution success:   {report.execution_success_rate_pct}%")
        print(f"Result accuracy:     {report.result_accuracy_pct}%")
        print(f"Ambiguity handling:  {report.ambiguity_accuracy_pct}%")
        print(f"Difficulty metrics:  {report.difficulty_metrics}")
        print(f"Avg latency (ms):    {report.avg_latency_ms}")
        print(f"Tokens (in/out):     {report.total_prompt_tokens}/{report.total_completion_tokens}")
        print(f"Estimated cost USD:  {report.total_estimated_cost_usd}")
        print(f"JSON report: {json_path}")
        print(f"CSV report:  {csv_path}")

        failed = [r for r in report.results if not r.passed]
        if failed:
            print("\nFailed cases:")
            for f in failed:
                print(f"- {f.test_id} ({f.difficulty}): {f.question}")
                print(f"  reason: {f.failure_reason}")
                print(f"  generated_sql: {f.generated_sql}")
                print(f"  expected_sql:  {f.expected_sql}")
        return 0
    finally:
        mgr.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
