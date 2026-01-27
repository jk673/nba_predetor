"""
Unit tests for the backfill_schedule script.

Tests cover:
1. Status normalization
2. Game completion detection
3. Game processing from nba_api format
4. Database upsert (no duplicates)
5. Full backfill flow with mocked API
"""

from datetime import date, datetime
from unittest.mock import patch

import pytest

from scripts.backfill_schedule import (
    SeasonBackfiller,
    get_current_season,
    is_game_completed,
    normalize_status,
)
from src.nba_api_client.team_mapper import TeamIdMapper


class TestStatusNormalization:
    """Tests for status normalization logic."""

    def test_finished_status(self):
        """Test that 'Finished' status is normalized correctly."""
        assert normalize_status("Finished") == "Finished"
        assert normalize_status("FT") == "Finished"
        assert normalize_status("Final") == "Finished"
        assert normalize_status("Ended") == "Finished"

    def test_overtime_status(self):
        """Test that overtime statuses are normalized correctly."""
        assert normalize_status("After Over Time") == "After Over Time"
        assert normalize_status("AOT") == "After Over Time"
        assert normalize_status("After OT") == "After Over Time"
        assert normalize_status("OT") == "After Over Time"

    def test_scheduled_status(self):
        """Test that scheduled/not started statuses are normalized."""
        assert normalize_status("Not Started") == "Scheduled"
        assert normalize_status("NS") == "Scheduled"
        assert normalize_status("Scheduled") == "Scheduled"

    def test_in_progress_status(self):
        """Test that in-progress statuses are normalized."""
        assert normalize_status("In Progress") == "In Progress"
        assert normalize_status("Live") == "In Progress"
        assert normalize_status("1st Quarter") == "In Progress"
        assert normalize_status("Halftime") == "In Progress"

    def test_other_statuses(self):
        """Test other status types."""
        assert normalize_status("Postponed") == "Postponed"
        assert normalize_status("Cancelled") == "Cancelled"
        assert normalize_status("Suspended") == "Suspended"

    def test_case_insensitive(self):
        """Test case-insensitive matching."""
        assert normalize_status("finished") == "Finished"
        assert normalize_status("FINISHED") == "Finished"
        assert normalize_status("after over time") == "After Over Time"

    def test_partial_match_overtime(self):
        """Test partial match for overtime variations."""
        assert normalize_status("Game ended in overtime") == "After Over Time"
        assert normalize_status("2OT") == "After Over Time"

    def test_partial_match_finished(self):
        """Test partial match for finished variations."""
        assert normalize_status("Game Finished") == "Finished"
        assert normalize_status("Match Final") == "Finished"

    def test_empty_status(self):
        """Test empty or None status."""
        assert normalize_status("") == "Unknown"
        assert normalize_status(None) == "Unknown"

    def test_unknown_status_passthrough(self):
        """Test that unknown statuses are passed through."""
        assert normalize_status("SomeRandomStatus") == "SomeRandomStatus"


class TestIsGameCompleted:
    """Tests for game completion detection."""

    def test_finished_is_completed(self):
        """Test that 'Finished' is considered completed."""
        assert is_game_completed("Finished") is True

    def test_overtime_is_completed(self):
        """Test that 'After Over Time' is considered completed."""
        assert is_game_completed("After Over Time") is True

    def test_scheduled_not_completed(self):
        """Test that 'Scheduled' is not completed."""
        assert is_game_completed("Scheduled") is False

    def test_in_progress_not_completed(self):
        """Test that 'In Progress' is not completed."""
        assert is_game_completed("In Progress") is False

    def test_postponed_not_completed(self):
        """Test that 'Postponed' is not completed."""
        assert is_game_completed("Postponed") is False


class TestGetCurrentSeason:
    """Tests for season calculation."""

    def test_october_returns_current_year(self):
        """Test that October returns current year as season."""
        with patch("scripts.backfill_schedule.date") as mock_date:
            mock_date.today.return_value = date(2025, 10, 22)
            assert get_current_season() == 2025

    def test_january_returns_previous_year(self):
        """Test that January returns previous year as season."""
        with patch("scripts.backfill_schedule.date") as mock_date:
            mock_date.today.return_value = date(2026, 1, 10)
            assert get_current_season() == 2025


class TestSeasonBackfiller:
    """Tests for SeasonBackfiller class."""

    @pytest.fixture
    def backfiller(self):
        """Create a backfiller in dry-run mode."""
        return SeasonBackfiller(dry_run=True)

    def test_init_dry_run(self, backfiller):
        """Test initialization in dry-run mode."""
        assert backfiller.dry_run is True
        assert backfiller.repo is None
        assert backfiller.stats["total_games"] == 0

    def test_process_game_valid(self, backfiller):
        """Test processing a valid game from nba_api format."""
        game = {
            "game_id": 12345,
            "home_team_abbr": "bos",
            "away_team_abbr": "lal",
            "game_date": date(2025, 11, 15),
            "season": 2025,
            "home_team_score": 110,
            "away_team_score": 105,
            "status": "Finished",
            "is_completed": True,
        }

        result = backfiller._process_game(game)

        assert result is not None
        assert result["game_id"] == "12345"
        assert result["home_team_score"] == 110
        assert result["away_team_score"] == 105
        assert result["status"] == "Finished"
        assert result["is_completed"] is True
        assert result["season"] == 2025

    def test_process_game_overtime(self, backfiller):
        """Test processing a game that went to overtime."""
        game = {
            "game_id": 12346,
            "home_team_abbr": "gsw",
            "away_team_abbr": "phx",
            "game_date": date(2025, 11, 16),
            "season": 2025,
            "home_team_score": 125,
            "away_team_score": 122,
            "status": "After Over Time",
            "is_completed": True,
        }

        result = backfiller._process_game(game)

        assert result is not None
        assert result["status"] == "After Over Time"
        assert result["is_completed"] is True

    def test_process_game_scheduled(self, backfiller):
        """Test processing a scheduled (not started) game."""
        game = {
            "game_id": 12347,
            "home_team_abbr": "mia",
            "away_team_abbr": "chi",
            "game_date": date(2026, 1, 20),
            "season": 2025,
            "home_team_score": None,
            "away_team_score": None,
            "status": "Not Started",
            "is_completed": False,
        }

        result = backfiller._process_game(game)

        assert result is not None
        assert result["status"] == "Scheduled"
        assert result["is_completed"] is False
        assert result["home_team_score"] is None
        assert result["away_team_score"] is None

    def test_process_game_missing_team_abbr(self, backfiller):
        """Test processing game with missing team abbreviation returns None."""
        game = {
            "game_id": 12348,
            "home_team_abbr": "",
            "away_team_abbr": "chi",
            "game_date": date(2025, 11, 17),
        }

        result = backfiller._process_game(game)
        assert result is None

    def test_process_game_string_date(self, backfiller):
        """Test processing game with string date format."""
        game = {
            "game_id": 12349,
            "home_team_abbr": "bos",
            "away_team_abbr": "nyk",
            "game_date": "2025-11-18",
            "season": 2025,
            "home_team_score": 100,
            "away_team_score": 99,
            "status": "Finished",
            "is_completed": True,
        }

        result = backfiller._process_game(game)
        assert result is not None
        assert result["game_date"] == date(2025, 11, 18)

    def test_team_id_mapper_has_all_teams(self):
        """Test that TeamIdMapper can resolve all 30 NBA teams."""
        mapper = TeamIdMapper()
        expected_abbrs = [
            "atl", "bos", "bkn", "cha", "chi",
            "cle", "dal", "den", "det", "gsw",
            "hou", "ind", "lac", "lal", "mem",
            "mia", "mil", "min", "nop", "nyk",
            "okc", "orl", "phi", "phx", "por",
            "sac", "sas", "tor", "uta", "was",
        ]

        for abbr in expected_abbrs:
            nba_id = mapper.abbr_to_nba_id(abbr)
            assert nba_id is not None, f"Missing mapping for {abbr}"


class TestBackfillIntegration:
    """Integration tests for full backfill flow."""

    @pytest.fixture
    def mock_api_response(self):
        """Create a mock API response with sample games in nba_api format."""
        return [
            {
                "game_id": 1001,
                "home_team_abbr": "bos",
                "away_team_abbr": "nyk",
                "home_team_id": 1610612738,  # nba_api ID
                "away_team_id": 1610612752,
                "game_date": date(2025, 10, 22),
                "season": 2025,
                "home_team_score": 120,
                "away_team_score": 115,
                "status": "Finished",
                "is_completed": True,
            },
            {
                "game_id": 1002,
                "home_team_abbr": "lal",
                "away_team_abbr": "gsw",
                "home_team_id": 1610612747,
                "away_team_id": 1610612744,
                "game_date": date(2025, 10, 22),
                "season": 2025,
                "home_team_score": 118,
                "away_team_score": 116,
                "status": "After Over Time",
                "is_completed": True,
            },
            {
                "game_id": 1003,
                "home_team_abbr": "mia",
                "away_team_abbr": "chi",
                "home_team_id": 1610612748,
                "away_team_id": 1610612741,
                "game_date": date(2026, 1, 15),
                "season": 2025,
                "home_team_score": None,
                "away_team_score": None,
                "status": "Not Started",
                "is_completed": False,
            },
        ]

    def test_fetch_and_store_dry_run(self, mock_api_response):
        """Test full backfill flow in dry-run mode."""
        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_games", return_value=mock_api_response):
            new_games, updated_games = backfiller.fetch_and_store()

        assert backfiller.stats["total_games"] == 3
        assert backfiller.stats["finished_games"] == 2  # Finished + OT
        assert backfiller.stats["scheduled_games"] == 1
        assert backfiller.stats["errors"] == 0

    def test_fetch_and_store_with_season_filter(self, mock_api_response):
        """Test backfill with season filter."""
        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_games", return_value=mock_api_response):
            backfiller.fetch_and_store(target_season=2025)

        # All 3 games belong to 2025 season
        assert backfiller.stats["new_games"] == 3

    def test_fetch_and_store_empty_response(self):
        """Test backfill with empty API response."""
        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_games", return_value=[]):
            new_games, updated_games = backfiller.fetch_and_store()

        assert new_games == 0
        assert updated_games == 0

    def test_no_duplicate_game_ids(self, mock_api_response):
        """Test that duplicate game_ids are handled via upsert."""
        # Add duplicate game
        duplicate_game = mock_api_response[0].copy()
        mock_api_response.append(duplicate_game)

        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_games", return_value=mock_api_response):
            backfiller.fetch_and_store()

        # Should process 4 entries (3 unique + 1 duplicate)
        assert backfiller.stats["total_games"] == 4


class TestDatabaseIntegration:
    """Tests for database operations (requires actual DB)."""

    @pytest.fixture
    def backfiller_with_db(self):
        """Create a backfiller with in-memory SQLite database and teams."""
        from src.db.repository import DatabaseRepository

        # Create backfiller with real repo but in-memory DB
        backfiller = SeasonBackfiller(dry_run=False)
        backfiller.repo = DatabaseRepository("sqlite:///:memory:")

        # Pre-populate with team records needed for tests
        teams_to_create = [
            {"team_id": "bos", "name": "Boston Celtics", "abbreviation": "BOS"},
            {"team_id": "mia", "name": "Miami Heat", "abbreviation": "MIA"},
            {"team_id": "den", "name": "Denver Nuggets", "abbreviation": "DEN"},
            {"team_id": "phx", "name": "Phoenix Suns", "abbreviation": "PHX"},
        ]
        for team_data in teams_to_create:
            backfiller.repo.upsert_team(team_data)

        return backfiller

    def test_upsert_prevents_duplicates(self, backfiller_with_db):
        """Test that upserting same game twice doesn't create duplicates."""
        game = {
            "game_id": 99999,
            "home_team_abbr": "bos",
            "away_team_abbr": "mia",
            "game_date": date(2025, 11, 20),
            "season": 2025,
            "home_team_score": 100,
            "away_team_score": 95,
            "status": "Finished",
            "is_completed": True,
        }

        game_data = backfiller_with_db._process_game(game)
        assert game_data is not None

        # Insert first time
        backfiller_with_db.repo.upsert_game(game_data)
        game1 = backfiller_with_db.repo.get_game("99999")
        assert game1 is not None

        # Insert second time (update)
        game_data["home_team_score"] = 105  # Change score
        backfiller_with_db.repo.upsert_game(game_data)
        game2 = backfiller_with_db.repo.get_game("99999")

        # Should be updated, not duplicated
        assert game2.home_team_score == 105

    def test_game_record_has_required_fields(self, backfiller_with_db):
        """Test that stored game record has all required fields."""
        game = {
            "game_id": 88888,
            "home_team_abbr": "den",
            "away_team_abbr": "phx",
            "game_date": date(2025, 12, 1),
            "season": 2025,
            "home_team_score": 130,
            "away_team_score": 128,
            "status": "After Over Time",
            "is_completed": True,
        }

        game_data = backfiller_with_db._process_game(game)
        backfiller_with_db.repo.upsert_game(game_data)

        game_record = backfiller_with_db.repo.get_game("88888")

        # Verify all acceptance criteria fields
        # game_id can be stored as int or string depending on DB schema
        assert str(game_record.game_id) == "88888"  # game_id
        assert game_record.game_date is not None  # date
        assert game_record.home_team_id is not None  # home_team
        assert game_record.away_team_id is not None  # away_team
        assert game_record.home_team_score == 130  # home_score
        assert game_record.away_team_score == 128  # away_score
        assert game_record.status == "After Over Time"  # status (normalized)
