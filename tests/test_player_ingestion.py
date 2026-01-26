"""
Unit tests for player roster ingestion.

Acceptance Criteria Tests:
- [T1] Ingest ~450 players without duplicates by player_id
- [T2] Store player_id, name, position, age, salary (nullable)
- [T3] Team change policy: KEEP HISTORY with effective_from/effective_to
- [T4] Rate limit: ~10 team calls/hour, configurable interval
"""

from datetime import datetime
from unittest.mock import Mock, patch

import pytest

from scripts.ingest.players import (
    IngestionStats,
    PlayerRosterIngester,
    TeamIngestionStats,
    generate_mock_roster,
    parse_player_data,
)
from src.db.repository import DatabaseRepository
from src.nba_api_client import NbaApiClient
from src.statpal.client import StatPalClient
from src.teams import (
    get_team_abbreviations,
    get_team_name,
    is_valid_team_abbr,
)
from src.utils.rate_limiter import RateLimiter


class TestTeamAbbreviations:
    """Tests for team abbreviations list (single source of truth)."""

    def test_team_abbr_list_has_30_unique_items(self):
        """[Requirement] Team list must have exactly 30 unique abbreviations."""
        teams = get_team_abbreviations()

        assert len(teams) == 30, f"Expected 30 teams, got {len(teams)}"
        assert len(set(teams)) == 30, "Team abbreviations must be unique"

    def test_all_teams_are_lowercase(self):
        """All team abbreviations should be lowercase."""
        teams = get_team_abbreviations()

        for team in teams:
            assert team == team.lower(), f"Team '{team}' should be lowercase"

    def test_is_valid_team_abbr(self):
        """Test validation of team abbreviations."""
        assert is_valid_team_abbr("bos") is True
        assert is_valid_team_abbr("BOS") is True  # Case insensitive
        assert is_valid_team_abbr("lal") is True
        assert is_valid_team_abbr("invalid") is False
        assert is_valid_team_abbr("xyz") is False

    def test_get_team_name(self):
        """Test team name lookup."""
        assert get_team_name("bos") == "Boston Celtics"
        assert get_team_name("lal") == "Los Angeles Lakers"
        assert get_team_name("unknown") == "UNKNOWN"  # Fallback

    def test_team_list_is_immutable_copy(self):
        """Test that get_team_abbreviations returns a copy."""
        teams1 = get_team_abbreviations()
        teams2 = get_team_abbreviations()

        teams1.append("test")
        assert len(teams2) == 30  # Should not be affected


class TestPlayerDataParsing:
    """Tests for player data parsing (T2: field storage)."""

    def test_parse_player_basic_fields(self):
        """Test parsing basic player fields."""
        raw = {
            "id": 123,
            "full_name": "LeBron James",
            "position": "SF",
            "age": 39,
            "salary": 47000000,
        }

        result = parse_player_data(raw)

        assert result is not None
        assert result["player_id"] == 123
        assert result["name"] == "LeBron James"
        assert result["position"] == "SF"
        assert result["age"] == 39
        assert result["salary"] == 47000000

    def test_parse_player_alternate_id_field(self):
        """Test parsing with player_id instead of id."""
        raw = {
            "player_id": 456,
            "full_name": "Stephen Curry",
        }

        result = parse_player_data(raw)

        assert result is not None
        assert result["player_id"] == 456

    def test_parse_player_split_name(self):
        """Test parsing with first_name + last_name."""
        raw = {
            "id": 789,
            "first_name": "Kevin",
            "last_name": "Durant",
        }

        result = parse_player_data(raw)

        assert result is not None
        assert result["name"] == "Kevin Durant"

    def test_salary_nullable_and_parsing_is_tolerant(self):
        """[T2] Salary can be null and parsing handles various formats."""
        # Null salary
        raw_null = {"id": 1, "full_name": "Player A", "salary": None}
        result = parse_player_data(raw_null)
        assert result["salary"] is None

        # Missing salary
        raw_missing = {"id": 2, "full_name": "Player B"}
        result = parse_player_data(raw_missing)
        assert result["salary"] is None

        # String salary with formatting
        raw_string = {"id": 3, "full_name": "Player C", "salary": "$10,000,000"}
        result = parse_player_data(raw_string)
        assert result["salary"] == 10000000

        # Float salary
        raw_float = {"id": 4, "full_name": "Player D", "salary": 5000000.50}
        result = parse_player_data(raw_float)
        assert result["salary"] == 5000000

    def test_parse_missing_required_fields(self):
        """Test that missing required fields return None."""
        # Missing id
        raw_no_id = {"full_name": "Test Player"}
        assert parse_player_data(raw_no_id) is None

        # Missing name
        raw_no_name = {"id": 100}
        assert parse_player_data(raw_no_name) is None

    def test_parse_invalid_id(self):
        """Test handling of invalid id values."""
        raw = {"id": "invalid", "full_name": "Test"}
        assert parse_player_data(raw) is None


class TestIngestionNoDuplicates:
    """Tests for T1: Ingest players without duplicates."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_ingest_stores_players_fields_and_no_duplicates(self, repo):
        """
        [T1] Mock API returns 2 teams with players.
        One duplicate player_id across calls should not create duplicate player row.
        """
        season = 2025

        # Player 1 appears on both teams (trade scenario handled)
        player1 = {
            "player_id": 100,
            "name": "Traded Player",
            "position": "PG",
            "age": 25,
            "salary": 5000000,
        }
        player2 = {
            "player_id": 101,
            "name": "Team A Player",
            "position": "SG",
            "age": 27,
            "salary": 8000000,
        }
        player3 = {
            "player_id": 102,
            "name": "Team B Player",
            "position": "SF",
            "age": 24,
            "salary": 3000000,
        }

        # Ingest from Team A (player 1 and 2)
        repo.upsert_player_roster(player1, "bos", season)
        repo.upsert_player_roster(player2, "bos", season)

        # Ingest from Team B (player 1 again, and player 3)
        # This simulates either a trade or duplicate data
        repo.upsert_player_roster(player1, "lal", season)
        repo.upsert_player_roster(player3, "lal", season)

        # Verify no duplicate players
        assert repo.count_players() == 3  # Only 3 unique players

        # Verify player 1 exists once but has team history
        player = repo.get_player_by_id(100)
        assert player is not None
        assert player.name == "Traded Player"

    def test_mock_roster_generates_expected_data(self):
        """Test that mock roster generates valid data."""
        roster = generate_mock_roster("bos")

        assert "players" in roster
        assert len(roster["players"]) == 15

        for player in roster["players"]:
            assert "id" in player
            assert "full_name" in player
            assert "position" in player


class TestTeamChangeHistory:
    """Tests for T3: Team change creates history and closes previous."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_team_change_creates_history_and_closes_previous(self, repo):
        """
        [T3] Test team change policy:
        - First run: player P on BOS -> open record
        - Second run later: same player P on LAL -> BOS record effective_to set, new LAL record opened
        """
        season = 2025
        player_id = 999
        player_data = {"player_id": player_id, "name": "Trade Target", "position": "PF", "age": 28}

        # First ingestion: player on BOS
        first_time = datetime(2025, 1, 15, 12, 0, 0)
        repo.upsert_player_roster(player_data, "bos", season, effective_date=first_time)

        # Verify BOS assignment exists and is open
        history = repo.get_player_team_history(player_id, season)
        assert len(history) == 1
        assert history[0].team_abbr == "bos"
        assert history[0].effective_to is None  # Open record

        # Second ingestion: player traded to LAL
        second_time = datetime(2025, 2, 1, 15, 0, 0)
        repo.upsert_player_roster(player_data, "lal", season, effective_date=second_time)

        # Verify history after trade
        history = repo.get_player_team_history(player_id, season)
        assert len(history) == 2, "Should have 2 history records after trade"

        # BOS record should be closed
        bos_record = [h for h in history if h.team_abbr == "bos"][0]
        assert bos_record.effective_to is not None, "BOS record should be closed"

        # LAL record should be open
        lal_record = [h for h in history if h.team_abbr == "lal"][0]
        assert lal_record.effective_to is None, "LAL record should be open (current)"

        # Current team should be LAL
        current = repo.get_player_current_team(player_id, season)
        assert current is not None
        assert current.team_abbr == "lal"

    def test_same_team_no_duplicate_history(self, repo):
        """Test that ingesting same player+team doesn't create duplicate history."""
        season = 2025
        player_data = {"player_id": 888, "name": "Loyal Player", "position": "C"}

        # Ingest same player twice for same team
        repo.upsert_player_roster(player_data, "bos", season)
        _, action1 = repo.upsert_player_roster(player_data, "bos", season)

        # Should only have 1 history record
        history = repo.get_player_team_history(888, season)
        assert len(history) == 1

        # Second call should return "no_change" or similar
        assert action1 in ("no_change", "updated")

    def test_get_team_roster_by_abbr(self, repo):
        """Test getting current roster by team abbreviation."""
        season = 2025

        # Add players to BOS
        repo.upsert_player_roster({"player_id": 1, "name": "Player 1"}, "bos", season)
        repo.upsert_player_roster({"player_id": 2, "name": "Player 2"}, "bos", season)
        repo.upsert_player_roster({"player_id": 3, "name": "Player 3"}, "lal", season)

        # Get BOS roster
        bos_roster = repo.get_team_roster_by_abbr("bos", season)
        assert len(bos_roster) == 2

        # player_id is now stored as string
        player_ids = {p.player_id for p in bos_roster}
        assert player_ids == {"1", "2"}


class TestRateLimiter:
    """Tests for T4: Rate limiting."""

    def test_rate_limiter_no_wait_on_first_call(self):
        """First call should not wait."""
        mock_sleep = Mock()
        limiter = RateLimiter(interval_seconds=60, sleep_func=mock_sleep)

        wait_time = limiter.wait()

        assert wait_time == 0
        mock_sleep.assert_not_called()

    def test_rate_limiter_calls_sleep_between_teams(self):
        """
        [T4] Test that rate limiter calls sleep expected number of times
        when interval_seconds > 0.
        """
        mock_sleep = Mock()
        interval = 10.0
        limiter = RateLimiter(interval_seconds=interval, sleep_func=mock_sleep)

        # Simulate 3 API calls
        limiter.wait()  # First call - no wait
        limiter.wait()  # Second call - should wait
        limiter.wait()  # Third call - should wait

        # Sleep should be called twice (before 2nd and 3rd calls)
        assert mock_sleep.call_count == 2

    def test_rate_limiter_zero_interval_no_sleep(self):
        """With interval_seconds=0, no sleep should occur."""
        mock_sleep = Mock()
        limiter = RateLimiter(interval_seconds=0, sleep_func=mock_sleep)

        for _ in range(5):
            limiter.wait()

        # No sleep calls when interval is 0
        mock_sleep.assert_not_called()

    def test_rate_limiter_call_count(self):
        """Test call count tracking."""
        mock_sleep = Mock()
        limiter = RateLimiter(interval_seconds=0, sleep_func=mock_sleep)

        assert limiter.call_count == 0

        limiter.wait()
        assert limiter.call_count == 1

        limiter.wait()
        limiter.wait()
        assert limiter.call_count == 3

    def test_rate_limiter_estimated_time(self):
        """Test estimated total time calculation."""
        limiter = RateLimiter(interval_seconds=360)

        # 30 teams = 29 waits * 360 seconds
        assert limiter.estimated_total_time(30) == 29 * 360
        assert limiter.estimated_total_time(1) == 0
        assert limiter.estimated_total_time(0) == 0


class TestIngesterIntegration:
    """Integration tests for PlayerRosterIngester."""

    @pytest.fixture
    def mock_client(self):
        """Create mock StatPal client."""
        with patch("scripts.ingest.players.StatPalClient") as mock:
            yield mock.return_value

    def test_ingester_with_mock_data(self):
        """Test ingester with mock data mode."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,  # Fast mode
            use_mock=True,
        )

        # Limit to 2 teams for faster test
        with patch.object(ingester, "_fetch_roster") as mock_fetch:
            mock_fetch.side_effect = [
                [{"id": 1, "full_name": "Player 1", "position": "PG"}],
                [{"id": 2, "full_name": "Player 2", "position": "SG"}],
            ]

            # Patch get_team_abbreviations to return only 2 teams
            with patch(
                "scripts.ingest.players.get_team_abbreviations", return_value=["bos", "lal"]
            ):
                stats = ingester.ingest_all()

        assert stats.total_teams == 2
        assert stats.total_players_fetched == 2

    def test_ingester_stats_tracking(self):
        """Test that ingester properly tracks statistics."""
        stats = IngestionStats()

        team_stats1 = TeamIngestionStats(
            team_abbr="bos",
            players_fetched=15,
            players_inserted=10,
            players_updated=5,
            history_changed=1,
        )
        team_stats2 = TeamIngestionStats(
            team_abbr="lal",
            players_fetched=14,
            players_inserted=8,
            players_updated=6,
            history_changed=0,
        )

        stats.add_team_stats(team_stats1)
        stats.add_team_stats(team_stats2)

        assert stats.total_teams == 2
        assert stats.total_players_fetched == 29
        assert stats.total_players_inserted == 18
        assert stats.total_players_updated == 11
        assert stats.total_history_changed == 1

    def test_full_mock_ingestion(self):
        """Test full ingestion with mock data and real database."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=True,
        )
        ingester.repo = repo

        # Run with just 3 teams for speed
        with patch(
            "scripts.ingest.players.get_team_abbreviations", return_value=["bos", "lal", "gs"]
        ):
            stats = ingester.ingest_all()

        assert stats.total_teams == 3
        assert stats.total_players_fetched == 45  # 3 teams * 15 players
        assert stats.total_errors == 0

        # Verify database
        total_players = repo.count_players()
        assert total_players == 45


class TestPlayerRecordSchema:
    """Tests for player record schema fields."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_player_record_has_required_fields(self, repo):
        """[T2] Test that player record stores all required fields."""
        player_data = {
            "player_id": 12345,
            "name": "Test Player",
            "position": "PG",
            "age": 25,
            "salary": 10000000,
        }

        repo.upsert_player_roster(player_data, "bos", 2025)

        player = repo.get_player_by_id(12345)

        # player_id is now stored as string
        assert player.player_id == "12345"
        assert player.name == "Test Player"
        assert player.position == "PG"
        assert player.age == 25
        assert player.salary == 10000000

    def test_player_record_salary_nullable(self, repo):
        """[T2] Test that salary can be null."""
        player_data = {
            "player_id": 99999,
            "name": "Rookie Player",
            "position": "SF",
            "age": 19,
            "salary": None,
        }

        repo.upsert_player_roster(player_data, "bos", 2025)

        player = repo.get_player_by_id(99999)
        assert player.salary is None


class TestApiResponseParsing:
    """Tests for API response structure parsing: team.player[]."""

    def test_fetch_roster_parses_team_player_structure(self):
        """Test that _fetch_roster correctly parses team.player[] structure."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Simulated actual StatPal API response structure
        team_player_response = {
            "team": {
                "player": [
                    {
                        "id": 100,
                        "full_name": "LeBron James",
                        "position": "SF",
                        "age": 39,
                    },
                    {
                        "id": 101,
                        "full_name": "Anthony Davis",
                        "position": "PF/C",
                        "age": 31,
                    },
                    {
                        "id": 102,
                        "full_name": "D'Angelo Russell",
                        "position": "PG",
                        "age": 28,
                    },
                ]
            }
        }

        with patch.object(ingester.client, "get_roster_by_abbr", return_value=team_player_response):
            players = ingester._fetch_roster("lal")

        assert len(players) == 3
        assert players[0]["full_name"] == "LeBron James"
        assert players[1]["full_name"] == "Anthony Davis"
        assert players[2]["full_name"] == "D'Angelo Russell"

    def test_fetch_roster_falls_back_to_players_key(self):
        """Test backward compatibility with 'players' key."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Old format with 'players' key
        fallback_response = {
            "players": [
                {"id": 200, "full_name": "Player 1", "position": "PG"},
                {"id": 201, "full_name": "Player 2", "position": "SG"},
            ]
        }

        with patch.object(ingester.client, "get_roster_by_abbr", return_value=fallback_response):
            players = ingester._fetch_roster("bos")

        assert len(players) == 2

    def test_fetch_roster_falls_back_to_roster_key(self):
        """Test backward compatibility with 'roster' key."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Old format with 'roster' key
        fallback_response = {
            "roster": [
                {"id": 300, "full_name": "Player 3", "position": "SF"},
            ]
        }

        with patch.object(ingester.client, "get_roster_by_abbr", return_value=fallback_response):
            players = ingester._fetch_roster("gs")

        assert len(players) == 1

    def test_fetch_roster_team_player_takes_priority(self):
        """Test that team.player[] structure takes priority over fallback keys."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Response with both structures - team.player[] should win
        mixed_response = {
            "team": {
                "player": [
                    {"id": 400, "full_name": "Primary Player", "position": "C"},
                ]
            },
            "players": [
                {"id": 401, "full_name": "Fallback Player", "position": "PG"},
                {"id": 402, "full_name": "Fallback Player 2", "position": "SG"},
            ],
        }

        with patch.object(ingester.client, "get_roster_by_abbr", return_value=mixed_response):
            players = ingester._fetch_roster("chi")

        # Should use team.player[] (1 player) not players (2 players)
        assert len(players) == 1
        assert players[0]["full_name"] == "Primary Player"

    def test_fetch_roster_handles_empty_team_player(self):
        """Test handling of empty team.player[] falls back to other keys."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Empty team.player[] should fall back
        empty_team_response = {
            "team": {
                "player": []
            },
            "players": [
                {"id": 500, "full_name": "Fallback Player", "position": "SF"},
            ],
        }

        with patch.object(ingester.client, "get_roster_by_abbr", return_value=empty_team_response):
            players = ingester._fetch_roster("mia")

        # Should fall back to 'players' key since team.player is empty
        assert len(players) == 1
        assert players[0]["full_name"] == "Fallback Player"


class TestEdgeCases:

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_player_update_same_data(self, repo):
        """Test that updating with same data doesn't cause issues."""
        player_data = {"player_id": 1, "name": "Player 1", "position": "PG"}

        _, action1 = repo.upsert_player_roster(player_data, "bos", 2025)
        _, action2 = repo.upsert_player_roster(player_data, "bos", 2025)

        assert action1 == "inserted"
        assert action2 in ("no_change", "updated")

    def test_multiple_seasons(self, repo):
        """Test player can have history in multiple seasons."""
        player_data = {"player_id": 1, "name": "Player 1"}

        repo.upsert_player_roster(player_data, "bos", 2024)
        repo.upsert_player_roster(player_data, "bos", 2025)

        history_2024 = repo.get_player_team_history(1, 2024)
        history_2025 = repo.get_player_team_history(1, 2025)

        assert len(history_2024) == 1
        assert len(history_2025) == 1

    def test_trade_back_to_original_team(self, repo):
        """Test player traded away and then back to original team."""
        player_data = {"player_id": 1, "name": "Boomerang Player"}
        season = 2025

        # Start on BOS
        repo.upsert_player_roster(player_data, "bos", season)
        # Trade to LAL
        repo.upsert_player_roster(player_data, "lal", season)
        # Trade back to BOS
        repo.upsert_player_roster(player_data, "bos", season)

        history = repo.get_player_team_history(1, season)

        # Should have 3 records: BOS (closed), LAL (closed), BOS (open)
        assert len(history) == 3

        current = repo.get_player_current_team(1, season)
        assert current.team_abbr == "bos"


# =============================================================================
# Tests for nba_api Source
# =============================================================================


def _create_nba_api_mock_roster(team_abbr: str, num_players: int = 15) -> list[dict]:
    """
    Create mock roster data matching nba_api response format.

    Args:
        team_abbr: Team abbreviation
        num_players: Number of players to generate

    Returns:
        List of player dicts matching NbaApiClient.get_team_roster() format
    """
    positions = ["G", "G", "G", "G", "F", "F", "F", "F", "F", "C", "C", "G-F", "F-C", "G", "F"]
    players = []

    # Generate unique player IDs per team by using team abbreviation hash
    team_offset = sum(ord(c) for c in team_abbr) * 100

    for i in range(num_players):
        player_id = team_offset + i
        players.append({
            "player_id": str(player_id),
            "name": f"{team_abbr.upper()} Player {i + 1}",
            "team_abbr": team_abbr.lower(),
            "season": 2025,
            "position": positions[i % len(positions)],
            "age": 22 + (i % 15),
            "jersey_number": i + 1,
            "salary": None,  # nba_api doesn't provide salary
        })

    return players


class TestNbaApiSource:
    """Tests for nba_api data source in PlayerRosterIngester."""

    def test_source_nba_api_creates_correct_client(self):
        """Test that source='nba_api' creates NbaApiClient."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            source="nba_api",
        )

        assert isinstance(ingester.client, NbaApiClient)
        assert ingester.source == "nba_api"

    def test_source_statpal_creates_statpal_client(self):
        """Test that source='statpal' creates StatPalClient."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            source="statpal",
        )

        assert isinstance(ingester.client, StatPalClient)
        assert ingester.source == "statpal"

    def test_source_default_is_statpal(self):
        """Test that default source is 'statpal'."""
        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
        )

        assert isinstance(ingester.client, StatPalClient)
        assert ingester.source == "statpal"

    def test_nba_api_fetches_roster_for_team(self):
        """Test that nba_api fetches roster correctly."""
        mock_roster = _create_nba_api_mock_roster("bos", 15)

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            source="nba_api",
        )

        with patch.object(ingester.client, "get_team_roster", return_value=mock_roster):
            players = ingester._fetch_roster("bos")

        assert len(players) == 15
        assert players[0]["name"] == "BOS Player 1"
        assert players[0]["team_abbr"] == "bos"

    def test_nba_api_roster_stores_in_database(self):
        """Test that nba_api roster data is stored correctly."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_roster = _create_nba_api_mock_roster("bos", 10)

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            source="nba_api",
        )
        ingester.repo = repo

        with patch.object(ingester.client, "get_team_roster", return_value=mock_roster):
            with patch(
                "scripts.ingest.players.get_team_abbreviations", return_value=["bos"]
            ):
                stats = ingester.ingest_all()

        assert stats.total_teams == 1
        assert stats.total_players_fetched == 10
        assert stats.total_errors == 0

        # Verify in database
        roster = repo.get_team_roster_by_abbr("bos", 2025)
        assert len(roster) == 10

    def test_nba_api_salary_always_none(self):
        """Test that nba_api data has salary as None."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_roster = _create_nba_api_mock_roster("bos", 3)

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            source="nba_api",
        )
        ingester.repo = repo

        with patch.object(ingester.client, "get_team_roster", return_value=mock_roster):
            with patch(
                "scripts.ingest.players.get_team_abbreviations", return_value=["bos"]
            ):
                ingester.ingest_all()

        roster = repo.get_team_roster_by_abbr("bos", 2025)
        for player in roster:
            assert player.salary is None

    def test_nba_api_upsert_no_duplicates(self):
        """Test that running twice doesn't create duplicates."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_roster = _create_nba_api_mock_roster("bos", 5)

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            source="nba_api",
        )
        ingester.repo = repo

        # First run
        with patch.object(ingester.client, "get_team_roster", return_value=mock_roster):
            with patch(
                "scripts.ingest.players.get_team_abbreviations", return_value=["bos"]
            ):
                stats1 = ingester.ingest_all()

        assert stats1.total_players_inserted == 5

        # Reset stats for second run
        ingester.stats = IngestionStats()

        # Second run - should not insert new players
        with patch.object(ingester.client, "get_team_roster", return_value=mock_roster):
            with patch(
                "scripts.ingest.players.get_team_abbreviations", return_value=["bos"]
            ):
                stats2 = ingester.ingest_all()

        # No new inserts
        assert stats2.total_players_inserted == 0

        # Total players should still be 5
        total_players = repo.count_players()
        assert total_players == 5

    def test_nba_api_dry_run_mode(self):
        """Test that dry-run mode doesn't write to database."""
        mock_roster = _create_nba_api_mock_roster("bos", 10)

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            source="nba_api",
        )

        with patch.object(ingester.client, "get_team_roster", return_value=mock_roster):
            with patch(
                "scripts.ingest.players.get_team_abbreviations", return_value=["bos"]
            ):
                stats = ingester.ingest_all()

        # Should count as inserted in dry-run mode
        assert stats.total_players_fetched == 10
        assert stats.total_players_inserted == 10
        assert stats.total_errors == 0

        # But repo should be None (no DB operations)
        assert ingester.repo is None

    def test_nba_api_multiple_teams(self):
        """Test fetching rosters for multiple teams."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            source="nba_api",
        )
        ingester.repo = repo

        def mock_get_roster(team_abbr, season=None):
            return _create_nba_api_mock_roster(team_abbr, 10)

        with patch.object(ingester.client, "get_team_roster", side_effect=mock_get_roster):
            with patch(
                "scripts.ingest.players.get_team_abbreviations",
                return_value=["bos", "lal", "gsw"]
            ):
                stats = ingester.ingest_all()

        assert stats.total_teams == 3
        assert stats.total_players_fetched == 30  # 3 teams * 10 players

        # Verify all teams have players
        assert len(repo.get_team_roster_by_abbr("bos", 2025)) == 10
        assert len(repo.get_team_roster_by_abbr("lal", 2025)) == 10
        assert len(repo.get_team_roster_by_abbr("gsw", 2025)) == 10

    def test_nba_api_handles_api_error(self):
        """Test that API errors for one team don't stop other teams."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerRosterIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            source="nba_api",
        )
        ingester.repo = repo

        def mock_get_roster(team_abbr, season=None):
            if team_abbr == "lal":
                raise Exception("API Error")
            return _create_nba_api_mock_roster(team_abbr, 10)

        with patch.object(ingester.client, "get_team_roster", side_effect=mock_get_roster):
            with patch(
                "scripts.ingest.players.get_team_abbreviations",
                return_value=["bos", "lal", "gsw"]
            ):
                stats = ingester.ingest_all()

        # All 3 teams attempted
        assert stats.total_teams == 3

        # 2 teams succeeded (bos, gsw)
        assert stats.total_players_fetched == 20

        # 1 error (lal)
        assert stats.total_errors == 1

    def test_nba_api_player_data_parsing(self):
        """Test that nba_api player data is parsed correctly by parse_player_data."""
        # nba_api format: player_id as string, name field directly
        nba_api_player = {
            "player_id": "201939",
            "name": "Stephen Curry",
            "team_abbr": "gsw",
            "season": 2025,
            "position": "G",
            "age": 37,
            "jersey_number": 30,
            "salary": None,
        }

        result = parse_player_data(nba_api_player)

        assert result is not None
        assert result["player_id"] == 201939
        assert result["name"] == "Stephen Curry"
        assert result["position"] == "G"
        assert result["age"] == 37
        assert result["salary"] is None
