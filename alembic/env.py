"""
Alembic migration environment configuration.

This module configures the Alembic migration environment for the NBA predictor
database. It supports both online (direct) and offline (SQL script) migrations.
"""

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import engine_from_config, pool

from alembic import context

# Add project root to path for imports
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# Load environment variables
load_dotenv()

# Import the SQLAlchemy Base and models
from src.db.schema import Base  # noqa: E402

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
# Note: disable_existing_loggers=False is important to avoid disabling
# loggers from other modules (which would break pytest caplog fixture)
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata


def get_database_url() -> str:
    """
    Get database URL from config or environment.

    Priority:
    1. sqlalchemy.url from alembic config (set by tests or CLI)
    2. DATABASE_URL environment variable
    3. ALEMBIC_DATABASE_URL environment variable
    4. Default SQLite database
    """
    # First check if URL was set in config (e.g., by tests)
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url

    # Then check environment variables
    url = os.getenv("DATABASE_URL") or os.getenv("ALEMBIC_DATABASE_URL")
    if url:
        return url

    return "sqlite:///./nba_predictor.db"


def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode.

    This configures the context with just a URL and not an Engine,
    though an Engine is acceptable here as well. By skipping the Engine
    creation we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.
    """
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,  # Important for SQLite ALTER TABLE support
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations in 'online' mode.

    In this scenario we need to create an Engine and associate a
    connection with the context.
    """
    # Get the URL
    url = get_database_url()

    # Create configuration dict for engine creation
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = url

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # Important for SQLite ALTER TABLE support
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
