# 🤖 InsightDB — AI Text-to-SQL Copilot

![Python](https://img.shields.io/badge/Python-3.11%2B%20(verified%203.14.5)-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-14%2B%20(verified%2018.3)-336791?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.x-D71F00)
![OpenAI](https://img.shields.io/badge/OpenAI-Official%20SDK-412991?logo=openai&logoColor=white)
![SQLGlot](https://img.shields.io/badge/SQLGlot-AST%20Validator-0F766E)
![Streamlit](https://img.shields.io/badge/Streamlit-1.40%2B-FF4B4B?logo=streamlit&logoColor=white)
[![Live App](https://img.shields.io/badge/Live%20Demo-Streamlit%20Cloud-2563EB?logo=streamlit&logoColor=white)](https://text---sqlquery-bkbhr8zxp35akkrhja4mgq.streamlit.app/)

A modular, security-first **AI Text-to-SQL Copilot** for PostgreSQL. Ask business questions in plain English, automatically discover schemas, guard against cross-database mismatches, detect ambiguity with interactive tick-mark clarifications, validate SQL via AST parsing, execute safely in read-only transactions, verify answers with bounded self-correction, and benchmark end-to-end accuracy.

> 🚀 **Live Application:** [Open InsightDB on Streamlit Community Cloud](https://text---sqlquery-bkbhr8zxp35akkrhja4mgq.streamlit.app/)

---

## 1. 🎯 Project Overview

- **Business Problem:** Non-technical teams depend on engineers for ad-hoc SQL, while naive LLM-to-SQL tools risk hallucinated schemas, wrong database context, silent wrong metrics, SQL injection, and destructive queries (`DROP`/`DELETE`/`UPDATE`).
- **End-to-End Solution:**
  - Connects dynamically to **local or remote SSL-enabled PostgreSQL** databases (including **Neon**) without hardcoding schemas.
  - Inspects tables, columns, data types, PKs, FKs, and `CHECK` constraints automatically.
  - Detects **cross-database mismatches** before SQL generation and surfaces non-blocking toast warnings.
  - Detects **ambiguous questions** before SQL generation, renders **tick-mark clarification options**, and supports conversational follow-ups.
  - Validates every query with **SQLGlot AST parsing** and executes strictly inside **read-only transactions** using a **non-superuser** role.
  - Verifies results and self-corrects failed/defective SQL up to **2 times**, revalidating every retry.

### Implemented vs. Planned Scope

| Status | Capabilities |
|---|---|
| ✅ **Implemented** | • Dynamic Local & Remote PostgreSQL connection (`sslmode`, Neon `DATABASE_URL` / `NEON_DATABASE_URL` auto-fill)<br>• Automatic schema & `CHECK` constraint discovery<br>• Cross-database context guard (`app/schema_guard.py`) with mismatch toast alerts<br>• OpenAI NL-to-SQL generation (`gpt-4o-mini`) with reserved-keyword alias sanitization<br>• Ambiguity detection with smart tick-mark UI + conversational follow-ups<br>• SQLGlot AST validation + read-only, timeout-capped, non-superuser execution<br>• Structural & result verification with max-2 bounded self-correction<br>• 32-case benchmark suite + 45-question multi-DB test bank<br>• 4 PostgreSQL test databases (`company_a_db`, `shopsphere_db`, `food_delivery_db`, `saas_business_db`)<br>• **InsightDB V2** Light SaaS UI (`Copilot`, `Chat History`, `Evaluation`, `.streamlit/config.toml`) |
| 🗓️ **Planned** | • User authentication / SSO (OAuth/SAML) for public multi-tenant hosting<br>• Persistent external audit & query-history database<br>• Interactive result charting<br>• Automated CI/CD workflow |

---

## 2. ✨ Key Features

| Feature | Module(s) | What It Does |
|---|---|---|
| 🤖 **NL-to-SQL Generation** | `app/sql_generator.py` | • Uses official OpenAI SDK JSON mode with dynamic `OPENAI_API_KEY` resolution<br>• Grounded strictly in inspected schema & sanitizes reserved-keyword aliases (`or` → `ord_ref`)<br>• Returns SQL, explanation, tables/columns used, and assumptions |
| 🔌 **Dynamic DB Connection** | `app/connection_manager.py` | • Supports Local DBs and Remote PostgreSQL (`Host/IP`, `Port`, `SSL Mode`, `Timeout`)<br>• Auto-fills Neon host/username from Streamlit Secrets / `.env` and includes `Test Connection` |
| 🔍 **Schema Discovery** | `app/connection_manager.py` | • Extracts tables, columns, data types, PKs, FKs, and `CHECK` constraints<br>• Zero hardcoded schemas |
| 🧭 **Cross-DB Context Guard** | `app/schema_guard.py` | • Detects when a question belongs to another configured DB (e.g., asking about restaurants on `shopsphere_db`)<br>• Blocks wrong-DB SQL generation and triggers a `st.toast` switch-database alert |
| 🛡️ **SQL Safety & Execution** | `app/sql_validator.py`<br>`app/query_executor.py` | • SQLGlot AST allows only single-statement `SELECT` queries & strips ANSI error codes<br>• Blocks DDL/DML, writable CTEs, comments, and system catalogs<br>• Enforces `SET LOCAL TRANSACTION READ ONLY`, `10s` timeout, `1000`-row limit, and `NOSUPERUSER` role |
| ❓ **Ambiguity & Tick-Mark UI** | `app/ambiguity_detector.py`<br>`streamlit_app.py` | • Flags vague requests (*"best-selling products"*, *"top customers"*, *"monthly sales"*)<br>• Parses clarification options into interactive **tick-mark checkboxes** + custom input |
| 💬 **Follow-ups & Context** | `app/conversation_manager.py` | • Preserves intent across follow-ups (*"Only from Bengaluru"*) and corrections (*"Make it top 3"*)<br>• Isolates context per user session and database |
| ✅ **Verification & Self-Fix** | `app/answer_verifier.py` | • Checks JOINs, `WHERE` filters, aggregations/`GROUP BY`, `ORDER BY`/`LIMIT`, `NULL`s, duplicates, and empty sets<br>• Attempts up to **2** re-validated self-corrections on failures |
| 🔄 **Safe DB Switching** | `app/copilot_service.py` | • Disposes old engine and clears cached schema, conversation context, and query history on every switch |
| 📊 **Evaluation Suite** | `app/evaluator.py`<br>`scripts/run_benchmark.py` | • Benchmarks accuracy across Easy/Medium/Hard questions against independent ground-truth SQL<br>• Tracks latency, token usage, and estimated API cost; exports JSON & CSV |

---

## 📸 Application Walkthrough

### 1. Sign-In & Demo Credentials Gate
Clean SaaS authentication screen with auto-filled demo credentials (`demo` / `demo123`) and one-click demo sign-in.

![InsightDB Sign-In Screen](docs/screenshots/01_login.png)

### 2. Remote PostgreSQL / Neon Connection (Secrets Auto-Fill)
Sidebar connection manager supporting Local and Remote SSL PostgreSQL, auto-filling Host/IP and Username from Streamlit Secrets while keeping passwords server-side.

![Remote PostgreSQL Connection](docs/screenshots/02_remote_connection.jpg)

### 3. Ambiguity Detection & Tick-Mark Clarification UI
Before generating SQL, InsightDB detects underspecified business metrics and presents selectable tick-mark options plus custom clarification input.

![Ambiguity Detection and Tick-Mark Clarification](docs/screenshots/03_ambiguity_clarification.png)

### 4. Verified SQL Generation & Read-Only Query Results
Displays structured query metrics (`Rows Returned`, `Execution Time`, `Verification: checks_passed`), clean result tables, and formatted PostgreSQL SQL.

![Verified SQL and Query Results](docs/screenshots/04_verified_sql_results.png)

### 5. Automated Benchmark Evaluation Dashboard
Tracks measured `company_a_db` benchmark accuracy (`90.62%`, `29/32` passed), execution success (`92.86%`), average latency, estimated API cost, and per-case results.

![Benchmark Evaluation Dashboard](docs/screenshots/05_benchmark_evaluation.jpg)

---

## 💡 Try These Example Questions

Explore **InsightDB** using these sample business questions across three different databases:

### 1. ShopSphere – E-commerce (`shopsphere_db`)
- Which are the top 5 best-selling products based on total revenue generated?
- Show the monthly revenue trend for the last 6 months.
- Find the top 10 customers based on their total spending and number of orders.

### 2. Food Delivery (`food_delivery_db`)
- Which are the top 5 restaurants based on average customer ratings and total orders?
- Calculate the average delivery time for each city and identify the city with the fastest deliveries.
- Find the top 10 customers based on their total order value.

### 3. SaaS Business (`saas_business_db`)
- Calculate the Monthly Recurring Revenue (MRR) for each subscription plan.
- Identify customers whose subscriptions have expired or are about to expire.
- Find the monthly customer growth and churn trends.

> **Tip:** Select the corresponding database before asking a question. Results depend on the available database schema and records.

---

## 3. 🏗️ Interactive Architecture Diagram

> **Interactive Viewer:** Open [docs/architecture.html](docs/architecture.html) locally in any browser for **Zoom In/Out**, **Rotate Left/Right**, **Drag/Pan**, **Fit to Screen**, and **Reset View** controls. *(GitHub's native Mermaid renderer displays the diagram statically and does not support rotation controls.)*

```mermaid
flowchart TD
    U["User (Business Question / Follow-up)"] --> UI["InsightDB Streamlit UI (streamlit_app.py)"]
    UI --> CS["CopilotSessionService (app/copilot_service.py)"]
    CS --> CM["DynamicDatabaseManager (app/connection_manager.py)"]
    CM -->|"Local / Remote SSL + Read-Only Role"| PG[("PostgreSQL Databases: company_a_db, shopsphere_db, food_delivery_db, saas_business_db")]
    CM -->|"Tables, Columns, PKs, FKs, CHECK Constraints"| SD["Schema Discovery Snapshot"]
    SD --> SG_GUARD["SchemaGuard (app/schema_guard.py)"]
    SG_GUARD -->|"Wrong DB Mismatch"| TOAST["st.toast Switch-DB Alert"]
    SG_GUARD -->|"Schema Match"| AD["AmbiguityDetector & ConversationCopilot (app/ambiguity_detector.py, app/conversation_manager.py)"]
    AD -->|"Ambiguous"| CLAR["Clarification Questions (Tick-mark Checkboxes)"]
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

## 4. 🧩 Challenges Faced During Development

| Issues | Root Cause | Solution | Reason |
|---|---|---|---|
| **SQL reserved keywords used as table aliases** (e.g., `FROM order_revenue or`, crashing SQLGlot with ANSI-colored `ParseError`) | LLM abbreviated `order_revenue` to `or` (a reserved SQL keyword), and `sqlglot` emitted terminal ANSI escape codes into UI error strings | Forbade reserved-keyword aliases in `SQLGenerator` & `AnswerVerifier` prompts, added `_sanitize_reserved_aliases()` (`or` → `ord_ref`), and stripped ANSI codes in `SQLValidator` | Prevents syntax failures on valid CTE queries and keeps UI error messages clean |
| **Cross-database questions failing late or hitting wrong schema** (e.g., asking about restaurants while `shopsphere_db` was active) | Queries went straight to SQL generation without checking whether requested entities belonged to another configured database | Built `app/schema_guard.py` (`SchemaGuardResult`, concept-group & distinctive-table matching) and surfaced `toast_message` via `st.toast` | Stops wrong-database queries before LLM/DB calls and guides the user to switch databases |
| **Ambiguous business questions skipping clarification & generic tick options** | `AmbiguityDetector` sometimes guessed metrics for *"best-selling products"* / *"top customers"*, and UI tick-option parser missed colon/`Do you mean` lists | Tightened `AMBIGUITY_SYSTEM_PROMPT` for underspecified metrics and upgraded `_extract_tick_options()` in `streamlit_app.py` to parse colon lists, `Do you mean` lists, and metric cues | Triggers clear tick-mark clarifications only when metric ambiguity materially changes the SQL |
| **Streamlit Community Cloud `st.secrets` & cached `OPENAI_API_KEY` issues** | Services cached `os.getenv("OPENAI_API_KEY")` once in `__init__()`, empty container env vars blocked `st.secrets` mirroring, and `st.session_state` widget keys ignored default `value=` | Added dynamic `_resolve_api_key()` at call time, recursive `st.secrets.to_dict()` syncing (`if not os.environ.get(k)`), `psql '...'` URL cleanup, and session-state-safe prefill | Ensures Secrets and API keys resolve reliably on Streamlit Cloud without exposing credentials |
| **LLM over-refused derived metrics** (e.g., rejecting *"top 5 customers by revenue"* as missing a `revenue` column) | Strict anti-hallucination prompt treated derived business terms like `revenue` as missing columns instead of `quantity * unit_price` | Updated `SYSTEM_PROMPT` in `app/sql_generator.py` to explicitly permit standard derived expressions using existing schema columns | Eliminates false `schema_mismatch` errors while still blocking invented tables/columns |
| **Silent 0-row results from wrong status casing/enums** (e.g., `WHERE payment_status = 'Paid'` instead of `'paid'` or `'succeeded'`) | Schema context only exposed column names and types, not allowed categorical values | Extended `inspect_schema()` to read PostgreSQL `CHECK` constraints and surface them in `format_schema_context()` | Gives the LLM exact allowed status strings (`'paid'`, `'succeeded'`, `'delivered'`) without querying any table data |
| **Writable CTE & SQL injection bypass risks** (`WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d;`) | Checking only the root statement type (`SELECT`) misses nested DML inside PostgreSQL CTEs or comments | Walked the full SQLGlot AST in `SQLValidator`, blocked comments/multi-statements/system catalogs, and enforced `SET LOCAL TRANSACTION READ ONLY` + `NOSUPERUSER` | Provides defense-in-depth so neither prompt injection nor LLM mistakes can mutate data |
| **False column-validation errors on aliased CTEs** (`WITH big_orders AS (...) SELECT b.amount FROM big_orders b`) | `SQLValidator` skipped CTE table names without registering their local aliases (`b`) for column checks | Added `derived_aliases` tracking in `app/sql_validator.py` for CTE and subquery aliases | Supports complex analytical CTEs without weakening real-table column validation |
| **Cross-database schema & conversation leakage risk** | Switching databases while keeping an active engine, cached schema, or conversation history could apply old context to a new DB | Enforced `disconnect()` + `reset_conversation()` + history wipe inside `DynamicDatabaseManager.connect()` and `CopilotSessionService.connect_database()` | Guarantees zero stale schema or prompt-context carryover across database switches |
| **UI text contrast, XSS risk, and oversized banners in Streamlit** *(UI/integration challenge)* | Default Streamlit theme caused low-contrast labels, unescaped user text in HTML blocks, and permanent connection banners | Added `.streamlit/config.toml` light theme, `#0F172A` typography, `html.escape()` on chat messages, `st.toast` notifications, and auto-collapsing connection expander | Delivers a clean, readable SaaS interface without exposing passwords or cluttering the workspace |

---

## 5. 📈 Project Evaluation

### Methodology
- **Controlled Database:** `company_a_db` (6 tables, 42 seeded rows), queried as non-superuser `copilot_readonly`.
- **Independent Ground Truth:** [benchmarks/company_a_benchmark.json](benchmarks/company_a_benchmark.json) (**32** cases: 10 Easy, 12 Medium, 10 Hard) with hand-written `expected_sql` / `expected_behavior`.
- **Comparison Logic:** `compare_results()` executes `expected_sql` independently and compares row sets with `order_sensitive` checking, `NULL` matching, duplicate multiset preservation, and `Decimal`/float tolerance (`1e-4`).

### Measured Results (`company_a_db`, `gpt-4o-mini`, `scripts/run_benchmark.py`)

| Evaluation Metric | What It Measures | Testing Method | Actual Result |
|---|---|---|---|
| **Overall Accuracy** | Pass rate across all 32 cases (SQL + ambiguity + missing schema) | `scripts/run_benchmark.py` (`reports/company_a_benchmark_report.json`) | **90.62%** (`29 / 32` passed, `3` failed) |
| **Difficulty Breakdown** | Accuracy across Easy / Medium / Hard questions | `scripts/run_benchmark.py` | • **Easy:** `100.0%` (`10/10`)<br>• **Medium:** `91.67%` (`11/12`)<br>• **Hard:** `80.0%` (`8/10`) |
| **SQL Generation Rate** | % of answerable cases producing valid SQL | `scripts/run_benchmark.py` (28 answer cases) | **92.86%** (`26 / 28`; 2 over-clarified) |
| **Schema Correctness** | % of generated SQL passing schema validation | `SQLValidator.validate()` | **92.86%** (`26 / 28`) |
| **SQL Execution Success** | % of answerable cases executing without DB errors | `QueryExecutor.execute()` | **92.86%** (`26 / 28`) |
| **Result Accuracy** | % of answerable cases matching ground-truth rows | `compare_results()` | **89.29%** (`25 / 28`; `H04` returned 0 vs 4 rows) |
| **Ambiguity Handling** | % of ambiguous/missing-schema cases handled safely | `scripts/run_benchmark.py` (`E10`, `M11`, `M12`, `H10`) | **100.0%** (`4 / 4`) |
| **Average Query Latency** | Mean end-to-end time per case | `time.perf_counter()` | **3,490.62 ms** / case |
| **API Token Usage & Cost** | Total tokens & estimated USD cost (`gpt-4o-mini`) | `UsageTrackingOpenAIClient` | **67,081** in / **5,865** out (**$0.013579**) |
| **Automated Test Suite** | Phases 1–9, security, multi-DB, remote SSL, cross-DB guard, & `AppTest` | `python -m unittest discover -s tests -v` | **73 / 73 passed** (verified after core/V2 UI fixes; **6 / 6** UI & external-connection tests re-verified after final cloud/tick-mark updates) |
| **45-Case Multi-DB Batch** | Full batch across `shopsphere_db`, `food_delivery_db`, `saas_business_db` | `benchmarks/multi_db_advanced_questions.json` | **Not yet measured** as a full batch *(21-case live diagnostic: `13/21` `checks_passed`, `0` SQL errors)* |

---

## 6. 🛠️ Technology Stack and Reasons

| Technology | Purpose | Why This Technology |
|---|---|---|
| 🐍 **Python 3.14 (3.11+)** | Core backend runtime | • Rich ecosystem for SQLAlchemy, OpenAI SDK, AST parsing, and Streamlit |
| 🐘 **PostgreSQL 18** | Relational database engine | • Supports CTEs, window functions, `CHECK` constraints, `READ ONLY` transactions, and least-privilege roles |
| 🧪 **SQLAlchemy 2.x** | Connection & schema inspection | • Clean `inspect()` API for tables, columns, PKs, FKs, and `CHECK` constraints across databases |
| ⚡ **psycopg 3 (`psycopg[binary]`)** | PostgreSQL driver | • Modern native driver (`postgresql+psycopg://`) with clean SQLAlchemy 2.x and transaction support |
| 🤖 **OpenAI Python SDK (`openai`)** | NL-to-SQL & ambiguity analysis | • Official SDK with JSON mode and token usage tracking—avoids heavy frameworks like LangChain |
| 🛡️ **SQLGlot (`sqlglot`)** | SQL AST parser & validator | • Inspects PostgreSQL AST to block DDL/DML, writable CTEs, comments, and missing schema references before execution |
| 🎈 **Streamlit (`streamlit`)** | Web frontend & `AppTest` | • Rapid pure-Python UI for chat, tick-mark clarifications, schema explorer, history, and evaluation |
| ⚙️ **python-dotenv & Pydantic** | Configuration & validation | • Keeps secrets out of code via `.env` and enforces typed config validation |
| ✅ **unittest & unittest.mock** | Automated test suite | • Zero-dependency runner for unit tests, mocked LLM tests, live PostgreSQL tests, and `AppTest` |

---

## 7. 📁 Project Structure

| Path | Role |
|---|---|
| `app/config.py`, `app/db.py` | Environment-based DB config & Phase 1 SQLAlchemy engine helper |
| `app/connection_manager.py` | Dynamic Local/Remote PostgreSQL connection (`sslmode`, `from_url`), error classification, & schema/`CHECK` inspector |
| `app/schema_guard.py` | Cross-database entity/concept mismatch detector with switch-DB toast prompts |
| `app/sql_generator.py` | OpenAI NL-to-SQL service with schema context formatting, reserved-alias sanitization, & reference validation |
| `app/ambiguity_detector.py` | Ambiguity detector & conversational follow-up/correction resolver |
| `app/conversation_manager.py` | Per-session, per-database conversation state manager |
| `app/sql_validator.py` | SQLGlot PostgreSQL AST safety validator, ANSI error scrubbing, & `LIMIT` enforcer |
| `app/query_executor.py` | Read-only transaction executor (`statement_timeout`, `max_rows`, non-superuser guard) |
| `app/answer_verifier.py` | Deterministic structural/result verifier & bounded self-correction (max 2 retries) |
| `app/evaluator.py` | Benchmark runner, result comparator, token/cost tracker, & JSON/CSV exporter |
| `app/copilot_service.py` | Session-isolated orchestrator integrating Phases 2–6 + cross-DB guard for Streamlit |
| `.streamlit/config.toml` | InsightDB V2 light SaaS theme configuration (`#F8FAFC` / `#FFFFFF` / `#2563EB`) |
| `streamlit_app.py` | InsightDB V2 SaaS UI (`Copilot`, `Chat History`, `Evaluation`, tick-mark clarifications, toast notifications, Local/Remote DB sidebar) |
| `benchmarks/` | `company_a_benchmark.json` (32 cases) & `multi_db_advanced_questions.json` (45 cases) |
| `reports/` | Measured `company_a_benchmark_report.json` & `company_a_benchmark_report.csv` |
| `scripts/` | `verify_db.py`, `run_benchmark.py`, `seed_shopsphere.py`, `seed_food_delivery.py`, `seed_saas_business.py` |
| `sql/` | Schemas & read-only role scripts for `company_a`, `shopsphere`, `food_delivery`, and `saas_business` |
| `tests/` | 64 automated unit, security, live PostgreSQL, multi-DB, external connection, & UI tests |
| `docs/architecture.html` | Standalone interactive Mermaid architecture viewer (Zoom, Rotate, Pan, Fit, Reset) |
| `docs/screenshots/` | Ordered application walkthrough screenshots (`01_login.png` – `05_benchmark_evaluation.jpg`) |

---

## 8. 🚀 Setup and Usage (Windows)

### Prerequisites & Environment Variables

| Item | Requirement |
|---|---|
| **Runtime** | Python 3.11+ (verified 3.14.5), PostgreSQL 14+ (verified 18.3) with `psql` on `PATH` |
| **API Key** | `OPENAI_API_KEY` in `.env` *(optional `OPENAI_MODEL`, defaults to `gpt-4o-mini`)* |
| **DB Credentials** | `COMPANY_A_DB_*` (admin setup) & `COMPANY_A_RO_DB_*` (non-superuser `copilot_readonly` for execution) |

### Setup & Run Commands
```powershell
# 1. Create virtual environment & install dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure .env (never committed to Git)
Copy-Item .env.example .env

# 3. Initialize databases & read-only role (replace placeholder password in 03_readonly_role.sql first)
psql -U postgres -c "CREATE DATABASE company_a_db;"
psql -U postgres -d company_a_db -f sql/company_a/01_schema.sql
psql -U postgres -d company_a_db -f sql/company_a/02_seed.sql
psql -U postgres -d company_a_db -f sql/company_a/03_readonly_role.sql

# Optional: create & seed the 3 additional test databases
psql -U postgres -c "CREATE DATABASE shopsphere_db;"
psql -U postgres -d shopsphere_db -f sql/shopsphere/01_schema.sql
psql -U postgres -d shopsphere_db -f sql/shopsphere/02_readonly_role.sql
.\.venv\Scripts\python.exe scripts/seed_shopsphere.py

psql -U postgres -c "CREATE DATABASE food_delivery_db;"
psql -U postgres -d food_delivery_db -f sql/food_delivery/01_schema.sql
psql -U postgres -d food_delivery_db -f sql/food_delivery/02_readonly_role.sql
.\.venv\Scripts\python.exe scripts/seed_food_delivery.py

psql -U postgres -c "CREATE DATABASE saas_business_db;"
psql -U postgres -d saas_business_db -f sql/saas_business/01_schema.sql
psql -U postgres -d saas_business_db -f sql/saas_business/02_readonly_role.sql
.\.venv\Scripts\python.exe scripts/seed_saas_business.py
```

```powershell
# Launch Streamlit Copilot UI
.\.venv\Scripts\streamlit.exe run streamlit_app.py --server.address 127.0.0.1 --server.port 8502

# Run all 64 automated tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Run the 32-case benchmark suite
.\.venv\Scripts\python.exe scripts/run_benchmark.py
```

### Streamlit Community Cloud deployment

The deployed app has no local PostgreSQL and no `.env` file, so it must be
pointed at a **remote** PostgreSQL server (e.g. Neon) through Streamlit
secrets, and each remote database must be created **and seeded on that
server** — creating the database alone is not enough.

1. **Prepare the remote databases** (once, per database) on your Neon project:
   create `company_a_db`, `food_delivery_db`, `shopsphere_db` and
   `saas_business_db`, then run that database's `01_schema.sql`, seed script
   and `02/03_readonly_role.sql` against the remote host with `psql`
   (e.g. `psql "postgresql://USER:PASSWORD@HOST/food_delivery_db?sslmode=require" -f sql/food_delivery/01_schema.sql`).
   Do **not** use Neon's default `neondb` database — it is empty.
2. **Set app secrets** (Streamlit Cloud → app → Settings → Secrets), as
   top-level keys:
   ```toml
   OPENAI_API_KEY = "sk-..."
   COMPANY_A_RO_DB_USER = "copilot_readonly"
   COMPANY_A_RO_DB_PASSWORD = "<readonly-password>"
   NEON_DATABASE_URL = "postgresql://USER:PASSWORD@ep-xxx.aws.neon.tech:5432/food_delivery_db?sslmode=require"
   ```
   `NEON_DATABASE_URL` (or `DATABASE_URL`) auto-fills the Remote-mode
   Host/IP and Username in the sidebar; the password is read server-side.
3. **Reboot the app** after changing secrets (⋮ menu → Reboot app).
4. **In the sidebar, choose Remote Database and select the database that
   matches your question** (food-delivery questions → `food_delivery_db`,
   subscription questions → `saas_business_db`, etc.), tick
   *"Use password from DATABASE_URL (secrets)"*, then Connect. Verify the
   **Schema** table list in the sidebar before asking.

> **"Missing tables or columns related to delivery partners..." on cloud but
> working locally** almost always means the deployed app is connected to a
> different (non-food-delivery) database than locally. Locally the four
> databases exist side by side; on the remote server only the database you
> actually select is queried. The error message lists the tables available
> in the selected database — if `delivery_partners` is not among them,
> switch the Database Name to `food_delivery_db` and reconnect.

---

## 9. 🔒 Security and Limitations

| Category | Current State |
|---|---|
| **Credential Protection** | • `.env` and `.venv/` excluded via `.gitignore`<br>• Passwords use `field(repr=False)` and `type="password"`<br>• Error handlers scrub passwords and API keys |
| **Least-Privilege Execution** | • `QueryExecutor` blocks superuser connections (`require_non_superuser=True`)<br>• Uses `copilot_readonly` (`NOSUPERUSER`, `SELECT`-only) |
| **SQL Safety** | • SQLGlot AST blocks DDL/DML, writable CTEs, comments, multi-statements, and system catalogs<br>• Executes inside `SET LOCAL TRANSACTION READ ONLY` with `10s` timeout & `1000`-row cap |
| **Known Limitations** | • No built-in user login/SSO or rate limiting for public multi-tenant hosting<br>• `gpt-4o-mini` scored `90.62%` on `company_a_db` (negation/anti-join `H04` and occasional over-clarifications remain)<br>• Remote DB testing used unreachable-port & isolated-engine checks (no live cloud PostgreSQL instance tested)<br>• Streamlit `1.68.0` logs a non-fatal `use_container_width` deprecation notice |
