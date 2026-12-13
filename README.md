# AI Text-to-SQL Copilot

A modular, security-first Python & Streamlit Text-to-SQL Copilot for PostgreSQL databases.

## Features Implemented (Phases 1–8)
- **Phase 1–2 (`app/config.py`, `app/db.py`, `app/connection_manager.py`)**: Dynamic PostgreSQL connection manager using SQLAlchemy 2.x + `psycopg` (v3) with automatic schema inspection (tables, columns, types, PKs, FKs) and safe database switching.
- **Phase 3 (`app/sql_generator.py`)**: Official OpenAI SDK NL-to-SQL generation strictly grounded in the inspected database schema.
- **Phase 4 (`app/ambiguity_detector.py`, `app/conversation_manager.py`)**: Ambiguity detection, targeted clarification questions, conversational follow-ups/corrections, and per-database context isolation.
- **Phase 5 (`app/sql_validator.py`, `app/query_executor.py`)**: Defense-in-depth SQLGlot AST validation (read-only `SELECT` only, no comments, no multi-statement, schema-checked), `SET LOCAL TRANSACTION READ ONLY`, configurable timeout (10s) and row limit (1000), and non-superuser enforcement.
- **Phase 6 (`app/answer_verifier.py`)**: Structural SQL verification, execution result sanity checks (empty sets, NULLs, duplicates), and bounded self-correction (max 2 attempts).
- **Phase 7 (`app/evaluator.py`, `benchmarks/`, `scripts/run_benchmark.py`)**: 32-case curated benchmark across Easy/Medium/Hard difficulties with JSON & CSV evaluation reports.
- **Phase 8 (`app/copilot_service.py`, `streamlit_app.py`)**: Clean Streamlit UI integrating connection management, schema explorer, conversational Copilot, query history, and Evaluation metrics.

## Environment Variables (`.env`)
Copy `.env.example` to `.env` and configure:
- `OPENAI_API_KEY` *(required for NL-to-SQL, ambiguity detection, and self-correction)*
- `OPENAI_MODEL` *(optional, defaults to `gpt-4o-mini`)*
- `DEFAULT_COMPANY_ID` *(defaults to `company_a`)*
- `COMPANY_A_DB_HOST`, `COMPANY_A_DB_PORT`, `COMPANY_A_DB_NAME`, `COMPANY_A_DB_USER`, `COMPANY_A_DB_PASSWORD`
- `COMPANY_A_RO_DB_USER`, `COMPANY_A_RO_DB_PASSWORD` *(dedicated non-superuser read-only PostgreSQL role for query execution)*

## Startup Instructions
1. Activate the virtual environment and install dependencies:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Launch the Streamlit application:
   ```powershell
   .\.venv\Scripts\streamlit.exe run streamlit_app.py
   ```
3. Run the automated test suite:
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```
4. Run the 32-case Phase 7 benchmark suite:
   ```powershell
   .\.venv\Scripts\python.exe scripts/run_benchmark.py
   ```

## Deployment Checklist
- Provision a dedicated `NOSUPERUSER` read-only PostgreSQL role (see [03_readonly_role.sql](file:///c:/Users/DELL/Desktop/text-sql_query/sql/company_a/03_readonly_role.sql)).
- Store `OPENAI_API_KEY` and database credentials in `.env` or your host's secret manager (never commit `.env`).
- Run behind HTTPS and an authentication/reverse-proxy layer if exposing Streamlit beyond `localhost`.
