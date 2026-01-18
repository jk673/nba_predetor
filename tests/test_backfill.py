"""
Unit tests for the backfill_schedule script.

Tests cover:
1. Status normalization
2. Game completion detection
3. Score parsing
4. Season calculation from date
5. Match parsing
6. Database upsert (no duplicates)
7. Full backfill flow with mocked API
"""

from datetime import datetime
from unittest.mock import patch

import pytest

from scripts.backfill_schedule import (
    TEAM_NAME_TO_ABBR,
    SeasonBackfiller,
    get_season_from_date,
    is_game_completed,
    normalize_status,
    parse_score,
)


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


class TestParseScore:
    """Tests for score parsing."""

    def test_valid_score(self):
        """Test parsing valid integer scores."""
        assert parse_score("110") == 110
        assert parse_score("98") == 98
        assert parse_score("0") == 0

    def test_none_score(self):
        """Test None score returns None."""
        assert parse_score(None) is None

    def test_empty_score(self):
        """Test empty string returns None."""
        assert parse_score("") is None

    def test_dash_score(self):
        """Test dash placeholder returns None."""
        assert parse_score("-") is None

    def test_invalid_score(self):
        """Test invalid string returns None."""
        assert parse_score("abc") is None
        assert parse_score("N/A") is None


class TestGetSeasonFromDate:
    """Tests for season calculation from game date."""

    def test_october_game(self):
        """Test game in October belongs to current year season."""
        date = datetime(2025, 10, 22)
        assert get_season_from_date(date) == 2025

    def test_november_game(self):
        """Test game in November belongs to current year season."""
        date = datetime(2025, 11, 15)
        assert get_season_from_date(date) == 2025

    def test_december_game(self):
        """Test game in December belongs to current year season."""
        date = datetime(2025, 12, 25)
        assert get_season_from_date(date) == 2025

    def test_january_game(self):
        """Test game in January belongs to previous year season."""
        date = datetime(2026, 1, 10)
        assert get_season_from_date(date) == 2025

    def test_april_game(self):
        """Test game in April (playoffs) belongs to previous year season."""
        date = datetime(2026, 4, 20)
        assert get_season_from_date(date) == 2025

    def test_june_game(self):
        """Test game in June (finals) belongs to previous year season."""
        date = datetime(2026, 6, 15)
        assert get_season_from_date(date) == 2025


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

    def test_parse_match_valid(self, backfiller):
        """Test parsing a valid match."""
        match = {
            "match_id": "12345",
            "date": "2025-11-15",
            "time": "19:30",
            "status": "Finished",
            "home": {
                "id": "1",
                "name": "Boston Celtics",
                "totalscore": "110",
            },
            "away": {
                "id": "2",
                "name": "Los Angeles Lakers",
                "totalscore": "105",
            },
        }

        result = backfiller._parse_match(match)

        assert result is not None
        assert result["game_id"] == 12345
        assert result["home_team_score"] == 110
        assert result["away_team_score"] == 105
        assert result["status"] == "Finished"
        assert result["is_completed"] is True
        assert result["season"] == 2025

    def test_parse_match_overtime(self, backfiller):
        """Test parsing a match that went to overtime."""
        match = {
            "match_id": "12346",
            "date": "2025-11-16",
            "time": "20:00",
            "status": "After Over Time",
            "home": {
                "id": "3",
                "name": "Golden State Warriors",
                "totalscore": "125",
            },
            "away": {
                "id": "4",
                "name": "Phoenix Suns",
                "totalscore": "122",
            },
        }

        result = backfiller._parse_match(match)

        assert result is not None
        assert result["status"] == "After Over Time"
        assert result["is_completed"] is True

    def test_parse_match_scheduled(self, backfiller):
        """Test parsing a scheduled (not started) match."""
        match = {
            "match_id": "12347",
            "date": "2026-01-20",
            "time": "19:00",
            "status": "Not Started",
            "home": {
                "id": "5",
                "name": "Miami Heat",
                "totalscore": "",
            },
            "away": {
                "id": "6",
                "name": "Chicago Bulls",
                "totalscore": "",
            },
        }

        result = backfiller._parse_match(match)

        assert result is not None
        assert result["status"] == "Scheduled"
        assert result["is_completed"] is False
        assert result["home_team_score"] is None
        assert result["away_team_score"] is None
        assert result["season"] == 2025  # Jan 2026 belongs to 2025 season

    def test_parse_match_missing_teams(self, backfiller):
        """Test parsing match with missing team names returns None."""
        match = {
            "match_id": "12348",
            "date": "2025-11-17",
            "home": {},
            "away": {"name": "Some Team"},
        }

        result = backfiller._parse_match(match)
        assert result is None

    def test_parse_match_invalid_date(self, backfiller):
        """Test parsing match with invalid date returns None."""
        match = {
            "match_id": "12349",
            "date": "invalid-date",
            "home": {"name": "Team A", "totalscore": "100"},
            "away": {"name": "Team B", "totalscore": "99"},
        }

        result = backfiller._parse_match(match)
        assert result is None

    def test_parse_match_generates_id_from_hash(self, backfiller):
        """Test that match without match_id generates consistent ID."""
        match = {
            "date": "2025-11-18",
            "time": "19:00",
            "status": "Finished",
            "home": {"name": "Team X", "totalscore": "100"},
            "away": {"name": "Team Y", "totalscore": "99"},
        }

        result1 = backfiller._parse_match(match)
        result2 = backfiller._parse_match(match)

        assert result1 is not None
        assert result2 is not None
        assert result1["game_id"] == result2["game_id"]  # Same hash

    def test_team_name_mapping_exists(self):
        """Test that all 30 NBA teams have abbreviation mappings."""
        expected_teams = [
            "Atlanta Hawks",
            "Boston Celtics",
            "Brooklyn Nets",
            "Charlotte Hornets",
            "Chicago Bulls",
            "Cleveland Cavaliers",
            "Dallas Mavericks",
            "Denver Nuggets",
            "Detroit Pistons",
            "Golden State Warriors",
            "Houston Rockets",
            "Indiana Pacers",
            "LA Clippers",
            "Los Angeles Lakers",
            "Memphis Grizzlies",
            "Miami Heat",
            "Milwaukee Bucks",
            "Minnesota Timberwolves",
            "New Orleans Pelicans",
            "New York Knicks",
            "Oklahoma City Thunder",
            "Orlando Magic",
            "Philadelphia 76ers",
            "Phoenix Suns",
            "Portland Trail Blazers",
            "San Antonio Spurs",
            "Sacramento Kings",
            "Toronto Raptors",
            "Utah Jazz",
            "Washington Wizards",
        ]

        for team in expected_teams:
            assert team in TEAM_NAME_TO_ABBR, f"Missing mapping for {team}"


class TestBackfillIntegration:
    """Integration tests for full backfill flow."""

    @pytest.fixture
    def mock_api_response(self):
        """Create a mock API response with sample games."""
        return {
            "scores": {
                "tournament": {
                    "match": [
                        {
                            "match_id": "1001",
                            "date": "2025-10-22",
                            "time": "19:30",
                            "status": "Finished",
                            "home": {
                                "id": "1",
                                "name": "Boston Celtics",
                                "totalscore": "120",
                            },
                            "away": {
                                "id": "2",
                                "name": "New York Knicks",
                                "totalscore": "115",
                            },
                        },
                        {
                            "match_id": "1002",
                            "date": "2025-10-22",
                            "time": "22:00",
                            "status": "After Over Time",
                            "home": {
                                "id": "3",
                                "name": "Los Angeles Lakers",
                                "totalscore": "118",
                            },
                            "away": {
                                "id": "4",
                                "name": "Golden State Warriors",
                                "totalscore": "116",
                            },
                        },
                        {
                            "match_id": "1003",
                            "date": "2026-01-15",
                            "time": "19:00",
                            "status": "Not Started",
                            "home": {
                                "id": "5",
                                "name": "Miami Heat",
                                "totalscore": "",
                            },
                            "away": {
                                "id": "6",
                                "name": "Chicago Bulls",
                                "totalscore": "",
                            },
                        },
                    ]
                }
            }
        }

    def test_fetch_and_store_dry_run(self, mock_api_response):
        """Test full backfill flow in dry-run mode."""
        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_schedule", return_value=mock_api_response):
            new_games, updated_games = backfiller.fetch_and_store()

        assert backfiller.stats["total_games"] == 3
        assert backfiller.stats["finished_games"] == 2  # Finished + OT
        assert backfiller.stats["scheduled_games"] == 1
        assert backfiller.stats["errors"] == 0

    def test_fetch_and_store_with_season_filter(self, mock_api_response):
        """Test backfill with season filter."""
        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_schedule", return_value=mock_api_response):
            backfiller.fetch_and_store(target_season=2025)

        # All 3 games belong to 2025 season (Oct 2025 and Jan 2026)
        assert backfiller.stats["new_games"] == 3

    def test_fetch_and_store_empty_response(self):
        """Test backfill with empty API response."""
        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_schedule", return_value={}):
            new_games, updated_games = backfiller.fetch_and_store()

        assert new_games == 0
        assert updated_games == 0

    def test_no_duplicate_game_ids(self, mock_api_response):
        """Test that duplicate match_ids are handled via upsert."""
        # Add duplicate match
        duplicate_match = mock_api_response["scores"]["tournament"]["match"][0].copy()
        mock_api_response["scores"]["tournament"]["match"].append(duplicate_match)

        backfiller = SeasonBackfiller(dry_run=True)

        with patch.object(backfiller.client, "get_season_schedule", return_value=mock_api_response):
            backfiller.fetch_and_store()

        # Should process 4 matches (3 unique + 1 duplicate)
        assert backfiller.stats["total_games"] == 4


class TestDatabaseIntegration:
    """Tests for database operations (requires actual DB)."""

    @pytest.fixture
    def backfiller_with_db(self):
        """Create a backfiller with in-memory SQLite database."""
        from src.db.repository import DatabaseRepository

        # Create backfiller with real repo but in-memory DB
        backfiller = SeasonBackfiller(dry_run=False)
        backfiller.repo = DatabaseRepository("sqlite:///:memory:")
        return backfiller

    def test_upsert_prevents_duplicates(self, backfiller_with_db):
        """Test that upserting same game twice doesn't create duplicates."""
        match = {
            "match_id": "99999",
            "date": "2025-11-20",
            "time": "19:00",
            "status": "Finished",
            "home": {"id": "1", "name": "Boston Celtics", "totalscore": "100"},
            "away": {"id": "2", "name": "Miami Heat", "totalscore": "95"},
        }

        game_data = backfiller_with_db._parse_match(match)
        assert game_data is not None

        # Insert first time
        backfiller_with_db.repo.upsert_game(game_data)
        game1 = backfiller_with_db.repo.get_game(99999)
        assert game1 is not None

        # Insert second time (update)
        game_data["home_team_score"] = 105  # Change score
        backfiller_with_db.repo.upsert_game(game_data)
        game2 = backfiller_with_db.repo.get_game(99999)

        # Should be updated, not duplicated
        assert game2.home_team_score == 105

    def test_game_record_has_required_fields(self, backfiller_with_db):
        """Test that stored game record has all required fields."""
        match = {
            "match_id": "88888",
            "date": "2025-12-01",
            "time": "20:00",
            "status": "After Over Time",
            "home": {"id": "10", "name": "Denver Nuggets", "totalscore": "130"},
            "away": {"id": "11", "name": "Phoenix Suns", "totalscore": "128"},
        }

        game_data = backfiller_with_db._parse_match(match)
        backfiller_with_db.repo.upsert_game(game_data)

        game = backfiller_with_db.repo.get_game(88888)

        # Verify all acceptance criteria fields
        assert game.game_id == 88888  # match_id
        assert game.game_date is not None  # date
        assert game.home_team_id is not None  # home_team
        assert game.away_team_id is not None  # away_team
        assert game.home_team_score == 130  # home_score
        assert game.away_team_score == 128  # away_score
        assert game.status == "After Over Time"  # status (normalized)
