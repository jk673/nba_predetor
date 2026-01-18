"""
Database initialization module.

Provides functions to initialize the NBA predictor database using raw SQL DDL scripts.
This is an alternative to using SQLAlchemy's create_all() method, providing
more control over schema creation and supporting migration workflows.
"""

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

# Path to DDL scripts directory
DDL_DIR = Path(__file__).parent / "ddl"


def _read_sql_file(filename: str) -> str:
    """
    Read SQL file contents from the DDL directory.

    Args:
        filename: Name of the SQL file in the ddl directory

    Returns:
        SQL script content as string

    Raises:
        FileNotFoundError: If the SQL file doesn't exist
    """
    sql_path = DDL_DIR / filename
    if not sql_path.exists():
        raise FileNotFoundError(f"DDL file not found: {sql_path}")
    return sql_path.read_text(encoding="utf-8")


def create_tables(conn: sqlite3.Connection) -> None:
    """
    Create all database tables.

    Executes the 001_create_tables.sql script to create all required tables.
    Uses IF NOT EXISTS to make this operation idempotent.

    Args:
        conn: Active SQLite database connection
    """
    sql = _read_sql_file("001_create_tables.sql")
    conn.executescript(sql)
    conn.commit()
    logger.info("Tables created successfully")


def create_indexes(conn: sqlite3.Connection) -> None:
    """
    Create all database indexes.

    Executes the 002_create_indexes.sql script to create performance indexes.
    Uses IF NOT EXISTS to make this operation idempotent.

    Args:
        conn: Active SQLite database connection
    """
    sql = _read_sql_file("002_create_indexes.sql")
    conn.executescript(sql)
    conn.commit()
    logger.info("Indexes created successfully")


def create_constraints(conn: sqlite3.Connection) -> None:
    """
    Create additional constraints and triggers.

    Executes the 003_add_constraints.sql script to add:
    - Triggers for updated_at timestamps
    - Data validation triggers
    - Integrity check views

    Uses IF NOT EXISTS to make this operation idempotent.

    Args:
        conn: Active SQLite database connection
    """
    sql = _read_sql_file("003_add_constraints.sql")
    conn.executescript(sql)
    conn.commit()
    logger.info("Constraints and triggers created successfully")


def initialize_database(db_path: str) -> None:
    """
    Initialize a new database with the complete schema.

    Creates all tables, indexes, and constraints by running all DDL scripts
    in order. This function is idempotent and can be run multiple times safely.

    Args:
        db_path: Path to the SQLite database file

    Example:
        >>> from src.db.initialize import initialize_database
        >>> initialize_database("nba_predictor.db")
    """
    logger.info(f"Initializing database at {db_path}")

    conn = sqlite3.connect(db_path)
    try:
        # Enable foreign keys
        conn.execute("PRAGMA foreign_keys = ON")

        # Run all DDL scripts in order
        create_tables(conn)
        create_indexes(conn)
        create_constraints(conn)

        logger.info("Database initialization complete")
    finally:
        conn.close()


def get_table_names(conn: sqlite3.Connection) -> list[str]:
    """
    Get list of all table names in the database.

    Args:
        conn: Active SQLite database connection

    Returns:
        List of table names (excludes sqlite_* internal tables)
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT name FROM sqlite_master
        WHERE type='table' AND name NOT LIKE 'sqlite_%'
        ORDER BY name
        """
    )
    return [row[0] for row in cursor.fetchall()]


def get_index_names(conn: sqlite3.Connection) -> list[str]:
    """
    Get list of all index names in the database.

    Args:
        conn: Active SQLite database connection

    Returns:
        List of index names (excludes sqlite_autoindex_* internal indexes)
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT name FROM sqlite_master
        WHERE type='index' AND name NOT LIKE 'sqlite_autoindex_%'
        ORDER BY name
        """
    )
    return [row[0] for row in cursor.fetchall()]


def get_table_columns(conn: sqlite3.Connection, table_name: str) -> list[dict]:
    """
    Get column information for a table.

    Args:
        conn: Active SQLite database connection
        table_name: Name of the table

    Returns:
        List of column info dicts with keys: cid, name, type, notnull, dflt_value, pk
    """
    cursor = conn.cursor()
    cursor.execute(f"PRAGMA table_info({table_name})")
    columns = []
    for row in cursor.fetchall():
        columns.append(
            {
                "cid": row[0],
                "name": row[1],
                "type": row[2],
                "notnull": bool(row[3]),
                "dflt_value": row[4],
                "pk": bool(row[5]),
            }
        )
    return columns


def get_foreign_keys(conn: sqlite3.Connection, table_name: str) -> list[dict]:
    """
    Get foreign key information for a table.

    Args:
        conn: Active SQLite database connection
        table_name: Name of the table

    Returns:
        List of FK info dicts with keys: id, seq, table, from, to, on_update, on_delete
    """
    cursor = conn.cursor()
    cursor.execute(f"PRAGMA foreign_key_list({table_name})")
    fks = []
    for row in cursor.fetchall():
        fks.append(
            {
                "id": row[0],
                "seq": row[1],
                "table": row[2],
                "from": row[3],
                "to": row[4],
                "on_update": row[5],
                "on_delete": row[6],
            }
        )
    return fks


def verify_schema(conn: sqlite3.Connection) -> dict:
    """
    Verify that the database schema matches expected structure.

    Args:
        conn: Active SQLite database connection

    Returns:
        Dict with verification results including:
        - tables: list of table names
        - indexes: list of index names
        - is_valid: bool indicating if schema is complete
        - missing_tables: list of missing required tables
        - missing_indexes: list of missing required indexes
    """
    # Expected tables (NBA11-13 core schema)
    expected_tables = {
        "teams",
        "players",
        "games",
        "player_stats",
        "injuries",
        "standings",
    }

    # Expected indexes (critical ones)
    expected_indexes = {
        "ix_teams_team_id",
        "ix_players_player_id",
        "ix_games_game_id",
        "ix_games_date",
        "ix_player_stats_player_id",
        "ix_standings_team_season_date",
    }

    tables = set(get_table_names(conn))
    indexes = set(get_index_names(conn))

    missing_tables = expected_tables - tables
    missing_indexes = expected_indexes - indexes

    return {
        "tables": sorted(tables),
        "indexes": sorted(indexes),
        "is_valid": len(missing_tables) == 0 and len(missing_indexes) == 0,
        "missing_tables": sorted(missing_tables),
        "missing_indexes": sorted(missing_indexes),
    }


def drop_all_tables(conn: sqlite3.Connection) -> None:
    """
    Drop all tables from the database.

    WARNING: This is destructive and should only be used in tests.

    Args:
        conn: Active SQLite database connection
    """
    # Disable foreign keys temporarily
    conn.execute("PRAGMA foreign_keys = OFF")

    tables = get_table_names(conn)
    for table in tables:
        conn.execute(f"DROP TABLE IF EXISTS {table}")

    conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()
    logger.warning(f"Dropped {len(tables)} tables")
