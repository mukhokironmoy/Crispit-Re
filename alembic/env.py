"""
- Acts as the bridge between Alembic, Crispit's SQLAlchemy models and PostgreSQL.
- Defines how migration operations are executed.
"""

import logging
from logging.config import fileConfig

from sqlalchemy import create_engine, pool

import crispit.models  # noqa: F401 - Register all ORM tables on Base.metadata.
from alembic import context
from crispit.core.config import get_settings
from crispit.db.base import Base

settings = get_settings()
target_metadata = Base.metadata

if context.config.config_file_name is not None:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)
    logging.getLogger().setLevel(settings.log_level)

# Generates SQL statements without connecting to or modifying the database.
def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()

# Establishes a PostgreSQL connection and executes migration operations against the database.
def run_migrations_online() -> None:
    engine = create_engine(
        settings.database_url,
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": 3},
    )
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
