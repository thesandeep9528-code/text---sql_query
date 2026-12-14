"""Dynamic PostgreSQL connection manager and schema inspector (Phase 2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.config import DatabaseConfig


VALID_SSL_MODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})


@dataclass(frozen=True)
class ConnectionParams:
    """User-supplied PostgreSQL connection parameters."""

    host: str
    port: int
    database: str
    username: str
    password: str = field(repr=False)
    connect_timeout: int = 5
    sslmode: str | None = None

    def __post_init__(self) -> None:
        if not self.host or not self.host.strip():
            raise ValueError("Host is required.")
        if not (1 <= int(self.port) <= 65535):
            raise ValueError("Port must be between 1 and 65535.")
        if not self.database or not self.database.strip():
            raise ValueError("Database name is required.")
        if not self.username or not self.username.strip():
            raise ValueError("Username is required.")
        if int(self.connect_timeout) <= 0:
            raise ValueError("Connection timeout must be positive.")
        if self.sslmode is not None and self.sslmode.strip():
            mode = self.sslmode.strip().lower()
            if mode not in VALID_SSL_MODES:
                raise ValueError(f"Unsupported sslmode '{self.sslmode}'.")

    @classmethod
    def from_database_config(
        cls, config: DatabaseConfig, connect_timeout: int = 5
    ) -> "ConnectionParams":
        """Create ConnectionParams from a Phase 1 DatabaseConfig."""
        return cls(
            host=config.host,
            port=config.port,
            database=config.database,
            username=config.username,
            password=config.password,
            connect_timeout=connect_timeout,
        )

    def build_url(self) -> URL:
        """Build a SQLAlchemy URL using the psycopg v3 driver."""
        query = {}
        if self.sslmode and self.sslmode.strip():
            query["sslmode"] = self.sslmode.strip().lower()
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.username.strip(),
            password=self.password,
            host=self.host.strip(),
            port=int(self.port),
            database=self.database.strip(),
            query=query,
        )

    @classmethod
    def from_url(
        cls, url: str, *, connect_timeout: int = 10, sslmode: str | None = None
    ) -> "ConnectionParams":
        """Build connection params from a ``postgresql://`` URL (e.g. Neon DATABASE_URL)."""
        from urllib.parse import parse_qs, unquote, urlparse

        parsed = urlparse((url or "").strip())
        if parsed.scheme not in ("postgresql", "postgres", "postgresql+psycopg"):
            raise ValueError("Database URL must start with postgresql:// (e.g. Neon DATABASE_URL).")
        query_sslmode = parse_qs(parsed.query).get("sslmode", [None])[0]
        resolved_sslmode = (sslmode or query_sslmode or "require").strip().lower()
        if resolved_sslmode not in VALID_SSL_MODES:
            resolved_sslmode = "require"
        return cls(
            host=parsed.hostname or "",
            port=int(parsed.port or 5432),
            database=(parsed.path or "").lstrip("/"),
            username=unquote(parsed.username or ""),
            password=unquote(parsed.password or ""),
            connect_timeout=int(connect_timeout),
            sslmode=resolved_sslmode,
        )

    def safe_summary(self) -> str:
        """Return a non-sensitive summary suitable for logs and UI."""
        ssl_part = f" sslmode={self.sslmode.strip().lower()}" if self.sslmode and self.sslmode.strip() else ""
        return (
            f"host={self.host.strip()} port={int(self.port)} "
            f"database={self.database.strip()} user={self.username.strip()}{ssl_part}"
        )


@dataclass(frozen=True)
class ConnectionTestResult:
    """Result of testing or establishing a PostgreSQL connection."""

    success: bool
    message: str
    error_category: str | None = None


@dataclass(frozen=True)
class ColumnInfo:
    """Metadata for a single database column."""

    name: str
    data_type: str
    nullable: bool
    default: str | None = None


@dataclass(frozen=True)
class ForeignKeyInfo:
    """Metadata for a single foreign key constraint."""

    constrained_columns: tuple[str, ...]
    referred_table: str
    referred_columns: tuple[str, ...]
    referred_schema: str | None = None


@dataclass(frozen=True)
class TableSchema:
    """Inspected schema details for a single table."""

    name: str
    columns: list[ColumnInfo]
    primary_keys: list[str]
    foreign_keys: list[ForeignKeyInfo]
    check_constraints: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DatabaseSchema:
    """Inspected schema snapshot for the currently connected database."""

    database: str
    schema_name: str | None
    tables: dict[str, TableSchema]
    relationships: list[dict[str, Any]]


def _scrub_secret(text_value: str, secret: str) -> str:
    """Remove any accidental occurrence of the password from error text."""
    if secret:
        return text_value.replace(secret, "***")
    return text_value


def classify_connection_error(
    exc: Exception, params: ConnectionParams
) -> ConnectionTestResult:
    """Map database connection exceptions to safe, actionable messages."""
    raw = str(exc).lower()
    target = f"{params.host.strip()}:{int(params.port)}/{params.database.strip()}"

    if any(
        token in raw
        for token in (
            "no pg_hba.conf entry",
            "permission denied",
            "insufficient privilege",
        )
    ):
        return ConnectionTestResult(
            success=False,
            message=f"Access denied by PostgreSQL host rules or permissions on {target}. Verify pg_hba.conf allowlist and user privileges.",
            error_category="permission_error",
        )

    if any(
        token in raw
        for token in (
            "password authentication failed",
            "authentication failed",
            "no password supplied",
            "fe_sendauth",
        )
    ):
        return ConnectionTestResult(
            success=False,
            message=f"Authentication failed for user '{params.username.strip()}' on {target}. Please verify your username and password.",
            error_category="invalid_credentials",
        )

    if "does not exist" in raw and "database" in raw:
        return ConnectionTestResult(
            success=False,
            message=f"Database '{params.database.strip()}' does not exist on {params.host.strip()}:{int(params.port)}.",
            error_category="missing_database",
        )

    if isinstance(exc, TimeoutError) or any(
        token in raw for token in ("timeout", "timed out", "timeout expired")
    ):
        return ConnectionTestResult(
            success=False,
            message=f"Connection timed out while reaching {target} (timeout={params.connect_timeout}s).",
            error_category="timeout",
        )

    if any(
        token in raw
        for token in (
            "connection refused",
            "could not connect to server",
            "could not translate host name",
            "name or service not known",
            "network is unreachable",
            "server closed the connection",
            "failed to resolve",
        )
    ):
        return ConnectionTestResult(
            success=False,
            message=f"PostgreSQL server is unavailable at {params.host.strip()}:{int(params.port)}. Check that the server is running and the host/port are correct.",
            error_category="server_unavailable",
        )

    safe_detail = _scrub_secret(str(exc).splitlines()[0] if str(exc) else type(exc).__name__, params.password)
    return ConnectionTestResult(
        success=False,
        message=f"Could not connect to {target}: {safe_detail}",
        error_category="connection_error",
    )


def _create_pg_engine(params: ConnectionParams) -> Engine:
    """Create a SQLAlchemy Engine for PostgreSQL using psycopg v3."""
    return create_engine(
        params.build_url(),
        pool_pre_ping=True,
        future=True,
        connect_args={"connect_timeout": int(params.connect_timeout)},
    )


class DynamicDatabaseManager:
    """Manages a single active PostgreSQL connection and its inspected schema.

    Switching databases via ``connect()`` always disposes and clears the
    previous database's engine, parameters, and cached schema context.
    """

    def __init__(self, engine_factory=_create_pg_engine) -> None:
        self._engine_factory = engine_factory
        self._engine: Engine | None = None
        self._params: ConnectionParams | None = None
        self._schema: DatabaseSchema | None = None

    @property
    def is_connected(self) -> bool:
        return self._engine is not None

    @property
    def current_database(self) -> str | None:
        return self._params.database if self._params else None

    @property
    def current_connection_summary(self) -> str | None:
        return self._params.safe_summary() if self._params else None

    @property
    def current_schema(self) -> DatabaseSchema | None:
        return self._schema

    @property
    def engine(self) -> Engine | None:
        return self._engine

    def test_connection(self, params: ConnectionParams) -> ConnectionTestResult:
        """Test connectivity using a temporary engine without altering active state."""
        temp_engine: Engine | None = None
        try:
            temp_engine = self._engine_factory(params)
            with temp_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return ConnectionTestResult(
                success=True,
                message=f"Connected successfully ({params.safe_summary()}).",
            )
        except (OperationalError, SQLAlchemyError, TimeoutError, OSError) as exc:
            return classify_connection_error(exc, params)
        except Exception as exc:
            return classify_connection_error(exc, params)
        finally:
            if temp_engine is not None:
                temp_engine.dispose()

    def disconnect(self) -> None:
        """Dispose the active engine and clear all cached connection/schema context."""
        if self._engine is not None:
            self._engine.dispose()
        self._engine = None
        self._params = None
        self._schema = None

    def connect(
        self,
        params: ConnectionParams,
        *,
        inspect_on_connect: bool = True,
        schema_name: str | None = "public",
    ) -> ConnectionTestResult:
        """Switch to a PostgreSQL database, clearing any previous context first."""
        # Always clear the previous database's engine and schema context first.
        self.disconnect()

        new_engine: Engine | None = None
        try:
            new_engine = self._engine_factory(params)
            with new_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except (OperationalError, SQLAlchemyError, TimeoutError, OSError) as exc:
            if new_engine is not None:
                new_engine.dispose()
            return classify_connection_error(exc, params)
        except Exception as exc:
            if new_engine is not None:
                new_engine.dispose()
            return classify_connection_error(exc, params)

        self._engine = new_engine
        self._params = params
        self._schema = None

        if inspect_on_connect:
            self.inspect_schema(schema_name=schema_name)

        return ConnectionTestResult(
            success=True,
            message=f"Connected to database '{params.database}' ({params.safe_summary()}).",
        )

    def inspect_schema(self, schema_name: str | None = "public") -> DatabaseSchema:
        """Inspect tables, columns, data types, primary keys, and foreign keys."""
        if self._engine is None or self._params is None:
            raise RuntimeError("Not connected to any database.")

        db_inspector = inspect(self._engine)
        table_names = sorted(db_inspector.get_table_names(schema=schema_name))

        tables: dict[str, TableSchema] = {}
        relationships: list[dict[str, Any]] = []

        for table_name in table_names:
            raw_columns = db_inspector.get_columns(table_name, schema=schema_name)
            columns = [
                ColumnInfo(
                    name=col["name"],
                    data_type=str(col["type"]),
                    nullable=bool(col.get("nullable", True)),
                    default=str(col["default"]) if col.get("default") is not None else None,
                )
                for col in raw_columns
            ]

            pk_info = db_inspector.get_pk_constraint(table_name, schema=schema_name) or {}
            primary_keys = list(pk_info.get("constrained_columns") or [])

            raw_fks = db_inspector.get_foreign_keys(table_name, schema=schema_name) or []
            foreign_keys: list[ForeignKeyInfo] = []
            for fk in raw_fks:
                constrained = tuple(fk.get("constrained_columns") or ())
                referred_table = fk.get("referred_table") or ""
                referred_columns = tuple(fk.get("referred_columns") or ())
                referred_schema = fk.get("referred_schema")
                foreign_keys.append(
                    ForeignKeyInfo(
                        constrained_columns=constrained,
                        referred_table=referred_table,
                        referred_columns=referred_columns,
                        referred_schema=referred_schema,
                    )
                )
                relationships.append(
                    {
                        "from_table": table_name,
                        "from_columns": list(constrained),
                        "to_table": referred_table,
                        "to_columns": list(referred_columns),
                    }
                )

            check_constraints: list[str] = []
            try:
                raw_checks = db_inspector.get_check_constraints(table_name, schema=schema_name) or []
                for chk in raw_checks:
                    sqltext = str(chk.get("sqltext") or "").strip()
                    if sqltext:
                        cleaned_chk = (
                            sqltext.replace("::character varying", "")
                            .replace("::text[]", "")
                            .replace("::text", "")
                        )
                        check_constraints.append(cleaned_chk)
            except (NotImplementedError, Exception):
                pass

            tables[table_name] = TableSchema(
                name=table_name,
                columns=columns,
                primary_keys=primary_keys,
                foreign_keys=foreign_keys,
                check_constraints=check_constraints,
            )

        schema_snapshot = DatabaseSchema(
            database=self._params.database,
            schema_name=schema_name,
            tables=tables,
            relationships=relationships,
        )
        self._schema = schema_snapshot
        return schema_snapshot
