"""
Tests for the Elo backfill script.
"""

import pytest
from datetime import datetime, date
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.schema import Base, GameRecord, TeamRecord, TeamEloRecord, EloRatingRecord
from src.db.repository import DatabaseRepository
from scripts.backfill_elo import (
    get_completed_games,
    backfill_elo_ratings,
    BackfillStats,
)


@pytest.fixture
def engine():
    """Create in-memory SQLite engine."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return engine


@pytest.fixture
def session(engine):
    """Create a database session."""
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def db_repo(engine):
    """Create a DatabaseRepository with test engine."""
    repo = DatabaseRepository.__new__(DatabaseRepository)
    repo.engine = engine
    repo.SessionLocal = sessionmaker(bind=engine)
    return repo


@pytest.fixture
def sample_teams(session) -> list[TeamRecord]:
    """Create sample teams for testing."""
    teams = [
        TeamRecord(
            team_id="lal",
            name="Los Angeles Lakers",
            abbreviation="LAL",
            city="Los Angeles",
            conference="West",
        ),
        TeamRecord(
            team_id="bos",
            name="Boston Celtics",
            abbreviation="BOS",
            city="Boston",
            conference="East",
        ),
        TeamRecord(
            team_id="gsw",
            name="Golden State Warriors",
            abbreviation="GSW",
            city="San Francisco",
            conference="West",
        ),
    ]
    for team in teams:
        session.add(team)
    session.commit()
    for team in teams:
        session.refresh(team)
    return teams


@pytest.fixture
def sample_games(session, sample_teams) -> list[GameRecord]:
    """Create sample games for testing."""
    # Note: is_completed is a hybrid_property derived from status, not a column
    games = [
        GameRecord(
            game_id="game1",
            home_team_id=sample_teams[0].id,  # LAL
            away_team_id=sample_teams[1].id,  # BOS
            date=datetime(2025, 10, 15),
            season=2025,
            home_score=110,
            away_score=105,
            status="Finished",
        ),
        GameRecord(
            game_id="game2",
            home_team_id=sample_teams[1].id,  # BOS
            away_team_id=sample_teams[2].id,  # GSW
            date=datetime(2025, 10, 16),
            season=2025,
            home_score=120,
            away_score=115,
            status="Finished",
        ),
        GameRecord(
            game_id="game3",
            home_team_id=sample_teams[2].id,  # GSW
            away_team_id=sample_teams[0].id,  # LAL
            date=datetime(2025, 10, 17),
            season=2025,
            home_score=130,
            away_score=125,
            status="After Over Time",
        ),
    ]
    for game in games:
        session.add(game)
    session.commit()
    for game in games:
        session.refresh(game)
    return games


class TestGetCompletedGames:
    """Tests for get_completed_games function."""

    def test_returns_completed_games_only(
        self, db_repo: DatabaseRepository, sample_teams, session
    ):
        """Test that only completed games are returned."""
        # Note: is_completed is a hybrid_property derived from status, not a column
        completed = GameRecord(
            game_id="completed1",
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            date=datetime(2025, 10, 15),
            season=2025,
            home_score=100,
            away_score=95,
            status="Finished",
        )
        scheduled = GameRecord(
            game_id="scheduled1",
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[2].id,
            date=datetime(2025, 10, 20),
            season=2025,
            status="Scheduled",
        )
        session.add_all([completed, scheduled])
        session.commit()

        games = get_completed_games(db_repo, 2025)

        assert len(games) == 1
        assert games[0].game_id == "completed1"

    def test_returns_games_ordered_by_date(
        self, db_repo: DatabaseRepository, sample_teams, session
    ):
        """Test that games are returned in chronological order."""
        game_late = GameRecord(
            game_id="late",
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            date=datetime(2025, 10, 20),
            season=2025,
            home_score=100,
            away_score=95,
            status="Finished",
        )
        game_early = GameRecord(
            game_id="early",
            home_team_id=sample_teams[1].id,
            away_team_id=sample_teams[2].id,
            date=datetime(2025, 10, 10),
            season=2025,
            home_score=110,
            away_score=105,
            status="Finished",
        )
        session.add_all([game_late, game_early])
        session.commit()

        games = get_completed_games(db_repo, 2025)

        assert len(games) == 2
        assert games[0].game_id == "early"
        assert games[1].game_id == "late"

    def test_filters_by_season(
        self, db_repo: DatabaseRepository, sample_teams, session
    ):
        """Test that games are filtered by season."""
        game_2025 = GameRecord(
            game_id="s2025",
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            date=datetime(2025, 10, 15),
            season=2025,
            home_score=100,
            away_score=95,
            status="Finished",
        )
        game_2024 = GameRecord(
            game_id="s2024",
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            date=datetime(2024, 10, 15),
            season=2024,
            home_score=100,
            away_score=95,
            status="Finished",
        )
        session.add_all([game_2025, game_2024])
        session.commit()

        games = get_completed_games(db_repo, 2025)

        assert len(games) == 1
        assert games[0].game_id == "s2025"


class TestBackfillStats:
    """Tests for BackfillStats dataclass."""

    def test_default_values(self):
        """Test that default values are zero."""
        stats = BackfillStats()

        assert stats.games_processed == 0
        assert stats.games_skipped == 0
        assert stats.errors == 0
        assert stats.teams_with_ratings == 0

    def test_increment_values(self):
        """Test that values can be incremented."""
        stats = BackfillStats()
        stats.games_processed += 5
        stats.errors += 1

        assert stats.games_processed == 5
        assert stats.errors == 1
