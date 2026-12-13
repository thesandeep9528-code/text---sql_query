"""SQLAlchemy engine registry supporting multiple independent company databases."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, text

from app.config import DatabaseConfig, get_default_company_id, load_database_config

_ENGINE_CACHE: dict[str, Engine] = {}


def get_engine(company_id: str | None = None) -> Engine:
    """Return a cached SQLAlchemy Engine for the given company ID."""
    resolved_id = (company_id or get_default_company_id()).strip().lower()
    if resolved_id not in _ENGINE_CACHE:
        cfg: DatabaseConfig = load_database_config(resolved_id)
        _ENGINE_CACHE[resolved_id] = create_engine(
            cfg.build_url(),
            pool_pre_ping=True,
            future=True,
        )
    return _ENGINE_CACHE[resolved_id]


def check_connection(company_id: str | None = None) -> bool:
    """Run a minimal SELECT 1 health check against the target database."""
    engine = get_engine(company_id)
    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        return result.scalar_one() == 1


def dispose_all_engines() -> None:
    """Dispose all cached SQLAlchemy engines and clear the registry."""
    for engine in _ENGINE_CACHE.values():
        engine.dispose()
    _ENGINE_CACHE.clear()
