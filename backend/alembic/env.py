from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from backend.app import models  # noqa: F401
from backend.app.config import config as app_config
from backend.app.database import Base


alembic_config = context.config
if alembic_config.config_file_name is not None:
    fileConfig(alembic_config.config_file_name)

target_metadata = Base.metadata


def migration_url() -> str:
    url = app_config.schema_database_url
    if url.startswith("postgresql+") and "-pooler." in url:
        raise RuntimeError(
            "DIRECT_DATABASE_URL must use the direct Neon endpoint, not the -pooler endpoint"
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=migration_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = migration_url()
    connect_args = (
        {"connect_timeout": app_config.database_connect_timeout_seconds}
        if url.startswith("postgresql+")
        else {}
    )
    engine = create_engine(
        url,
        poolclass=NullPool,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
