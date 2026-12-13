# AI Text-to-SQL Copilot

![Python](https://img.shields.io/badge/Python-3.11%2B%20(verified%203.14.5)-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-14%2B%20(verified%2018.3)-336791?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.x-D71F00)
![OpenAI](https://img.shields.io/badge/OpenAI-Official%20SDK-412991?logo=openai&logoColor=white)
![SQLGlot](https://img.shields.io/badge/SQLGlot-AST%20Validator-0F766E)
![Streamlit](https://img.shields.io/badge/Streamlit-1.40%2B-FF4B4B?logo=streamlit&logoColor=white)

A modular, security-focused **AI Text-to-SQL Copilot** for PostgreSQL databases. It enables non-technical and analytical users to ask business questions in plain English, automatically inspects the connected database schema, detects ambiguous requests, generates PostgreSQL-compatible SQL via the OpenAI API, validates every query with SQLGlot AST parsing, executes queries inside read-only transactions using a non-superuser role, verifies results with bounded self-correction, and benchmarks end-to-end accuracy.

---

## 1. Project Overview

### Problem Statement
Business teams often rely on engineers or data analysts to write SQL queries for routine questions—such as revenue breakdowns, customer retention, refund trends, or operational bottlenecks. Allowing an LLM to generate and run arbitrary SQL directly against a database introduces serious risks: hallucinated table/column names, silent wrong answers, SQL injection, accidental `UPDATE`/`DELETE`/`DROP` operations, and credential exposure.

### How This System Solves It
1. **Dynamic PostgreSQL Connectivity:** Users connect to any local or remote PostgreSQL database (`company_a_db`, `shopsphere_db`, `food_delivery_db`, `saas_business_db`, or external SSL-enabled PostgreSQL hosts) without hardcoding schemas.
2. **Automatic Schema Discovery:** On connection, SQLAlchemy inspects tables, columns, data types, primary keys, foreign keys, and `CHECK` constraints.
3. **Ambiguity & Follow-up Resolution:** Before generating SQL, an ambiguity detector checks whether the question is underspecified and asks targeted clarification questions (rendered with interactive tick-mark checkboxes in the UI), while preserving context for conversational follow-ups and corrections.
4. **Schema-Grounded SQL Generation:** The OpenAI SDK generates PostgreSQL SQL strictly from the inspected schema and refuses questions referencing missing tables or columns.
5. **Defense-in-Depth Validation & Read-Only Execution:** SQLGlot parses the generated SQL into a PostgreSQL AST, blocks non-`SELECT` statements/comments/multi-statements, enforces a configurable `LIMIT` (default `1000`), and executes inside `SET LOCAL TRANSACTION READ ONLY` with a `statement_timeout` (default `10s`) as a non-superuser role (`copilot_readonly`).
6. **Verification & Bounded Self-Correction:** Structural AST checks and result sanity checks (`NULL`s, empty sets, duplicates) validate the output, with up to **2** re-validated self-correction attempts on execution or structural failures.

### Implemented vs. Planned Features

| Status | Scope |
|---|---|
| **Implemented** | Dynamic local & remote PostgreSQL connection (`sslmode`), schema discovery (including `CHECK` constraints), OpenAI NL-to-SQL generation, ambiguity detection & tick-mark clarifications, conversational follow-ups/corrections, SQLGlot AST safety validation, read-only & non-superuser execution, answer verification & bounded self-correction, 32-case automated benchmark + 45-question multi-DB test bank, 4 sample PostgreSQL databases, and Streamlit UI. |
| **Planned / Not Yet Built** | User authentication / SSO (e.g., OAuth/SAML) for public multi-user hosting, persistent external audit/query-history database, interactive chart generation for query results, and automated CI/CD pipeline. |

---

## 2. Key Features

- **Natural-Language to SQL Generation (`app/sql_generator.py`):** Uses the official `openai` Python SDK (`gpt-4o-mini` by default) with structured JSON output, returning SQL, plain-English explanation, tables/columns used, and assumptions.
- **Dynamic Local & Remote Database Connection (`app/connection_manager.py`):** Supports local databases and remote PostgreSQL hosts with `Host/IP`, `Port`, `Database`, `Username`, masked `Password`, `SSL Mode` (`require`, `verify-full`, `prefer`, `disable`), and connection testing.
- **Automatic Schema Discovery (`app/connection_manager.py`):** Dynamically inspects tables, column names, data types, primary keys, foreign key relationships, and PostgreSQL `CHECK` constraints.
- **SQL Validation & Read-Only Execution (`app/sql_validator.py`, `app/query_executor.py`):** SQLGlot PostgreSQL AST validation blocks `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `CREATE`, writable CTEs, `INTO`, `FOR UPDATE`, SQL comments (`--`, `/* */`), multiple statements, and dangerous system functions (`pg_sleep`, `pg_read_file`, `dblink`). Executes inside `SET LOCAL TRANSACTION READ ONLY` with `statement_timeout` (10s default), `max_rows` (1000 default), and `require_non_superuser=True`.
- **Ambiguity Handling (`app/ambiguity_detector.py`):** Detects vague metrics/timeframes (e.g., *"Show best customers"*, *"Show top 5 products"*, *"Show monthly sales"*) and asks focused clarification questions instead of guessing.
- **Conversational Follow-up Questions (`app/conversation_manager.py`):** Maintains turn history per `conversation_id` and database so follow-ups (e.g., *"Only from Bengaluru"*) and corrections (e.g., *"Actually make it top 3"*) preserve prior intent.
- **Result Verification & Error Correction (`app/answer_verifier.py`):** Performs deterministic AST checks (JOIN conditions, `WHERE` filters, aggregations/`GROUP BY`, `ORDER BY`/`LIMIT`) and result checks (empty sets, `NULL`s, duplicate rows), plus up to 2 re-validated self-correction attempts.
- **Database Switching & Session Isolation (`app/connection_manager.py`, `app/copilot_service.py`):** Switching databases disposes the old SQLAlchemy engine, clears cached schema metadata, and resets conversation and query history so context never leaks across databases or user sessions.
- **Evaluation & Benchmarking (`app/evaluator.py`, `scripts/run_benchmark.py`):** Evaluates SQL generation, schema validity, execution success, result accuracy (accounting for row order, `NULL`s, duplicates, and numeric precision), ambiguity handling, latency, and token/cost usage, exporting JSON and CSV reports.

---

## 3. Interactive Architecture Diagram

> **Interactive Viewer:** Open [docs/architecture.html](docs/architecture.html) locally in any browser for **Zoom In/Out**, **Rotate Left/Right**, **Drag/Pan**, **Fit to Screen**, and **Reset View** controls. *(GitHub's native Markdown Mermaid renderer displays the diagram statically and does not provide rotation controls.)*

```mermaid
flowchart TD
    U["User (Business Question / Follow-up)"] --> UI["Streamlit UI (streamlit_app.py)"]
    UI --> CS["CopilotSessionService (app/copilot_service.py)"]
    CS --> CM["DynamicDatabaseManager (app/connection_manager.py)"]
    CM -->|"Local / Remote SSL + Read-Only Role"| PG[("PostgreSQL Databases: company_a_db, shopsphere_db, food_delivery_db, saas_business_db")]
    CM -->|"Tables, Columns, PKs, FKs, CHECK Constraints"| SD["Schema Discovery Snapshot"]
    SD --> AD["AmbiguityDetector & ConversationCopilot (app/ambiguity_detector.py, app/conversation_manager.py)"]
    AD -->|"Ambiguous"| CLAR["Clarification Questions (Tick-mark UI)"]
    CLAR --> U
    AD -->|"Clear / Resolved Intent"| SG["OpenAI SQLGenerator (app/sql_generator.py)"]
    SG -->|"PostgreSQL SQL + Explanation"| SV["SQLValidator (app/sql_validator.py - SQLGlot AST)"]
    SV -->|"Blocked (DDL/DML/Comments/Multi-Stmt)"| ERR["Safe Rejection Message"]
    SV -->|"Validated Read-Only SELECT + LIMIT"| QE["QueryExecutor (app/query_executor.py)"]
    QE -->|"SET LOCAL TRANSACTION READ ONLY + Timeout"| PG
    PG -->|"Rows / Error"| AV["AnswerVerifier (app/answer_verifier.py)"]
    AV -->|"Execution Error / Structural Defect (max 2 retries)"| SV
    AV -->|"Checks Passed / Warning + Result Table"| UI
    EV["BenchmarkEvaluator (app/evaluator.py, benchmarks/, scripts/run_benchmark.py)"] -->|"32-Case Suite"| CS
    EV -->|"JSON & CSV Reports"| UI
```

---

## 4. Challenges Faced During Development

| Issues | Root Cause | Solution | Reason |
|---|---|---|---|
| `psql` command not recognized in Windows terminals | PostgreSQL 18 `bin` directory was not added to User/Machine `PATH` after installation | Added `C:\Program Files\PostgreSQL\18\bin` to User `PATH` and documented it in setup | Allows direct CLI access to `psql` and `pg_isready` across terminals |
| `SQLGenerator` over-refused derived metrics like `"revenue"` | Strict schema-only prompt caused `gpt-4o-mini` to reject `"revenue"` when no literal `revenue` column existed | Updated `SYSTEM_PROMPT` in `app/sql_generator.py` to permit standard derived expressions (e.g., `quantity * unit_price`) from existing columns | Prevents false `schema_mismatch` rejections while still blocking invented tables/columns |
| Wrong/capitalized status filter values (e.g., `WHERE payment_status = 'Paid'` returning 0 rows) | Schema context only listed column names/types without enum/status values | Extended `inspect_schema()` to read PostgreSQL `CHECK` constraints via SQLAlchemy and included them in `format_schema_context()` | Gives the LLM exact lowercase status values (`'paid'`, `'succeeded'`, `'delivered'`) without querying table rows |
| Clear Medium/Hard questions triggered unnecessary clarification prompts | `AmbiguityDetector` treated explicit terms like `"total orders"` or `"active subscriptions"` as ambiguous | Refined `AMBIGUITY_SYSTEM_PROMPT` in `app/ambiguity_detector.py` so queries with explicit metrics, statuses, or groupings proceed directly | Reduced false clarifications in live 21-query diagnostic from `15/21` non-passing to `13/21` `checks_passed` with `0` SQL errors |
| `SQLValidator` falsely rejected aliased CTE columns (`WITH big_orders AS (...) SELECT b.amount FROM big_orders b`) | `SQLValidator` skipped CTE table names during table validation without registering their aliases (`b`) | Added `derived_aliases` tracking in `app/sql_validator.py` for CTE aliases and subquery aliases | Preserves strict column validation on real tables while supporting valid PostgreSQL CTEs |
| `datetime` ground-truth comparisons failed in benchmark evaluation | `evaluate_cases()` converted expected `datetime` cells to ISO strings before calling `compare_results()`, causing `("str", ...)` vs `("dt", ...)` type-tag mismatch | Passed raw `gt_exec.rows` to `compare_results()` and kept JSON-safe conversion only for report serialization | Eliminated false-negative comparison failures on timestamp columns (fixing `E08`) |
| Browser password autofill overrode server-side `.env` read-only credentials in Streamlit | `streamlit_app.py` preferred non-empty `st.text_input` value over `COMPANY_A_RO_DB_PASSWORD` | Added **"Use .env read-only password"** checkbox and prioritized `env_ro_pw` on the server when checked | Prevents browser autofill from breaking local testing while never rendering passwords in HTML |
| Port `8501` conflict and Windows `Invoke-WebRequest` console buffer error *(general engineering challenge)* | Another local app occupied `localhost:8501`, and non-interactive PowerShell 5.1 threw `Access is denied (0x5)` on `Invoke-WebRequest` | Bound Streamlit explicitly to `127.0.0.1:8502` and probed `/_stcore/health` with Python `urllib.request` | Ensures clean local hosting and reliable automated health checks |

---

## 5. Project Evaluation

### Benchmark Methodology
- **Controlled Test Database:** `company_a_db` (6 tables, 42 seeded rows across departments, employees, customers, products, orders, and order items), queried as non-superuser `copilot_readonly`.
- **Independent Ground Truth:** [benchmarks/company_a_benchmark.json](benchmarks/company_a_benchmark.json) contains **32** hand-authored business questions (10 Easy, 12 Medium, 10 Hard) with independently written `expected_sql` or expected behavior (`clarification_needed` / `cannot_determine`).
- **Result Comparison:** `compare_results()` in `app/evaluator.py` executes `expected_sql` independently against `company_a_db` and compares result sets against the AI-generated pipeline output—accounting for `order_sensitive` ordering, `NULL` equivalence, duplicate row multisets, and numeric `Decimal`/float tolerance (`1e-4`).

### Measured Results (`company_a_db`, `gpt-4o-mini`, `scripts/run_benchmark.py`)

| Evaluation Metric | What It Measures | Testing Method | Actual Result |
|---|---|---|---|
| **Overall Benchmark Accuracy** | End-to-end pass rate across all 32 cases (answer + ambiguity + missing-schema) | `scripts/run_benchmark.py` (`reports/company_a_benchmark_report.json`) | **90.62%** (`29 / 32` passed, `3` failed) |
| **Difficulty-Wise Accuracy** | Accuracy split by Easy / Medium / Hard questions | `scripts/run_benchmark.py` | **Easy:** `100.0%` (`10/10`) · **Medium:** `91.67%` (`11/12`) · **Hard:** `80.0%` (`8/10`) |
| **SQL Generation Rate** | % of answerable cases where valid SQL was produced | `scripts/run_benchmark.py` (28 answer cases) | **92.86%** (`26 / 28`; 2 cases over-clarified) |
| **Schema Correctness** | % of generated queries referencing valid schema tables/columns | `SQLValidator.validate()` in `scripts/run_benchmark.py` | **92.86%** (`26 / 28`) |
| **SQL Execution Success Rate** | % of answerable cases executing cleanly without PostgreSQL errors | `QueryExecutor.execute()` in `scripts/run_benchmark.py` | **92.86%** (`26 / 28`) |
| **Result Accuracy** | % of answerable cases matching independent ground-truth rows | `compare_results()` in `scripts/run_benchmark.py` | **89.29%** (`25 / 28`; `H04` negation query returned 0 vs 4 rows) |
| **Ambiguity & Edge-Case Handling** | % of ambiguous/missing-schema cases handled without guessing | `scripts/run_benchmark.py` (4 cases: `E10`, `M11`, `M12`, `H10`) | **100.0%** (`4 / 4`) |
| **Average Query Latency** | Mean end-to-end time (ambiguity + SQL gen + validation + execution) | `time.perf_counter()` per benchmark case | **3,490.62 ms** per case |
| **API Token Usage & Cost** | Total tokens and estimated USD cost across the 32-case run | `UsageTrackingOpenAIClient` (`gpt-4o-mini` rates) | **67,081** input / **5,865** output tokens (**$0.013579**) |
| **Automated Unit & Integration Suite** | Phases 1–9 + multi-DB + external connection + AppTest checks | `python -m unittest discover -s tests -v` | **64 / 64 passed** (`24.61s`, 0 failed, 0 skipped) |
| **45-Question Multi-DB Batch Benchmark** | Full 45-case batch across `shopsphere_db`, `food_delivery_db`, `saas_business_db` | Question bank created in `benchmarks/multi_db_advanced_questions.json` | **Not yet measured** as a full batch *(21-case live diagnostic ran: `13/21` `checks_passed`, `0` SQL errors)* |

> **Target vs. Measured:** All figures above are **actual measured outputs** from `reports/company_a_benchmark_report.json` and `unittest` runs—no target metrics are presented as achieved results.

---

## 6. Technology Stack and Reasons

| Technology | Purpose | Why This Technology |
|---|---|---|
| **Python 3.14 (3.11+ compatible)** | Core backend runtime | Strong ecosystem for database drivers, OpenAI SDK, AST parsing, and rapid UI integration |
| **PostgreSQL 18** | Target relational database engine | Rich SQL dialect (CTEs, window functions, `CHECK` constraints), read-only transactions, and role-based access control |
| **SQLAlchemy 2.x** | Database engine management & schema inspection | Provides dialect-agnostic `inspect()` metadata discovery (tables, columns, PKs, FKs, `CHECK`s) and safe URL construction |
| **psycopg 3 (`psycopg[binary]`)** | PostgreSQL database driver | Modern native Python driver with clean SQLAlchemy 2.x integration (`postgresql+psycopg://`) and transaction control |
| **OpenAI Python SDK (`openai`)** | Natural-language ambiguity & SQL generation | Official SDK with structured JSON mode (`response_format={"type": "json_object"}`) and token usage metadata without heavy agent frameworks like LangChain |
| **SQLGlot (`sqlglot`)** | SQL parsing & AST safety validation | Parses PostgreSQL dialect into an inspectable AST to enforce `SELECT`-only queries, block writable CTEs/comments/DDL/DML, and validate schema references |
| **Streamlit (`streamlit`)** | Interactive web frontend & `AppTest` testing | Enables rapid, clean UI development for chat, SQL preview, schema explorer, and evaluation metrics in pure Python |
| **python-dotenv & Pydantic** | Configuration & settings validation | Loads secrets safely from `.env` and validates structured configuration models |
| **unittest & unittest.mock** | Automated testing framework | Built-in Python test runner covering unit tests, mocked OpenAI flows, live PostgreSQL integration, and Streamlit `AppTest` |

---

## 7. Project Structure

```text
text-sql_query/
├── app/
│   ├── __init__.py
│   ├── config.py               # Env-based multi-company database configuration
│   ├── db.py                   # Phase 1 SQLAlchemy engine cache & health check
│   ├── connection_manager.py   # Dynamic local/remote connection, SSL, & schema inspector
│   ├── sql_generator.py        # OpenAI NL-to-SQL service with schema validation
│   ├── ambiguity_detector.py   # Ambiguity detection & follow-up/correction resolver
│   ├── conversation_manager.py # Per-session & per-database conversation context
│   ├── sql_validator.py        # SQLGlot PostgreSQL AST safety validator & row limiter
│   ├── query_executor.py       # Read-only, timeout-enforced, non-superuser executor
│   ├── answer_verifier.py      # Structural & result verification + max-2 self-correction
│   ├── evaluator.py            # Benchmark runner, result comparator, JSON/CSV exporter
│   └── copilot_service.py      # Session-isolated orchestrator for the Streamlit UI
├── benchmarks/
│   ├── company_a_benchmark.json         # 32-case curated ground-truth benchmark
│   └── multi_db_advanced_questions.json # 45 advanced questions (15 per DB)
├── docs/
│   └── architecture.html       # Standalone interactive Mermaid diagram viewer
├── reports/
│   ├── company_a_benchmark_report.json  # Measured Phase 7 JSON report
│   └── company_a_benchmark_report.csv   # Measured Phase 7 CSV report
├── scripts/
│   ├── verify_db.py            # CLI PostgreSQL connectivity check
│   ├── run_benchmark.py        # CLI runner for the 32-case benchmark
│   ├── seed_shopsphere.py      # Reproducible Indian e-commerce seed script
│   ├── seed_food_delivery.py   # Reproducible food delivery seed script
│   └── seed_saas_business.py   # Reproducible B2B SaaS seed script
├── sql/
│   ├── company_a/              # 6-table B2B sales DB + read-only role template
│   ├── shopsphere/             # 10-table e-commerce DB + read-only role grant + README
│   ├── food_delivery/          # 13-table food delivery DB + read-only role grant
│   └── saas_business/          # 10-table B2B SaaS DB + read-only role grant
├── tests/                      # 64 automated unit, security, live DB, & UI tests
├── streamlit_app.py            # Streamlit frontend (Copilot, History, Evaluation)
├── requirements.txt
├── .env.example
└── .gitignore
```

---

## 8. Setup and Usage (Windows)

### Prerequisites
- **Python 3.11+** (verified on Python 3.14.5)
- **PostgreSQL 14+** (verified on PostgreSQL 18.3) with `C:\Program Files\PostgreSQL\18\bin` on your `PATH`
- **OpenAI API key**

### Installation & Configuration
1. **Create and activate the virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```
3. **Configure `.env` (never committed to Git):**
   ```powershell
   Copy-Item .env.example .env
   ```
   Fill in `.env` with:
   - `OPENAI_API_KEY` (and optional `OPENAI_MODEL`, defaults to `gpt-4o-mini`)
   - `COMPANY_A_DB_HOST`, `COMPANY_A_DB_PORT`, `COMPANY_A_DB_NAME`, `COMPANY_A_DB_USER`, `COMPANY_A_DB_PASSWORD`
   - `COMPANY_A_RO_DB_USER`, `COMPANY_A_RO_DB_PASSWORD` (for `copilot_readonly`)

4. **Initialize databases and read-only role:**
   ```powershell
   # 1. Company A (benchmark database)
   psql -U postgres -c "CREATE DATABASE company_a_db;"
   psql -U postgres -d company_a_db -f sql/company_a/01_schema.sql
   psql -U postgres -d company_a_db -f sql/company_a/02_seed.sql
   psql -U postgres -d company_a_db -f sql/company_a/03_readonly_role.sql

   # 2. ShopSphere (10-table e-commerce database)
   psql -U postgres -c "CREATE DATABASE shopsphere_db;"
   psql -U postgres -d shopsphere_db -f sql/shopsphere/01_schema.sql
   psql -U postgres -d shopsphere_db -f sql/shopsphere/02_readonly_role.sql
   .\.venv\Scripts\python.exe scripts/seed_shopsphere.py

   # 3. Food Delivery (13-table database)
   psql -U postgres -c "CREATE DATABASE food_delivery_db;"
   psql -U postgres -d food_delivery_db -f sql/food_delivery/01_schema.sql
   psql -U postgres -d food_delivery_db -f sql/food_delivery/02_readonly_role.sql
   .\.venv\Scripts\python.exe scripts/seed_food_delivery.py

   # 4. SaaS Business (10-table database)
   psql -U postgres -c "CREATE DATABASE saas_business_db;"
   psql -U postgres -d saas_business_db -f sql/saas_business/01_schema.sql
   psql -U postgres -d saas_business_db -f sql/saas_business/02_readonly_role.sql
   .\.venv\Scripts\python.exe scripts/seed_saas_business.py
   ```
   *(Before running `03_readonly_role.sql`, replace `CHANGE_ME_READONLY_PASSWORD` with a strong password matching `COMPANY_A_RO_DB_PASSWORD` in `.env`.)*

### Run Commands
```powershell
# Launch Streamlit Copilot UI
.\.venv\Scripts\streamlit.exe run streamlit_app.py --server.address 127.0.0.1 --server.port 8502

# Run all 64 automated tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Run the 32-case benchmark suite
.\.venv\Scripts\python.exe scripts/run_benchmark.py

# Verify Phase 1 DB connectivity
.\.venv\Scripts\python.exe scripts/verify_db.py
```

---

## 9. Security and Limitations

### Security Controls Implemented
- **Credential Protection:** `.env` and `.venv/` are excluded via `.gitignore`; `ConnectionParams` uses `field(repr=False)` on `password`; error handlers scrub passwords and API keys before returning messages.
- **Least-Privilege Database Role:** Application query execution enforces `require_non_superuser=True` (`QueryExecutor` refuses execution if `current_setting('is_superuser') == 'on'`) and uses `copilot_readonly` (`NOSUPERUSER`, `SELECT`-only).
- **Multi-Layer SQL Validation:** SQLGlot AST parsing blocks DDL/DML, writable CTEs, comments, multiple statements, and system catalog tables; PostgreSQL runs every query inside `SET LOCAL TRANSACTION READ ONLY` with `statement_timeout` (10s) and `LIMIT 1000`.
- **Remote SSL Support:** Remote PostgreSQL connections default to `sslmode=require` in the UI.

### Known Limitations
- **Not Hardened for Public Multi-Tenant Exposure:** No built-in user login/SSO, API rate limiting, or reverse-proxy TLS termination—intended for local or controlled internal deployment behind an auth proxy.
- **LLM Accuracy Ceiling:** `gpt-4o-mini` scored `90.62%` on the 32-case `company_a_db` benchmark; complex negation queries (`H04`) and occasional over-clarifications (`M08`, `H03`, and some multi-DB questions) can still occur.
- **Remote Live Connection Testing:** External PostgreSQL handling was verified against an unreachable local port (`127.0.0.1:59999`), `pg_hba.conf` error mocks, and isolated test engines; no live cloud PostgreSQL instance was connected during testing.
- **UI Deprecation Notice:** Streamlit `1.68.0` logs a non-fatal deprecation warning for `use_container_width` (scheduled for removal after `2025-12-31`).
