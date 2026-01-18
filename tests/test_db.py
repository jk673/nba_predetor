"""
Tests for database operations.
"""

from datetime import datetime

import pytest

from src.db.repository import DatabaseRepository


@pytest.fixture
def db_repo():
    """Create in-memory database for testing."""
    return DatabaseRepository(database_url="sqlite:///:memory:")


def test_team_upsert(db_repo):
    """Test team insert and update."""
    team_data = {
        "team_id": "lal",  # team_id is now stored as string
        "name": "Test Team",
        "abbreviation": "TST",
        "city": "Test City",
        "conference": "East",
    }

    # Insert
    team = db_repo.upsert_team(team_data)
    assert team.team_id == "lal"  # Stored as lowercase string
    assert team.name == "Test Team"

    # Update
    team_data["name"] = "Updated Team"
    team = db_repo.upsert_team(team_data)
    assert team.name == "Updated Team"


def test_team_upsert_numeric_id_converted_to_string(db_repo):
    """Test that numeric team_id is converted to string."""
    team_data = {
        "team_id": 12345,  # Numeric ID from API
        "name": "Numeric Team",
        "abbreviation": "NUM",
    }

    team = db_repo.upsert_team(team_data)
    assert team.team_id == "12345"  # Converted to string
    assert isinstance(team.team_id, str)


def test_elo_rating(db_repo):
    """Test Elo rating storage and retrieval."""
    # Add a team first (team_id is string, but EloRating uses internal team.id PK)
    team_data = {"team_id": "t1", "name": "Team 1", "abbreviation": "T1", "city": "City"}
    team = db_repo.upsert_team(team_data)

    # Save Elo rating using internal team.id (primary key)
    elo = db_repo.save_elo_rating(team_id=team.id, rating=1520.5, season=2024)
    assert elo.rating == 1520.5

    # Retrieve latest
    latest = db_repo.get_latest_elo(team_id=team.id, season=2024)
    assert latest.rating == 1520.5


def test_game_record(db_repo):
    """Test game record storage."""
    # Add teams (team_id is now string)
    home = db_repo.upsert_team(
        {"team_id": "hom", "name": "Home", "abbreviation": "HOM", "city": "City1"}
    )
    away = db_repo.upsert_team(
        {"team_id": "awy", "name": "Away", "abbreviation": "AWY", "city": "City2"}
    )

    # Add game (use internal team.id for FK references)
    game_data = {
        "game_id": 1,
        "home_team_id": home.id,  # Use internal PK
        "away_team_id": away.id,  # Use internal PK
        "game_date": datetime(2024, 1, 15),
        "season": 2024,
        "home_team_score": 110,
        "away_team_score": 105,
        "is_completed": True,
    }

    game = db_repo.upsert_game(game_data)
    assert game.home_team_score == 110
    assert game.is_completed is True
