"""
Tests for EloInitializer class.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.db.schema import Base, TeamEloRecord, TeamRecord
from src.elo.initializer import (
    DEFAULT_ELO,
    CARRYOVER_WEIGHT,
    EloInitializer,
    InitializationResult,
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


class TestCalculateCarryover:
    """Tests for carry-over calculation."""

    def test_carryover_strong_team(self):
        """Test carry-over for a strong team (1700 Elo)."""
        # 1700 * 0.75 + 1500 * 0.25 = 1275 + 375 = 1650
        result = EloInitializer.calculate_carryover(1700.0)
        assert result == 1650.0

    def test_carryover_weak_team(self):
        """Test carry-over for a weak team (1300 Elo)."""
        # 1300 * 0.75 + 1500 * 0.25 = 975 + 375 = 1350
        result = EloInitializer.calculate_carryover(1300.0)
        assert result == 1350.0

    def test_carryover_average_team(self):
        """Test carry-over for an average team (1500 Elo)."""
        # 1500 * 0.75 + 1500 * 0.25 = 1125 + 375 = 1500
        result = EloInitializer.calculate_carryover(1500.0)
        assert result == 1500.0

    def test_carryover_custom_weight(self):
        """Test carry-over with custom weight."""
        # 1600 * 0.5 + 1500 * 0.5 = 800 + 750 = 1550
        result = EloInitializer.calculate_carryover(1600.0, weight=0.5)
        assert result == 1550.0

    def test_carryover_extreme_values(self):
        """Test carry-over with extreme Elo values."""
        # Very high Elo: 1900 * 0.75 + 1500 * 0.25 = 1800
        high_result = EloInitializer.calculate_carryover(1900.0)
        assert high_result == 1800.0  # Should regress toward mean

        # Very low Elo: 1100 * 0.75 + 1500 * 0.25 = 1200
        low_result = EloInitializer.calculate_carryover(1100.0)
        assert low_result == 1200.0  # Should regress toward mean


class TestGetPreviousSeason:
    """Tests for previous season calculation."""

    def test_get_previous_season(self):
        """Test getting previous season."""
        assert EloInitializer.get_previous_season(2024) == 2023
        assert EloInitializer.get_previous_season(2025) == 2024
        assert EloInitializer.get_previous_season(2000) == 1999


class TestInitializeSeason:
    """Tests for season initialization."""

    def test_initialize_new_season_no_carryover(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test initializing a new season without carry-over."""
        initializer = EloInitializer(session)
        result = initializer.initialize_season(2024, use_carryover=False)

        assert result.season == 2024
        assert result.teams_initialized == 3
        assert result.teams_with_default == 3
        assert result.teams_with_carryover == 0

        # Verify all teams have default Elo
        for team in sample_teams:
            assert result.ratings[team.id] == DEFAULT_ELO

        # Verify database records
        records = initializer.get_all_elos(2024)
        assert len(records) == 3

    def test_initialize_season_with_carryover(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test initializing a season with carry-over from previous season."""
        initializer = EloInitializer(session)

        # Set up previous season data
        prev_elos = {
            sample_teams[0].id: 1700.0,  # LAL - strong
            sample_teams[1].id: 1300.0,  # BOS - weak
            # GSW has no previous data
        }
        for team_id, elo in prev_elos.items():
            session.add(TeamEloRecord(team_id=team_id, season=2023, elo_rating=elo))
        session.commit()

        # Initialize 2024 season
        result = initializer.initialize_season(2024, use_carryover=True)

        assert result.teams_initialized == 3
        assert result.teams_with_carryover == 2
        assert result.teams_with_default == 1

        # Verify carry-over was applied
        assert result.ratings[sample_teams[0].id] == 1650.0  # 1700 -> 1650
        assert result.ratings[sample_teams[1].id] == 1350.0  # 1300 -> 1350
        assert result.ratings[sample_teams[2].id] == DEFAULT_ELO  # No prev data

    def test_initialize_idempotent_without_force(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test that initialization is idempotent without force_reset."""
        initializer = EloInitializer(session)

        # First initialization
        result1 = initializer.initialize_season(2024, use_carryover=False)
        assert result1.teams_initialized == 3

        # Second initialization without force - should skip existing
        result2 = initializer.initialize_season(2024, use_carryover=False)
        assert result2.teams_initialized == 0

        # Still only 3 records in DB
        records = initializer.get_all_elos(2024)
        assert len(records) == 3

    def test_initialize_with_force_reset(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test that force_reset overwrites existing records."""
        initializer = EloInitializer(session)

        # First initialization
        initializer.initialize_season(2024, use_carryover=False)

        # Manually change one rating
        record = initializer.get_team_elo(sample_teams[0].id, 2024)
        record.elo_rating = 1600.0
        session.commit()

        # Re-initialize with force
        result = initializer.initialize_season(2024, use_carryover=False, force_reset=True)

        assert result.teams_initialized == 3

        # Rating should be reset to default
        updated_record = initializer.get_team_elo(sample_teams[0].id, 2024)
        assert updated_record.elo_rating == DEFAULT_ELO

    def test_initialize_dry_run(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test that dry_run doesn't modify database."""
        initializer = EloInitializer(session)

        result = initializer.initialize_season(2024, use_carryover=False, dry_run=True)

        assert result.teams_initialized == 3
        assert len(result.ratings) == 3

        # No records should be in database
        records = initializer.get_all_elos(2024)
        assert len(records) == 0

    def test_initialize_no_teams(self, session: Session):
        """Test initialization when no teams exist."""
        initializer = EloInitializer(session)

        result = initializer.initialize_season(2024)

        assert result.teams_initialized == 0
        assert result.teams_with_carryover == 0
        assert result.teams_with_default == 0


class TestUpsertTeamElo:
    """Tests for upsert_team_elo method."""

    def test_upsert_creates_new_record(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test that upsert creates a new record when none exists."""
        initializer = EloInitializer(session)

        record = initializer.upsert_team_elo(sample_teams[0].id, 2024, 1600.0)

        assert record.team_id == sample_teams[0].id
        assert record.season == 2024
        assert record.elo_rating == 1600.0

    def test_upsert_updates_existing_record(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test that upsert updates an existing record."""
        initializer = EloInitializer(session)

        # Create initial record
        initializer.upsert_team_elo(sample_teams[0].id, 2024, 1500.0)

        # Update it
        record = initializer.upsert_team_elo(sample_teams[0].id, 2024, 1650.0)

        assert record.elo_rating == 1650.0

        # Only one record should exist
        records = session.query(TeamEloRecord).filter_by(
            team_id=sample_teams[0].id, season=2024
        ).all()
        assert len(records) == 1


class TestGetTeamElo:
    """Tests for get_team_elo method."""

    def test_get_team_elo_exists(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test getting an existing team Elo."""
        initializer = EloInitializer(session)
        initializer.upsert_team_elo(sample_teams[0].id, 2024, 1550.0)

        record = initializer.get_team_elo(sample_teams[0].id, 2024)

        assert record is not None
        assert record.elo_rating == 1550.0

    def test_get_team_elo_not_exists(
        self, session: Session, sample_teams: list[TeamRecord]
    ):
        """Test getting a non-existent team Elo returns None."""
        initializer = EloInitializer(session)

        record = initializer.get_team_elo(sample_teams[0].id, 2024)

        assert record is None


class TestInitializationResultDataclass:
    """Tests for InitializationResult dataclass."""

    def test_initialization_result_attributes(self):
        """Test that InitializationResult has expected attributes."""
        result = InitializationResult(
            season=2024,
            teams_initialized=30,
            teams_with_carryover=25,
            teams_with_default=5,
            ratings={1: 1500.0, 2: 1550.0},
        )

        assert result.season == 2024
        assert result.teams_initialized == 30
        assert result.teams_with_carryover == 25
        assert result.teams_with_default == 5
        assert len(result.ratings) == 2
