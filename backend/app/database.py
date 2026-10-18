from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from .config import DATA_DIR, MODEL_DIR, RUNTIME_SUPPLEMENTAL_DIR, config


DATA_DIR.mkdir(parents=True, exist_ok=True)
MODEL_DIR.mkdir(parents=True, exist_ok=True)
RUNTIME_SUPPLEMENTAL_DIR.mkdir(parents=True, exist_ok=True)


class Base(DeclarativeBase):
    pass


def build_engine(database_url: str, *, for_schema: bool = False) -> Engine:
    options: dict = {"pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    elif database_url.startswith("postgresql+"):
        connect_args: dict = {
            "connect_timeout": config.database_connect_timeout_seconds,
        }
        if for_schema:
            # Migration/schema operations should use Neon's direct endpoint
            # and must not retain a second application connection pool.
            options["poolclass"] = NullPool
        else:
            options.update(
                pool_size=config.database_pool_size,
                max_overflow=config.database_max_overflow,
                pool_recycle=config.database_pool_recycle_seconds,
                pool_timeout=30,
            )
        if "-pooler." in database_url and database_url.startswith(
            "postgresql+psycopg://"
        ):
            # Neon uses PgBouncer transaction pooling. Disable psycopg's
            # automatic named prepared statements for pooler compatibility.
            connect_args["prepare_threshold"] = None
        options["connect_args"] = connect_args

    created_engine = create_engine(database_url, **options)
    if database_url.startswith("sqlite"):
        @event.listens_for(created_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()
    return created_engine


engine = build_engine(config.database_url)


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_schema() -> None:
    from . import models  # noqa: F401

    if not config.auto_create_schema:
        return
    schema_engine = (
        engine
        if config.schema_database_url == config.database_url
        else build_engine(config.schema_database_url, for_schema=True)
    )
    try:
        Base.metadata.create_all(schema_engine)
    finally:
        if schema_engine is not engine:
            schema_engine.dispose()


def require_schema() -> None:
    if not inspect(engine).has_table("stations"):
        raise RuntimeError(
            "Database schema is missing. Run: "
            "python -m alembic -c backend/alembic.ini upgrade head"
        )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
