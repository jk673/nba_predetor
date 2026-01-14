"""
Tests for database operations.
"""

import pytest
from datetime import datetime
from src.db.repository import DatabaseRepository
from src.db.schema import TeamRecord


@pytest.fixture
def db_repo():
    """Create in-memory database for testing."""
    return DatabaseRepository(database_url="sqlite:///:memory:")


def test_team_upsert(db_repo):
    """Test team insert and update."""
    team_data = {
        "team_id": 1,
        "name": "Test Team",
        "abbreviation": "TST",
        "city": "Test City",
        "conference": "East",
    }

    # Insert
    team = db_repo.upsert_team(team_data)
    assert team.team_id == 1
    assert team.name == "Test Team"

    # Update
    team_data["name"] = "Updated Team"
    team = db_repo.upsert_team(team_data)
    assert team.name == "Updated Team"


def test_elo_rating(db_repo):
    """Test Elo rating storage and retrieval."""
    # Add a team first
    team_data = {"team_id": 1, "name": "Team 1", "abbreviation": "T1", "city": "City"}
    db_repo.upsert_team(team_data)

    # Save Elo rating
    elo = db_repo.save_elo_rating(team_id=1, rating=1520.5, season=2024)
    assert elo.rating == 1520.5

    # Retrieve latest
    latest = db_repo.get_latest_elo(team_id=1, season=2024)
    assert latest.rating == 1520.5


def test_game_record(db_repo):
    """Test game record storage."""
    # Add teams
    db_repo.upsert_team({"team_id": 1, "name": "Home", "abbreviation": "HOM", "city": "City1"})
    db_repo.upsert_team({"team_id": 2, "name": "Away", "abbreviation": "AWY", "city": "City2"})

    # Add game
    game_data = {
        "game_id": 1,
        "home_team_id": 1,
        "away_team_id": 2,
        "game_date": datetime(2024, 1, 15),
        "season": 2024,
        "home_team_score": 110,
        "away_team_score": 105,
        "is_completed": True,
    }

    game = db_repo.upsert_game(game_data)
    assert game.home_team_score == 110
    assert game.is_completed is True
