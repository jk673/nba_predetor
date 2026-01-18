#!/usr/bin/env python3
"""
Database migration CLI tool.

Provides a convenient command-line interface for managing database migrations
using Alembic. Wraps common Alembic operations with sensible defaults.

Usage:
    python -m scripts.db.migrate upgrade      # Apply all pending migrations
    python -m scripts.db.migrate downgrade    # Rollback last migration
    python -m scripts.db.migrate current      # Show current revision
    python -m scripts.db.migrate history      # Show migration history
    python -m scripts.db.migrate heads        # Show current head revisions
    python -m scripts.db.migrate generate MSG # Generate a new migration

Examples:
    # Apply all migrations
    python -m scripts.db.migrate upgrade

    # Rollback one migration
    python -m scripts.db.migrate downgrade

    # Generate a new migration
    python -m scripts.db.migrate generate "Add user preferences table"
"""

import argparse
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from dotenv import load_dotenv  # noqa: E402

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

# Load environment variables
load_dotenv()


def get_alembic_config() -> Config:
    """
    Get Alembic configuration object.

    Returns:
        Alembic Config object with proper paths configured.
    """
    # Find alembic.ini
    alembic_ini = project_root / "alembic.ini"
    if not alembic_ini.exists():
        raise FileNotFoundError(f"alembic.ini not found at {alembic_ini}")

    config = Config(str(alembic_ini))

    # Set script location to absolute path
    config.set_main_option("script_location", str(project_root / "alembic"))

    return config


def upgrade(revision: str = "head") -> None:
    """
    Upgrade database to a later version.

    Args:
        revision: Target revision. Defaults to "head" (latest).
    """
    config = get_alembic_config()
    print(f"Upgrading database to {revision}...")
    command.upgrade(config, revision)
    print("Upgrade complete.")


def downgrade(revision: str = "-1") -> None:
    """
    Downgrade database to a previous version.

    Args:
        revision: Target revision. Defaults to "-1" (one step back).
    """
    config = get_alembic_config()
    print(f"Downgrading database by {revision}...")
    command.downgrade(config, revision)
    print("Downgrade complete.")


def current() -> None:
    """Show current database revision."""
    config = get_alembic_config()
    print("Current database revision:")
    command.current(config, verbose=True)


def history(verbose: bool = False) -> None:
    """
    Show migration history.

    Args:
        verbose: Show full revision info if True.
    """
    config = get_alembic_config()
    print("Migration history:")
    command.history(config, verbose=verbose)


def heads() -> None:
    """Show current head revisions."""
    config = get_alembic_config()
    print("Current head revisions:")
    command.heads(config, verbose=True)


def generate(message: str, autogenerate: bool = False) -> None:
    """
    Generate a new migration.

    Args:
        message: Migration message/description.
        autogenerate: If True, auto-detect changes from models.
    """
    config = get_alembic_config()
    print(f"Generating migration: {message}")
    command.revision(config, message=message, autogenerate=autogenerate)
    print("Migration generated.")


def stamp(revision: str = "head") -> None:
    """
    Stamp database with a revision without running migrations.

    Useful for marking an existing database as up-to-date.

    Args:
        revision: Revision to stamp. Defaults to "head".
    """
    config = get_alembic_config()
    print(f"Stamping database with revision {revision}...")
    command.stamp(config, revision)
    print("Stamp complete.")


def check() -> None:
    """Check if there are pending migrations."""
    config = get_alembic_config()
    print("Checking for pending migrations...")
    command.check(config)


def main() -> None:
    """Main entry point for CLI."""
    parser = argparse.ArgumentParser(
        description="NBA Predictor Database Migration Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Upgrade command
    upgrade_parser = subparsers.add_parser("upgrade", help="Apply migrations")
    upgrade_parser.add_argument(
        "revision",
        nargs="?",
        default="head",
        help="Target revision (default: head)",
    )

    # Downgrade command
    downgrade_parser = subparsers.add_parser("downgrade", help="Rollback migrations")
    downgrade_parser.add_argument(
        "revision",
        nargs="?",
        default="-1",
        help="Steps to downgrade or target revision (default: -1)",
    )

    # Current command
    subparsers.add_parser("current", help="Show current revision")

    # History command
    history_parser = subparsers.add_parser("history", help="Show migration history")
    history_parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show verbose output",
    )

    # Heads command
    subparsers.add_parser("heads", help="Show head revisions")

    # Generate command
    generate_parser = subparsers.add_parser("generate", help="Generate new migration")
    generate_parser.add_argument("message", help="Migration message")
    generate_parser.add_argument(
        "--autogenerate",
        "-a",
        action="store_true",
        help="Auto-detect changes from models",
    )

    # Stamp command
    stamp_parser = subparsers.add_parser("stamp", help="Stamp database with revision")
    stamp_parser.add_argument(
        "revision",
        nargs="?",
        default="head",
        help="Revision to stamp (default: head)",
    )

    # Check command
    subparsers.add_parser("check", help="Check for pending migrations")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    try:
        if args.command == "upgrade":
            upgrade(args.revision)
        elif args.command == "downgrade":
            downgrade(args.revision)
        elif args.command == "current":
            current()
        elif args.command == "history":
            history(args.verbose)
        elif args.command == "heads":
            heads()
        elif args.command == "generate":
            generate(args.message, args.autogenerate)
        elif args.command == "stamp":
            stamp(args.revision)
        elif args.command == "check":
            check()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
