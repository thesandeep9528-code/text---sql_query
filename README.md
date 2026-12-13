# AI Text-to-SQL Copilot

A modular, security-first **Text-to-SQL Copilot** for PostgreSQL built with **Python**, **SQLAlchemy**, **psycopg (v3)**, **OpenAI API**, **SQLGlot**, and **Streamlit**.

It connects dynamically to independent PostgreSQL databases, inspects schemas automatically, detects ambiguous questions, supports conversational follow-ups, validates generated SQL via AST parsing before execution, executes queries inside read-only transactions as a non-superuser role, verifies results with bounded self-correction, and includes an automated 32-case benchmark suite.

---

## Architecture & Pipeline

```text
User Question
   │
   ▼
[Phase 4] AmbiguityDetector & ConversationCopilot  ──(ambiguous)──▶ Clarification Questions
   │ (clear / resolved follow-up)
   ▼
[Phase 3] SQLGenerator (OpenAI SDK, schema-grounded JSON output)
   │
   ▼
[Phase 5] SQLValidator (SQLGlot PostgreSQL AST: SELECT-only, schema check, row limit)
   │
   ▼
[Phase 5] QueryExecutor (SET LOCAL TRANSACTION READ ONLY + statement_timeout + non-superuser check)
   │
   ▼
[Phase 6] AnswerVerifier (structural & result checks + up to 2 self-correction attempts)
   │
   ▼
[Phase 8] Streamlit UI (Copilot, Schema Explorer, Query History, Evaluation)
```

---

## Key Features

- **Dynamic PostgreSQL Connection (`app/connection_manager.py`)**: Connect and switch between multiple PostgreSQL databases (`company_a_db`, `shopsphere_db`, or any PostgreSQL DB) with automatic inspection of tables, columns, data types, primary keys, and foreign keys. Switching databases clears previous schema and conversation context.
- **Schema-Grounded NL-to-SQL (`app/sql_generator.py`)**: Uses the official `openai` Python SDK with strict schema grounding—refuses questions referencing non-existent tables or columns.
- **Ambiguity Detection & Follow-ups (`app/ambiguity_detector.py`, `app/conversation_manager.py`)**: Identifies underspecified metrics/timeframes and asks targeted clarification questions; resolves follow-ups and corrections per conversation and database.
- **Defense-in-Depth SQL Safety (`app/sql_validator.py`, `app/query_executor.py`)**:
  - SQLGlot PostgreSQL AST validation allowing only single-statement read-only `SELECT` queries.
  - Blocks `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `CREATE`, writable CTEs, `INTO`, `FOR UPDATE`, multiple statements, SQL comments (`--`, `/* */`), and dangerous system functions.
  - Executes inside `SET LOCAL TRANSACTION READ ONLY` with configurable `statement_timeout` (default `10s`) and row limit (default `1000` rows).
  - Enforces a non-superuser PostgreSQL role (`require_non_superuser=True`).
- **Answer Verification & Self-Correction (`app/answer_verifier.py`)**: Runs deterministic AST checks (JOIN conditions, WHERE filters, aggregations/GROUP BY, ORDER BY/LIMIT) and result sanity checks (empty sets, `NULL`s, duplicates), with up to **2** re-validated self-correction attempts on failures.
- **Automated Evaluation (`app/evaluator.py`, `benchmarks/`, `scripts/run_benchmark.py`)**: Evaluates 32 curated Easy/Medium/Hard business questions against independent ground-truth SQL and exports JSON & CSV reports.
- **Sample Databases (`sql/company_a/`, `sql/shopsphere/`)**:
  - `company_a_db`: 6-table B2B SaaS/sales dataset.
  - `shopsphere_db`: 10-table Indian e-commerce dataset (`1,000` customers, `15` categories, `200` products, `5,000` orders, `11,556` order items, `5,000` payments, `4,802` shipments, `2,000` reviews, `300` returns).

---

## Project Structure

```text
text-sql_query/
├── app/
│   ├── __init__.py
│   ├── config.py               # Environment-based database config
│   ├── db.py                   # Phase 1 engine registry & health check
│   ├── connection_manager.py   # Phase 2 dynamic connection & schema inspector
│   ├── sql_generator.py        # Phase 3 OpenAI NL-to-SQL service
│   ├── ambiguity_detector.py   # Phase 4 ambiguity & follow-up resolver
│   ├── conversation_manager.py # Phase 4 per-session/DB conversation context
│   ├── sql_validator.py        # Phase 5 SQLGlot PostgreSQL safety validator
│   ├── query_executor.py       # Phase 5 read-only, timeout-capped executor
│   ├── answer_verifier.py      # Phase 6 verification & bounded self-correction
│   ├── evaluator.py            # Phase 7 benchmark runner & JSON/CSV exporter
│   └── copilot_service.py      # Phase 8 session-isolated UI orchestrator
├── benchmarks/
│   └── company_a_benchmark.json
├── reports/
│   ├── company_a_benchmark_report.json
│   └── company_a_benchmark_report.csv
├── scripts/
│   ├── verify_db.py
│   ├── run_benchmark.py
│   └── seed_shopsphere.py
├── sql/
│   ├── company_a/
│   │   ├── 01_schema.sql
│   │   ├── 02_seed.sql
│   │   └── 03_readonly_role.sql
│   └── shopsphere/
│       ├── 01_schema.sql
│       ├── 02_readonly_role.sql
│       └── README.md
├── tests/                      # Unit & live PostgreSQL integration tests (56 tests)
├── streamlit_app.py            # Phase 8 Streamlit frontend
├── requirements.txt
├── .env.example
└── .gitignore
```

---

## Prerequisites

- **Python 3.11+** (verified on Python 3.14.5)
- **PostgreSQL 14+** (verified on PostgreSQL 18.3) with `psql` on `PATH`
- **OpenAI API key**

---

## Setup Instructions

1. **Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```
3. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` (never committed to Git) and set:
   - `OPENAI_API_KEY` (and optional `OPENAI_MODEL`, defaults to `gpt-4o-mini`)
   - `COMPANY_A_DB_*` and `COMPANY_A_RO_DB_*`
   - `SHOPSPHERE_DB_*` and `SHOPSPHERE_RO_DB_*` (if using ShopSphere)

4. **Initialize databases & non-superuser read-only role:**
   - **Company A (`company_a_db`):**
     ```powershell
     psql -U postgres -c "CREATE DATABASE company_a_db;"
     psql -U postgres -d company_a_db -f sql/company_a/01_schema.sql
     psql -U postgres -d company_a_db -f sql/company_a/02_seed.sql
     psql -U postgres -d company_a_db -f sql/company_a/03_readonly_role.sql
     ```
     *(Update the placeholder password in `03_readonly_role.sql` or `ALTER ROLE copilot_readonly` after running.)*
   - **ShopSphere (`shopsphere_db`):**
     ```powershell
     psql -U postgres -c "CREATE DATABASE shopsphere_db;"
     psql -U postgres -d shopsphere_db -f sql/shopsphere/01_schema.sql
     psql -U postgres -d shopsphere_db -f sql/shopsphere/02_readonly_role.sql
     .\.venv\Scripts\python.exe scripts/seed_shopsphere.py
     ```

---

## Running the Application & Tests

- **Launch Streamlit Copilot UI:**
  ```powershell
  .\.venv\Scripts\streamlit.exe run streamlit_app.py
  ```
- **Run all automated tests (56 tests across Phases 2–9):**
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  ```
- **Run the 32-case Phase 7 benchmark suite:**
  ```powershell
  .\.venv\Scripts\python.exe scripts/run_benchmark.py
  ```

---

## Latest Verified Benchmark Results (`company_a_db`, `gpt-4o-mini`)

| Metric | Value |
|---|---|
| Overall Accuracy | **90.62%** (29 / 32 passed) |
| Easy Accuracy | **100.0%** (10 / 10) |
| Medium Accuracy | **91.67%** (11 / 12) |
| Hard Accuracy | **80.0%** (8 / 10) |
| Ambiguity / Edge-Case Handling | **100.0%** (4 / 4) |
| Average Latency | `3490.62 ms` / case |
| Estimated API Cost | `$0.013579` (67,081 input / 5,865 output tokens) |

---

## Deployment & Security Checklist

- Always connect from the application using a **`NOSUPERUSER` read-only PostgreSQL role** (`copilot_readonly`).
- Store `OPENAI_API_KEY` and database passwords in `.env` or your host's secret manager—never commit `.env`.
- For non-local deployments, place Streamlit behind HTTPS and an authentication/reverse-proxy layer, and enable PostgreSQL TLS (`sslmode=require`).
