"""Environment-based configuration for multiple independent company databases."""

from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv
from sqlalchemy.engine import URL

load_dotenv()


@dataclass(frozen=True)
class DatabaseConfig:
    """Connection parameters for a single PostgreSQL company database."""

    company_id: str
    host: str
    port: int
    database: str
    username: str
    password: str

    def build_url(self) -> URL:
        """Build a SQLAlchemy PostgreSQL URL using the psycopg v3 driver."""
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.username,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.database,
        )

    def safe_summary(self) -> str:
        """Return a non-sensitive description suitable for logs."""
        return (
            f"company_id={self.company_id} "
            f"host={self.host} port={self.port} database={self.database}"
        )


def get_default_company_id() -> str:
    """Return the configured default company identifier."""
    return os.getenv("DEFAULT_COMPANY_ID", "company_a").strip().lower()


def load_database_config(company_id: str | None = None) -> DatabaseConfig:
    """Load PostgreSQL connection settings for the given company ID.

    Environment variables follow the pattern:
        <COMPANY_ID>_DB_HOST
        <COMPANY_ID>_DB_PORT
        <COMPANY_ID>_DB_NAME
        <COMPANY_ID>_DB_USER
        <COMPANY_ID>_DB_PASSWORD
    """
    resolved_id = (company_id or get_default_company_id()).strip().lower()
    prefix = resolved_id.upper()

    required_keys = {
        "host": f"{prefix}_DB_HOST",
        "port": f"{prefix}_DB_PORT",
        "database": f"{prefix}_DB_NAME",
        "username": f"{prefix}_DB_USER",
        "password": f"{prefix}_DB_PASSWORD",
    }

    missing = [env_key for env_key in required_keys.values() if not os.getenv(env_key)]
    if missing:
        raise ValueError(
            f"Missing environment variables for '{resolved_id}': {', '.join(missing)}"
        )

    return DatabaseConfig(
        company_id=resolved_id,
        host=os.environ[required_keys["host"]],
        port=int(os.environ[required_keys["port"]]),
        database=os.environ[required_keys["database"]],
        username=os.environ[required_keys["username"]],
        password=os.environ[required_keys["password"]],
    )
