"""
Integration tests for EloEngine with team_elo table.

Tests that EloEngine properly integrates with:
- team_elo table (current ratings)
- elo_ratings table (history)
- EloInitializer (season reset)
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.db.schema import Base, EloRatingRecord, TeamEloRecord, TeamRecord
from src.db.repository import DatabaseRepository
from src.elo.engine import EloEngine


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
def sample_teams(session: Session) -> list[TeamRecord]:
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
    ]
    for team in teams:
        session.add(team)
    session.commit()
    for team in teams:
        session.refresh(team)
    return teams


class TestEloEngineGetRating:
    """Tests for get_team_rating method."""

    def test_get_rating_from_team_elo_table(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that get_team_rating reads from team_elo table."""
        engine = EloEngine(db_repo=db_repo)

        # Insert into team_elo table
        db_repo.upsert_current_team_elo(sample_teams[0].id, 2024, 1600.0)

        rating = engine.get_team_rating(sample_teams[0].id, 2024)
        assert rating == 1600.0

    def test_get_rating_falls_back_to_history(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test fallback to elo_ratings table when team_elo is empty."""
        engine = EloEngine(db_repo=db_repo)

        # Insert only into elo_ratings (history) table
        db_repo.save_elo_rating(sample_teams[0].id, 1550.0, 2024)

        rating = engine.get_team_rating(sample_teams[0].id, 2024)
        assert rating == 1550.0

    def test_get_rating_returns_default_when_no_data(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that default rating is returned when no data exists."""
        engine = EloEngine(db_repo=db_repo, initial_rating=1500.0)

        rating = engine.get_team_rating(sample_teams[0].id, 2024)
        assert rating == 1500.0

    def test_get_rating_uses_cache(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that cached values are used on subsequent calls."""
        engine = EloEngine(db_repo=db_repo)

        # First call should query database
        rating1 = engine.get_team_rating(sample_teams[0].id, 2024)

        # Update database directly
        db_repo.upsert_current_team_elo(sample_teams[0].id, 2024, 1700.0)

        # Second call should use cache (old value)
        rating2 = engine.get_team_rating(sample_teams[0].id, 2024)
        assert rating2 == rating1  # Still cached value


class TestEloEngineUpdateRatings:
    """Tests for update_ratings method."""

    def test_update_ratings_updates_both_tables(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that update_ratings writes to both tables."""
        engine = EloEngine(db_repo=db_repo)

        # Initial ratings
        db_repo.upsert_current_team_elo(sample_teams[0].id, 2024, 1500.0)
        db_repo.upsert_current_team_elo(sample_teams[1].id, 2024, 1500.0)

        # Simulate a game
        new_home, new_away = engine.update_ratings(
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            home_score=110,
            away_score=100,
            season=2024,
            game_id=1,
        )

        # Verify team_elo table was updated
        home_elo = db_repo.get_current_team_elo(sample_teams[0].id, 2024)
        away_elo = db_repo.get_current_team_elo(sample_teams[1].id, 2024)
        assert home_elo.elo_rating == new_home
        assert away_elo.elo_rating == new_away

        # Verify elo_ratings (history) table was updated
        home_history = db_repo.get_latest_elo(sample_teams[0].id, 2024)
        away_history = db_repo.get_latest_elo(sample_teams[1].id, 2024)
        assert home_history.rating == new_home
        assert away_history.rating == new_away

    def test_update_ratings_home_win(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test rating changes after home team wins."""
        engine = EloEngine(db_repo=db_repo)

        new_home, new_away = engine.update_ratings(
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            home_score=110,
            away_score=100,
            season=2024,
        )

        # Home team won, should gain rating
        assert new_home > 1500.0
        # Away team lost, should lose rating
        assert new_away < 1500.0

    def test_update_ratings_away_win(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test rating changes after away team wins."""
        engine = EloEngine(db_repo=db_repo)

        new_home, new_away = engine.update_ratings(
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            home_score=100,
            away_score=110,
            season=2024,
        )

        # Away team upset at home, should gain more
        assert new_away > 1500.0
        # Home team lost at home, should lose rating
        assert new_home < 1500.0


class TestEloEngineResetSeason:
    """Tests for reset_season_ratings method."""

    def test_reset_season_initializes_team_elo(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that reset_season_ratings populates team_elo table."""
        engine = EloEngine(db_repo=db_repo)

        # Set up previous season data
        db_repo.upsert_current_team_elo(sample_teams[0].id, 2023, 1600.0)
        db_repo.upsert_current_team_elo(sample_teams[1].id, 2023, 1400.0)

        # Reset for new season
        ratings = engine.reset_season_ratings(2024, carry_over_pct=0.75)

        # Verify ratings were calculated with carry-over
        # 1600 * 0.75 + 1500 * 0.25 = 1575
        assert ratings[sample_teams[0].id] == 1575.0
        # 1400 * 0.75 + 1500 * 0.25 = 1425
        assert ratings[sample_teams[1].id] == 1425.0

        # Verify team_elo table was populated
        home_elo = db_repo.get_current_team_elo(sample_teams[0].id, 2024)
        away_elo = db_repo.get_current_team_elo(sample_teams[1].id, 2024)
        assert home_elo.elo_rating == 1575.0
        assert away_elo.elo_rating == 1425.0

    def test_reset_season_creates_history_entries(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that reset_season_ratings also creates elo_ratings history entries."""
        engine = EloEngine(db_repo=db_repo)

        ratings = engine.reset_season_ratings(2024)

        # Verify elo_ratings (history) entries were created
        for team in sample_teams:
            history = db_repo.get_latest_elo(team.id, 2024)
            assert history is not None
            assert history.rating == ratings[team.id]

    def test_reset_season_default_rating_when_no_history(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that teams without history get default rating."""
        engine = EloEngine(db_repo=db_repo, initial_rating=1500.0)

        # No previous season data
        ratings = engine.reset_season_ratings(2024)

        # All teams should have default rating
        for team in sample_teams:
            assert ratings[team.id] == 1500.0


class TestEloEngineP0Calculation:
    """Tests for calculate_p0 method."""

    def test_p0_uses_team_elo_ratings(
        self, db_repo: DatabaseRepository, sample_teams: list[TeamRecord]
    ):
        """Test that P0 calculation uses current ratings from team_elo."""
        engine = EloEngine(db_repo=db_repo)

        # Set different ratings
        db_repo.upsert_current_team_elo(sample_teams[0].id, 2024, 1700.0)  # Strong
        db_repo.upsert_current_team_elo(sample_teams[1].id, 2024, 1300.0)  # Weak

        p0, home_elo, away_elo = engine.calculate_p0(
            home_team_id=sample_teams[0].id,
            away_team_id=sample_teams[1].id,
            season=2024,
        )

        assert home_elo == 1700.0
        assert away_elo == 1300.0
        # Strong home team should have high win probability
        assert p0 > 0.8
