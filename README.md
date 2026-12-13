# AI Text-to-SQL Copilot

A Python-based Text-to-SQL copilot designed to connect securely to one or more independent PostgreSQL company databases.

## Current Status: Phase 1 — Environment Verification & Database Foundation

This phase establishes only the project structure, configuration management, and multi-database SQLAlchemy connectivity layer. AI integration, SQL generation, and the Streamlit frontend are intentionally deferred to later phases.

### Planned Stack
- **Backend**: Python
- **Database**: PostgreSQL (initial database)
- **ORM / Connectivity**: SQLAlchemy 2.x + `psycopg` (v3)
- **Frontend (later phase)**: Streamlit
- **LLM (later phase)**: OpenAI API

### Project Structure
```text
text-sql_query/
├── app/
│   ├── __init__.py
│   ├── config.py        # Multi-company database config loader (env-based)
│   └── db.py            # SQLAlchemy engine registry & health check
├── scripts/
│   └── verify_db.py     # CLI connectivity check (SELECT 1)
├── .env.example         # Placeholder environment variables
├── .gitignore
├── requirements.txt
└── README.md
```

### Local Setup (Phase 1)
1. Ensure PostgreSQL `bin` is on your `PATH` (for example on Windows: `C:\Program Files\PostgreSQL\18\bin`).
2. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install Phase 1 dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env` and fill in your local database credentials.
5. Verify database connectivity:
   ```powershell
   python scripts/verify_db.py
   ```
