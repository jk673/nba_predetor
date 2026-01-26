"""
Integration test fixtures for data pipeline validation.

These fixtures connect to the production database to verify actual collected data.
All tests are read-only and will not modify production data.
"""

import os
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# Default production database path
DEFAULT_DB_PATH = Path("/home/chun/work/nba_predetor/nba_predictor.db")


@pytest.fixture(scope="module")
def prod_db_path() -> Path:
    """Get production database path from environment or default.

    Returns:
        Path to the production database file

    Environment Variables:
        NBA_PREDICTOR_DB_PATH: Override default database path
    """
    env_path = os.environ.get("NBA_PREDICTOR_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


@pytest.fixture(scope="module")
def prod_engine(prod_db_path: Path):
    """Create SQLAlchemy engine connected to production database.

    This fixture creates a read-only connection to the production database.
    Tests should not write to this database.

    Args:
        prod_db_path: Path to the production database

    Yields:
        SQLAlchemy Engine instance

    Skips:
        If the production database file does not exist
    """
    if not prod_db_path.exists():
        pytest.skip(f"Production database not found at {prod_db_path}")

    engine = create_engine(
        f"sqlite:///{prod_db_path}",
        echo=False,
        connect_args={"check_same_thread": False},
    )
    yield engine
    engine.dispose()


@pytest.fixture(scope="function")
def db_session(prod_engine) -> Session:
    """Create database session for integration tests.

    Creates a session that connects to the production database.
    The session is rolled back after each test to ensure no modifications
    are persisted (though tests should be read-only anyway).

    Args:
        prod_engine: SQLAlchemy engine from prod_engine fixture

    Yields:
        SQLAlchemy Session instance
    """
    SessionLocal = sessionmaker(bind=prod_engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture(scope="module")
def current_season() -> int:
    """Get the current NBA season year.

    The NBA season spans two calendar years (e.g., 2024-25 season).
    This returns the starting year of the current season based on today's date.

    Returns:
        Season starting year (e.g., 2024 for 2024-25 season)

    Logic:
        - October onwards: current calendar year
        - Before October: previous calendar year
    """
    today = date.today()
    if today.month >= 10:
        return today.year
    return today.year - 1


@pytest.fixture(scope="module")
def today() -> date:
    """Get today's date for freshness checks.

    Returns:
        Current date
    """
    return date.today()


@pytest.fixture(scope="module")
def freshness_threshold() -> timedelta:
    """Get the data freshness threshold.

    Returns:
        Timedelta representing maximum acceptable age of data (24 hours)
    """
    return timedelta(hours=24)


@pytest.fixture(scope="module")
def star_players() -> list[dict]:
    """Get list of known star players for verification.

    Returns a list of star players with their expected attributes.
    Used for A-3-5 star player data verification test.

    Note: Some data sources store names with special characters (e.g., Dončić),
    while others use ASCII (e.g., Doncic). The name_patterns list supports both.

    Returns:
        List of dicts with player name patterns for matching
    """
    return [
        {"name": "LeBron James", "name_patterns": ["%LeBron%"], "min_ppg": 15.0},
        {"name": "Stephen Curry", "name_patterns": ["%Curry%"], "min_ppg": 15.0},
        {"name": "Giannis Antetokounmpo", "name_patterns": ["%Giannis%"], "min_ppg": 20.0},
        {"name": "Luka Dončić", "name_patterns": ["%Dončić%", "%Doncic%"], "min_ppg": 20.0},
        {"name": "Nikola Jokić", "name_patterns": ["%Jokić%", "%Jokic%"], "min_ppg": 20.0},
    ]


@pytest.fixture(scope="module")
def nba_team_count() -> int:
    """Expected number of NBA teams.

    Returns:
        30 (NBA has 30 teams)
    """
    return 30


@pytest.fixture(scope="module")
def min_players_per_team() -> int:
    """Minimum expected players per team.

    Returns:
        10 (NBA roster minimum is ~12-15, but accounting for data gaps)
    """
    return 10


@pytest.fixture(scope="module")
def min_total_players() -> int:
    """Minimum expected total players in the league.

    Returns:
        400 (30 teams x ~15 players with some buffer)
    """
    return 400
