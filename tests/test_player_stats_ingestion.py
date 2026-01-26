"""
Unit tests for player statistics ingestion.

Acceptance Criteria Tests:
- [T1] Collect PPG, APG, RPG, MPG, FG%, 3P% for each player
- [T2] Parse both "Game" and "Shooting" categories from API response
- [T3] Store season cumulative stats with UPSERT logic
- [T4] Handle 30 teams with error resilience
"""

import os
from unittest.mock import patch

import pytest
from dotenv import load_dotenv

from scripts.ingest.player_stats import (
    IngestionStats,
    PlayerStatsIngester,
    TeamStatsIngestionStats,
    generate_mock_team_stats,
    get_current_season,
)
from src.db.repository import DatabaseRepository
from src.features.player_stats import get_default_season
from src.nba_api_client import NbaApiClient
from src.statpal.client import (
    StatPalClient,
    parse_game_stats,
    parse_player_identity,
    parse_shooting_stats,
)

# Load environment variables for integration tests
load_dotenv()

# Skip integration tests if API key not available
HAS_API_KEY = bool(os.getenv("STATPAL_ACCESS_KEY"))
SKIP_REASON = "STATPAL_ACCESS_KEY not set - skipping integration tests"


class TestParseGameStats:
    """Tests for Game category parsing (PPG, APG, RPG, MPG)."""

    def test_parse_game_stats_basic(self):
        """[T1] Test parsing basic game stats fields."""
        raw = {
            "points_per_game": 25.3,
            "assists_per_game": 7.1,
            "rebounds_per_game": 8.2,
            "minutes": 36.5,
            "games_played": 50,
        }

        result = parse_game_stats(raw)

        assert result["ppg"] == 25.3
        assert result["apg"] == 7.1
        assert result["rpg"] == 8.2
        assert result["mpg"] == 36.5
        assert result["games_played"] == 50

    def test_parse_game_stats_alternate_field_names(self):
        """Test parsing with alternate field naming conventions."""
        raw = {
            "ppg": 20.0,
            "apg": 5.0,
            "rpg": 6.0,
            "mpg": 30.0,
            "gp": 40,
        }

        result = parse_game_stats(raw)

        assert result["ppg"] == 20.0
        assert result["apg"] == 5.0
        assert result["rpg"] == 6.0
        assert result["mpg"] == 30.0
        assert result["games_played"] == 40

    def test_parse_game_stats_minutes_time_format(self):
        """Test parsing minutes in time format (32:15)."""
        raw = {
            "minutes": "32:15",
            "points_per_game": 15.0,
        }

        result = parse_game_stats(raw)

        assert result["mpg"] == pytest.approx(32.25, rel=0.01)

    def test_parse_game_stats_additional_stats(self):
        """Test parsing additional game stats (SPG, BPG, TOPG)."""
        raw = {
            "steals_per_game": 1.5,
            "blocks_per_game": 0.8,
            "turnovers_per_game": 2.3,
        }

        result = parse_game_stats(raw)

        assert result["spg"] == 1.5
        assert result["bpg"] == 0.8
        assert result["topg"] == 2.3

    def test_parse_game_stats_missing_fields(self):
        """Test parsing with missing fields returns empty dict for those fields."""
        raw = {
            "points_per_game": 15.0,
            # Missing other fields
        }

        result = parse_game_stats(raw)

        assert result["ppg"] == 15.0
        assert "apg" not in result
        assert "rpg" not in result

    def test_parse_game_stats_invalid_values(self):
        """Test handling of invalid values."""
        raw = {
            "points_per_game": "invalid",
            "assists_per_game": None,
        }

        result = parse_game_stats(raw)

        assert "ppg" not in result
        assert "apg" not in result


class TestParseShootingStats:
    """Tests for Shooting category parsing (FG%, 3P%)."""

    def test_parse_shooting_stats_decimal_format(self):
        """[T2] Test parsing shooting stats in decimal format (0.455)."""
        raw = {
            "field_goal_pct": 0.455,
            "three_point_pct": 0.385,
            "free_throw_pct": 0.875,
        }

        result = parse_shooting_stats(raw)

        assert result["fg_pct"] == pytest.approx(0.455, rel=0.001)
        assert result["three_p_pct"] == pytest.approx(0.385, rel=0.001)
        assert result["ft_pct"] == pytest.approx(0.875, rel=0.001)

    def test_parse_shooting_stats_percentage_format(self):
        """[T2] Test parsing shooting stats in percentage format (45.5)."""
        raw = {
            "field_goal_pct": 45.5,
            "three_point_pct": 38.5,
            "free_throw_pct": 87.5,
        }

        result = parse_shooting_stats(raw)

        assert result["fg_pct"] == pytest.approx(0.455, rel=0.001)
        assert result["three_p_pct"] == pytest.approx(0.385, rel=0.001)
        assert result["ft_pct"] == pytest.approx(0.875, rel=0.001)

    def test_parse_shooting_stats_alternate_field_names(self):
        """Test parsing with alternate field naming conventions."""
        raw = {
            "fg_pct": 50.0,
            "three_p_pct": 40.0,
            "ft_pct": 80.0,
        }

        result = parse_shooting_stats(raw)

        assert result["fg_pct"] == pytest.approx(0.50, rel=0.01)
        assert result["three_p_pct"] == pytest.approx(0.40, rel=0.01)

    def test_parse_shooting_stats_missing_fields(self):
        """Test parsing with missing fields."""
        raw = {
            "field_goal_pct": 0.45,
            # Missing three_point_pct
        }

        result = parse_shooting_stats(raw)

        assert result["fg_pct"] == pytest.approx(0.45, rel=0.01)
        assert "three_p_pct" not in result


class TestParsePlayerIdentity:
    """Tests for player identity parsing."""

    def test_parse_player_identity_basic(self):
        """Test parsing basic player identity."""
        raw = {
            "id": 12345,
            "full_name": "LeBron James",
        }

        result = parse_player_identity(raw)

        assert result["player_id"] == 12345
        assert result["player_name"] == "LeBron James"

    def test_parse_player_identity_split_name(self):
        """Test parsing with first/last name."""
        raw = {
            "player_id": 67890,
            "first_name": "Stephen",
            "last_name": "Curry",
        }

        result = parse_player_identity(raw)

        assert result["player_id"] == 67890
        assert result["player_name"] == "Stephen Curry"

    def test_parse_player_identity_missing_id(self):
        """Test parsing with missing id returns None."""
        raw = {"full_name": "Unknown Player"}

        result = parse_player_identity(raw)

        assert result is None

    def test_parse_player_identity_missing_name(self):
        """Test parsing with missing name returns None."""
        raw = {"id": 12345}

        result = parse_player_identity(raw)

        assert result is None


class TestMockDataGeneration:
    """Tests for mock data generation."""

    def test_generate_mock_team_stats_structure(self):
        """Test mock data has correct structure."""
        result = generate_mock_team_stats("bos")

        assert "statistics" in result
        assert "category" in result["statistics"]

        categories = result["statistics"]["category"]
        assert len(categories) == 2

        # Find Game and Shooting categories
        cat_names = {c["name"] for c in categories}
        assert "Game" in cat_names
        assert "Shooting" in cat_names

    def test_generate_mock_team_stats_player_count(self):
        """Test mock data generates 15 players per category."""
        result = generate_mock_team_stats("lal")

        for category in result["statistics"]["category"]:
            assert len(category["player"]) == 15

    def test_generate_mock_team_stats_has_expected_fields(self):
        """Test mock players have expected stats fields."""
        result = generate_mock_team_stats("gs")

        game_cat = next(c for c in result["statistics"]["category"] if c["name"] == "Game")
        shooting_cat = next(c for c in result["statistics"]["category"] if c["name"] == "Shooting")

        # Check Game category fields
        game_player = game_cat["player"][0]
        assert "id" in game_player
        assert "name" in game_player
        assert "points_per_game" in game_player
        assert "assists_per_game" in game_player
        assert "rebounds_per_game" in game_player
        assert "minutes" in game_player

        # Check Shooting category fields
        shooting_player = shooting_cat["player"][0]
        assert "id" in shooting_player
        assert "field_goal_pct" in shooting_player
        assert "three_point_pct" in shooting_player


class TestPlayerSeasonStatsRepository:
    """Tests for player season stats database operations."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_upsert_player_season_stats_insert(self, repo):
        """[T3] Test inserting new player stats."""
        stats_data = {
            "player_id": 100,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "season": 2025,
            "ppg": 25.5,
            "apg": 7.2,
            "rpg": 8.1,
            "mpg": 36.5,
            "fg_pct": 0.485,
            "three_p_pct": 0.375,
        }

        record, action = repo.upsert_player_season_stats(stats_data)

        assert action == "inserted"
        assert record.player_id == 100
        assert record.player_name == "Test Player"
        assert record.ppg == 25.5
        assert record.fg_pct == 0.485

    def test_upsert_player_season_stats_update(self, repo):
        """[T3] Test updating existing player stats."""
        stats_data = {
            "player_id": 100,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "season": 2025,
            "ppg": 20.0,
        }

        repo.upsert_player_season_stats(stats_data)

        # Update with new stats
        stats_data["ppg"] = 25.0
        record, action = repo.upsert_player_season_stats(stats_data)

        assert action == "updated"
        assert record.ppg == 25.0

    def test_upsert_player_season_stats_no_change(self, repo):
        """[T3] Test no change when stats are the same."""
        stats_data = {
            "player_id": 100,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "season": 2025,
            "ppg": 20.0,
        }

        repo.upsert_player_season_stats(stats_data)
        _, action = repo.upsert_player_season_stats(stats_data)

        assert action == "no_change"

    def test_get_team_season_stats(self, repo):
        """Test getting all player stats for a team."""
        # Insert stats for multiple players
        for i in range(5):
            repo.upsert_player_season_stats(
                {
                    "player_id": 100 + i,
                    "player_name": f"Player {i}",
                    "team_abbr": "bos",
                    "season": 2025,
                    "ppg": 20.0 - i,  # Descending order by PPG
                }
            )

        stats = repo.get_team_season_stats("bos", 2025)

        assert len(stats) == 5
        # Should be ordered by PPG descending
        assert stats[0].ppg == 20.0
        assert stats[4].ppg == 16.0

    def test_get_player_season_stats(self, repo):
        """Test getting stats for a specific player."""
        repo.upsert_player_season_stats(
            {
                "player_id": 100,
                "player_name": "Test Player",
                "team_abbr": "bos",
                "season": 2025,
                "ppg": 25.0,
            }
        )

        stats = repo.get_player_season_stats(100, 2025)

        assert stats is not None
        assert stats.ppg == 25.0

    def test_get_top_scorers(self, repo):
        """Test getting league top scorers."""
        # Insert players from different teams
        for i, team in enumerate(["bos", "lal", "gs"]):
            repo.upsert_player_season_stats(
                {
                    "player_id": 100 + i,
                    "player_name": f"Player {team}",
                    "team_abbr": team,
                    "season": 2025,
                    "ppg": 30.0 - i * 2,
                }
            )

        top_scorers = repo.get_top_scorers(2025, limit=2)

        assert len(top_scorers) == 2
        assert top_scorers[0].ppg == 30.0
        assert top_scorers[1].ppg == 28.0

    def test_count_player_season_stats(self, repo):
        """Test counting stats records."""
        for i in range(10):
            team = "bos" if i < 5 else "lal"
            repo.upsert_player_season_stats(
                {
                    "player_id": 100 + i,
                    "player_name": f"Player {i}",
                    "team_abbr": team,
                    "season": 2025,
                }
            )

        assert repo.count_player_season_stats() == 10
        assert repo.count_player_season_stats(season=2025) == 10
        assert repo.count_player_season_stats(team_abbr="bos") == 5
        assert repo.count_player_season_stats(season=2024) == 0

    def test_unique_constraint_on_player_team_season(self, repo):
        """Test unique constraint prevents duplicates."""
        stats_data = {
            "player_id": 100,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "season": 2025,
            "ppg": 20.0,
        }

        repo.upsert_player_season_stats(stats_data)
        repo.upsert_player_season_stats(stats_data)

        count = repo.count_player_season_stats(season=2025, team_abbr="bos")
        assert count == 1


class TestPlayerStatsIngester:
    """Integration tests for PlayerStatsIngester."""

    def test_ingester_with_mock_data(self):
        """Test ingester with mock data mode."""
        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=True,
        )

        # Limit to 2 teams for faster test
        with patch(
            "scripts.ingest.player_stats.get_team_abbreviations", return_value=["bos", "lal"]
        ):
            stats = ingester.ingest_all()

        assert stats.total_teams == 2
        assert stats.total_players_fetched == 30  # 2 teams * 15 players
        assert stats.total_errors == 0

    def test_ingester_stats_tracking(self):
        """Test that ingester properly tracks statistics."""
        stats = IngestionStats()

        team_stats1 = TeamStatsIngestionStats(
            team_abbr="bos",
            players_fetched=15,
            players_inserted=10,
            players_updated=5,
            players_no_change=0,
        )
        team_stats2 = TeamStatsIngestionStats(
            team_abbr="lal",
            players_fetched=14,
            players_inserted=8,
            players_updated=4,
            players_no_change=2,
        )

        stats.add_team_stats(team_stats1)
        stats.add_team_stats(team_stats2)

        assert stats.total_teams == 2
        assert stats.total_players_fetched == 29
        assert stats.total_players_inserted == 18
        assert stats.total_players_updated == 9
        assert stats.total_players_no_change == 2

    def test_full_mock_ingestion_with_db(self):
        """[T4] Test full ingestion with mock data and real database."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=True,
        )
        ingester.repo = repo

        # Run with 3 teams
        with patch(
            "scripts.ingest.player_stats.get_team_abbreviations", return_value=["bos", "lal", "gs"]
        ):
            stats = ingester.ingest_all()

        assert stats.total_teams == 3
        assert stats.total_players_fetched == 45  # 3 teams * 15 players
        assert stats.total_errors == 0

        # Verify database
        total_stats = repo.count_player_season_stats(season=2025)
        assert total_stats == 45

        # Verify each team has 15 player stats
        for team in ["bos", "lal", "gs"]:
            team_count = repo.count_player_season_stats(season=2025, team_abbr=team)
            assert team_count == 15

    def test_ingester_merges_game_and_shooting_stats(self):
        """[T2] Test that ingester correctly merges Game and Shooting categories."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=True,
        )
        ingester.repo = repo

        with patch("scripts.ingest.player_stats.get_team_abbreviations", return_value=["bos"]):
            ingester.ingest_all()

        # Get a player's stats and verify both game and shooting stats are present
        team_stats = repo.get_team_season_stats("bos", 2025)
        player = team_stats[0]

        # Should have game stats
        assert player.ppg is not None
        assert player.apg is not None
        assert player.rpg is not None
        assert player.mpg is not None

        # Should have shooting stats
        assert player.fg_pct is not None
        assert player.three_p_pct is not None

    def test_ingester_handles_api_error_gracefully(self):
        """[T4] Test that ingester continues on individual team errors."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=False,  # Will use real client
        )
        ingester.repo = repo

        # Mock client to fail on second team
        def mock_fetch(team_abbr):
            if team_abbr == "lal":
                raise Exception("API Error")
            return generate_mock_team_stats(team_abbr)

        ingester._fetch_team_stats = mock_fetch

        with patch(
            "scripts.ingest.player_stats.get_team_abbreviations", return_value=["bos", "lal", "gs"]
        ):
            stats = ingester.ingest_all()

        # Should have processed all 3 teams
        assert stats.total_teams == 3

        # BOS and GS should succeed, LAL should fail
        assert stats.total_players_fetched == 30  # 2 teams * 15 players
        assert stats.total_errors == 1

        # Verify BOS and GS stats are in database
        assert repo.count_player_season_stats(season=2025, team_abbr="bos") == 15
        assert repo.count_player_season_stats(season=2025, team_abbr="gs") == 15
        assert repo.count_player_season_stats(season=2025, team_abbr="lal") == 0


class TestPlayerStatsSchema:
    """Tests for PlayerSeasonStatsRecord schema."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_all_stat_fields_stored_correctly(self, repo):
        """[T1] Test that all required stat fields are stored correctly."""
        stats_data = {
            "player_id": 100,
            "player_name": "Complete Stats Player",
            "team_abbr": "bos",
            "season": 2025,
            "ppg": 25.5,
            "apg": 7.2,
            "rpg": 8.1,
            "mpg": 36.5,
            "games_played": 60,
            "fg_pct": 0.485,
            "three_p_pct": 0.375,
            "ft_pct": 0.865,
            "spg": 1.3,
            "bpg": 0.8,
            "topg": 2.5,
        }

        repo.upsert_player_season_stats(stats_data)
        record = repo.get_player_season_stats(100, 2025)

        assert record.ppg == 25.5
        assert record.apg == 7.2
        assert record.rpg == 8.1
        assert record.mpg == 36.5
        assert record.games_played == 60
        assert record.fg_pct == 0.485
        assert record.three_p_pct == 0.375
        assert record.ft_pct == 0.865
        assert record.spg == 1.3
        assert record.bpg == 0.8
        assert record.topg == 2.5

    def test_nullable_fields_can_be_none(self, repo):
        """Test that nullable stat fields can be None."""
        stats_data = {
            "player_id": 100,
            "player_name": "Partial Stats Player",
            "team_abbr": "bos",
            "season": 2025,
            "ppg": 15.0,
            # All other fields are None
        }

        record, _ = repo.upsert_player_season_stats(stats_data)

        assert record.ppg == 15.0
        assert record.apg is None
        assert record.rpg is None
        assert record.fg_pct is None


class TestEdgeCases:
    """Edge case tests for player stats."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_player_traded_mid_season_has_stats_for_both_teams(self, repo):
        """Test player traded mid-season has separate stats per team."""
        # Player on BOS first
        repo.upsert_player_season_stats(
            {
                "player_id": 100,
                "player_name": "Traded Player",
                "team_abbr": "bos",
                "season": 2025,
                "ppg": 20.0,
            }
        )

        # Same player traded to LAL
        repo.upsert_player_season_stats(
            {
                "player_id": 100,
                "player_name": "Traded Player",
                "team_abbr": "lal",
                "season": 2025,
                "ppg": 22.0,
            }
        )

        # Should have 2 separate records (one per team)
        bos_stats = repo.get_player_season_stats(100, 2025, team_abbr="bos")
        lal_stats = repo.get_player_season_stats(100, 2025, team_abbr="lal")

        assert bos_stats is not None
        assert bos_stats.ppg == 20.0
        assert lal_stats is not None
        assert lal_stats.ppg == 22.0

    def test_stats_update_preserves_other_fields(self, repo):
        """Test that partial updates preserve existing fields."""
        # Initial insert with all fields
        repo.upsert_player_season_stats(
            {
                "player_id": 100,
                "player_name": "Test Player",
                "team_abbr": "bos",
                "season": 2025,
                "ppg": 20.0,
                "apg": 5.0,
                "fg_pct": 0.45,
            }
        )

        # Update only PPG
        repo.upsert_player_season_stats(
            {
                "player_id": 100,
                "player_name": "Test Player",
                "team_abbr": "bos",
                "season": 2025,
                "ppg": 22.0,
                "apg": 5.0,  # Same value
                "fg_pct": 0.45,  # Same value
            }
        )

        record = repo.get_player_season_stats(100, 2025)

        # Updated field
        assert record.ppg == 22.0
        # Preserved fields
        assert record.apg == 5.0
        assert record.fg_pct == 0.45

    def test_multiple_seasons_same_player(self, repo):
        """Test player can have stats across multiple seasons."""
        for season in [2023, 2024, 2025]:
            repo.upsert_player_season_stats(
                {
                    "player_id": 100,
                    "player_name": "Multi-Season Player",
                    "team_abbr": "bos",
                    "season": season,
                    "ppg": 20.0 + (season - 2023),
                }
            )

        stats_2023 = repo.get_player_season_stats(100, 2023)
        stats_2024 = repo.get_player_season_stats(100, 2024)
        stats_2025 = repo.get_player_season_stats(100, 2025)

        assert stats_2023.ppg == 20.0
        assert stats_2024.ppg == 21.0
        assert stats_2025.ppg == 22.0

    def test_case_insensitive_team_abbr(self, repo):
        """Test team abbreviation is case insensitive."""
        repo.upsert_player_season_stats(
            {
                "player_id": 100,
                "player_name": "Test Player",
                "team_abbr": "BOS",  # Uppercase
                "season": 2025,
                "ppg": 20.0,
            }
        )

        # Query with lowercase
        stats = repo.get_player_season_stats(100, 2025, team_abbr="bos")
        assert stats is not None
        assert stats.team_abbr == "bos"  # Stored as lowercase


# =============================================================================
# Integration Tests - Actual API Connection
# =============================================================================


@pytest.mark.integration
@pytest.mark.skipif(not HAS_API_KEY, reason=SKIP_REASON)
class TestStatPalAPIConnection:
    """Integration tests for actual StatPal API connection.

    These tests require a valid STATPAL_ACCESS_KEY in .env file.
    Run with: pytest -m integration tests/test_player_stats_ingestion.py -v
    """

    @pytest.fixture
    def client(self):
        """Create StatPal client with real API key."""
        from src.statpal.client import StatPalClient

        return StatPalClient()

    def test_api_connection_successful(self, client):
        """Test that API connection works with valid credentials."""
        # Should not raise exception
        assert client.access_key is not None
        assert len(client.access_key) > 0

    def test_fetch_team_stats_returns_valid_response(self, client):
        """Test fetching team stats returns expected structure."""
        response = client.get_team_stats_by_abbr("bos", use_cache=False)

        # Verify response structure
        assert response is not None
        assert isinstance(response, dict)

        # Should have statistics key
        assert "statistics" in response, (
            f"Response missing 'statistics' key: {list(response.keys())}"
        )

    def test_fetch_team_stats_has_categories(self, client):
        """Test that team stats response contains Game and Shooting categories."""
        response = client.get_team_stats_by_abbr("lal", use_cache=False)

        statistics = response.get("statistics", {})
        categories = statistics.get("category", [])

        # Should have at least one category
        assert len(categories) > 0, "No categories found in response"

        # Get category names
        cat_names = [c.get("name", "").lower() for c in categories]

        # Should have Game and/or Shooting categories
        has_game = "game" in cat_names
        has_shooting = "shooting" in cat_names

        assert has_game or has_shooting, f"Expected 'Game' or 'Shooting' category, got: {cat_names}"

    def test_fetch_team_stats_has_player_data(self, client):
        """Test that categories contain player data with expected fields."""
        response = client.get_team_stats_by_abbr("gs", use_cache=False)

        categories = response.get("statistics", {}).get("category", [])

        # Find Game category
        game_category = next((c for c in categories if c.get("name", "").lower() == "game"), None)

        if game_category:
            players = game_category.get("player", [])
            assert len(players) > 0, "No players in Game category"

            # Check first player has expected fields
            player = players[0]
            assert "id" in player or "player_id" in player, f"Player missing ID: {player.keys()}"
            assert "name" in player or "full_name" in player, (
                f"Player missing name: {player.keys()}"
            )

    def test_parsed_stats_have_valid_values(self, client):
        """Test that parsed stats contain valid numeric values."""
        response = client.get_team_stats_by_abbr("chi", use_cache=False)

        categories = response.get("statistics", {}).get("category", [])
        game_category = next((c for c in categories if c.get("name", "").lower() == "game"), None)

        if game_category and game_category.get("player"):
            player = game_category["player"][0]
            parsed = parse_game_stats(player)

            # At least one stat should be parsed
            assert len(parsed) > 0, f"No stats parsed from: {player}"

            # Values should be numeric
            for key, value in parsed.items():
                if value is not None:
                    assert isinstance(value, int | float), (
                        f"{key} should be numeric, got {type(value)}"
                    )


@pytest.mark.integration
@pytest.mark.skipif(not HAS_API_KEY, reason=SKIP_REASON)
class TestFullIngestionIntegration:
    """Integration tests for full ingestion pipeline with real API.

    Run with: pytest -m integration tests/test_player_stats_ingestion.py -v
    """

    def test_single_team_ingestion_works(self):
        """Test ingesting stats for a single team with real API."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=False,
        )
        ingester.repo = repo

        # Ingest just one team
        with patch("scripts.ingest.player_stats.get_team_abbreviations", return_value=["bos"]):
            stats = ingester.ingest_all()

        # Should have processed 1 team
        assert stats.total_teams == 1

        # If successful, should have fetched some players
        if stats.total_errors == 0:
            assert stats.total_players_fetched > 0, "No players fetched despite no errors"

            # Verify data in database
            team_stats = repo.get_team_season_stats("bos", 2025)
            assert len(team_stats) > 0, "No stats stored in database"

            # Verify player has stats
            player = team_stats[0]
            assert player.player_name is not None
            # At least one stat should be populated
            has_stats = any(
                [
                    player.ppg is not None,
                    player.apg is not None,
                    player.rpg is not None,
                ]
            )
            assert has_stats, "Player has no stats populated"

    def test_multiple_teams_ingestion_respects_rate_limit(self):
        """Test ingesting multiple teams respects rate limiting."""
        import time

        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            interval_seconds=1.0,  # 1 second between calls
            use_mock=False,
        )
        ingester.repo = repo

        start_time = time.time()

        # Ingest 2 teams
        with patch(
            "scripts.ingest.player_stats.get_team_abbreviations", return_value=["bos", "lal"]
        ):
            stats = ingester.ingest_all()

        elapsed = time.time() - start_time

        assert stats.total_teams == 2
        # Should have waited at least 1 second between teams
        assert elapsed >= 1.0, f"Rate limiting not respected: elapsed {elapsed}s"


# =============================================================================
# Tests for fetch_player_season_stats and collect_player_season_stats
# =============================================================================


class TestGetCurrentSeason:
    """Tests for get_current_season with environment variable support."""

    def test_season_from_env_variable(self, monkeypatch):
        """Test that SEASON env variable is respected."""
        monkeypatch.setenv("SEASON", "2023")
        assert get_current_season() == 2023

    def test_invalid_season_env_falls_back_to_date(self, monkeypatch):
        """Test that invalid SEASON env falls back to date-based detection."""
        monkeypatch.setenv("SEASON", "invalid")
        season = get_current_season()
        # Should return a valid year (current or previous)
        assert 2020 <= season <= 2030

    def test_no_season_env_uses_date(self, monkeypatch):
        """Test that missing SEASON env uses date-based detection."""
        monkeypatch.delenv("SEASON", raising=False)
        season = get_current_season()
        # Should return a valid year
        assert 2020 <= season <= 2030


class TestGetDefaultSeason:
    """Tests for get_default_season in src.features.player_stats."""

    def test_default_season_from_env(self, monkeypatch):
        """Test that get_default_season respects SEASON env var."""
        monkeypatch.setenv("SEASON", "2022")
        assert get_default_season() == 2022

    def test_default_season_invalid_env(self, monkeypatch):
        """Test fallback on invalid SEASON env var."""
        monkeypatch.setenv("SEASON", "not_a_year")
        season = get_default_season()
        assert 2020 <= season <= 2030

    def test_default_season_no_env(self, monkeypatch):
        """Test date-based calculation when no env var."""
        monkeypatch.delenv("SEASON", raising=False)
        season = get_default_season()
        assert 2020 <= season <= 2030


class TestCategoryMissingWarnings:
    """Tests for category missing warning logs."""

    def test_warns_on_missing_game_category(self, caplog):
        """Test that warning is logged when Game category is missing."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        # Response with only Shooting category
        response = {
            "statistics": {
                "category": [
                    {
                        "name": "Shooting",
                        "player": [{"id": 1, "full_name": "Test", "field_goal_pct": 45.0}],
                    }
                ]
            }
        }

        with caplog.at_level("WARNING"):
            client._parse_team_stats_response(response, "bos", 2024)

        assert any("'Game' category missing" in record.message for record in caplog.records)

    def test_warns_on_missing_shooting_category(self, caplog):
        """Test that warning is logged when Shooting category is missing."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        # Response with only Game category
        response = {
            "statistics": {
                "category": [
                    {
                        "name": "Game",
                        "player": [{"id": 1, "full_name": "Test", "ppg": 20.0}],
                    }
                ]
            }
        }

        with caplog.at_level("WARNING"):
            client._parse_team_stats_response(response, "lal", 2024)

        assert any("'Shooting' category missing" in record.message for record in caplog.records)

    def test_no_warning_when_both_categories_present(self, caplog):
        """Test no warning when both categories are present."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        response = generate_mock_team_stats("chi")

        with caplog.at_level("WARNING"):
            client._parse_team_stats_response(response, "chi", 2024)

        assert not any("category missing" in record.message for record in caplog.records)


class TestFailedTeamsReport:
    """Tests for failed teams reporting."""

    def test_failed_teams_logged(self, caplog):
        """Test that failed teams are logged as a list."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        def mock_fetch(team_abbr, use_cache=True):
            if team_abbr in ["bos", "lal"]:
                raise Exception("API Error")
            return generate_mock_team_stats(team_abbr)

        with patch.object(client, "get_team_stats_by_abbr", side_effect=mock_fetch):
            with patch("src.teams.get_team_abbreviations", return_value=["bos", "lal", "gs"]):
                with caplog.at_level("WARNING"):
                    client.fetch_player_season_stats(
                        season=2024,
                        rate_limit_seconds=0,
                        max_retries=0,
                    )

        # Check that failed teams warning was logged
        assert any("Failed teams: BOS, LAL" in record.message for record in caplog.records)


class TestStreamingModeCallback:
    """Tests for per-team callback streaming mode."""

    def test_callback_called_for_each_team(self):
        """Test that callback is called for each successful team."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        mock_response = generate_mock_team_stats("bos")

        callback_calls = []

        def track_callback(team, stats):
            callback_calls.append((team, len(stats)))

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            with patch("src.teams.get_team_abbreviations", return_value=["bos", "lal"]):
                result = client.fetch_player_season_stats(
                    season=2024,
                    rate_limit_seconds=0,
                    per_team_callback=track_callback,
                )

        # Callback should be called twice (once per team)
        assert len(callback_calls) == 2
        assert callback_calls[0] == ("bos", 15)
        assert callback_calls[1] == ("lal", 15)

        # In streaming mode, result should be empty
        assert result == []

    def test_streaming_mode_memory_efficient(self):
        """Test that streaming mode doesn't accumulate all stats."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        mock_response = generate_mock_team_stats("bos")

        processed_players = []

        def process_immediately(team, stats):
            processed_players.extend(stats)

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            with patch("src.teams.get_team_abbreviations", return_value=["bos", "lal", "gs"]):
                result = client.fetch_player_season_stats(
                    season=2024,
                    rate_limit_seconds=0,
                    per_team_callback=process_immediately,
                )

        # All players should be processed via callback
        assert len(processed_players) == 45  # 3 teams * 15 players

        # Result should be empty (streaming mode)
        assert result == []

    def test_non_streaming_mode_returns_all_stats(self):
        """Test that non-streaming mode returns all stats."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        mock_response = generate_mock_team_stats("bos")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            with patch("src.teams.get_team_abbreviations", return_value=["bos", "lal"]):
                result = client.fetch_player_season_stats(
                    season=2024,
                    rate_limit_seconds=0,
                    per_team_callback=None,  # No callback = accumulate mode
                )

        # Should return all stats
        assert len(result) == 30  # 2 teams * 15 players


class TestStatPalClientRetryLogic:
    """Tests for StatPalClient retry and rate limiting logic."""

    def test_fetch_retries_on_failure(self):
        """Test that fetch_player_season_stats retries on team failures."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        call_count = {"bos": 0}

        def mock_fetch_with_retry(team_abbr, use_cache=True):
            call_count["bos"] += 1
            if call_count["bos"] < 2:  # Fail first call
                raise Exception("Temporary API error")
            return generate_mock_team_stats("bos")

        with patch.object(client, "get_team_stats_by_abbr", side_effect=mock_fetch_with_retry):
            with patch("src.teams.get_team_abbreviations", return_value=["bos"]):
                stats = client.fetch_player_season_stats(
                    season=2024,
                    rate_limit_seconds=0,  # Disable rate limit for test
                    max_retries=2,
                )

        # Should have succeeded after retry
        assert len(stats) == 15
        assert call_count["bos"] == 2  # First fail, second success

    def test_fetch_continues_after_max_retries(self):
        """Test that fetch continues to next team after max retries."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        def mock_fetch_by_team(team_abbr, use_cache=True):
            if team_abbr == "bos":
                raise Exception("Persistent API error")
            return generate_mock_team_stats(team_abbr)

        with patch.object(client, "get_team_stats_by_abbr", side_effect=mock_fetch_by_team):
            with patch("src.teams.get_team_abbreviations", return_value=["bos", "lal"]):
                stats = client.fetch_player_season_stats(
                    season=2024,
                    rate_limit_seconds=0,
                    max_retries=1,  # Limited retries
                )

        # Should have stats only from LAL (BOS failed)
        assert len(stats) == 15
        assert all(s["team_abbr"] == "lal" for s in stats)

    def test_fetch_rate_limiting_respected(self):
        """Test that rate limiting is applied between teams."""
        import time

        from src.statpal.client import StatPalClient

        client = StatPalClient()

        mock_response = generate_mock_team_stats("bos")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            with patch("src.teams.get_team_abbreviations", return_value=["bos", "lal"]):
                start = time.time()
                client.fetch_player_season_stats(
                    season=2024,
                    rate_limit_seconds=0.1,  # 100ms between calls
                    max_retries=0,
                )
                elapsed = time.time() - start

        # Should have waited at least 100ms between teams
        assert elapsed >= 0.1


class TestStatPalClientParsing:
    """Tests for StatPalClient category parsing methods."""

    def test_parse_game_category(self):
        """Test _parse_game_category extracts correct fields."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        players = [
            {
                "id": 100,
                "full_name": "Test Player",
                "points_per_game": 25.5,
                "assists_per_game": 7.2,
                "rebounds_per_game": 8.1,
                "minutes": 36.5,
                "games_played": 50,
            }
        ]

        result = client._parse_game_category(players, "bos")

        assert 100 in result
        assert result[100]["player_id"] == 100
        assert result[100]["player_name"] == "Test Player"
        assert result[100]["ppg"] == 25.5
        assert result[100]["apg"] == 7.2
        assert result[100]["rpg"] == 8.1
        assert result[100]["mpg"] == 36.5
        assert result[100]["games_played"] == 50

    def test_parse_game_category_handles_errors(self):
        """Test _parse_game_category continues on individual player errors."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        players = [
            {"id": 100, "full_name": "Valid Player", "ppg": 20.0},
            {"id": None, "full_name": "No ID"},  # Should be skipped
            {"id": 101, "full_name": "Another Valid", "ppg": 15.0},
        ]

        result = client._parse_game_category(players, "bos")

        # Should have 2 valid players
        assert len(result) == 2
        assert 100 in result
        assert 101 in result

    def test_parse_shooting_category(self):
        """Test _parse_shooting_category extracts correct fields."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        players = [
            {
                "id": 100,
                "full_name": "Test Player",
                "field_goal_pct": 0.455,
                "three_point_pct": 38.5,  # As percentage
            }
        ]

        result = client._parse_shooting_category(players, "bos")

        assert 100 in result
        assert result[100]["fg_pct"] == 0.455
        assert result[100]["three_p_pct"] == 0.385  # Converted to decimal

    def test_parse_shooting_category_handles_invalid_values(self):
        """Test _parse_shooting_category handles invalid percentage values.

        Invalid values are filtered out (not present in result), not stored as None.
        """
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        players = [
            {
                "id": 100,
                "full_name": "Test Player",
                "field_goal_pct": "invalid",
                "three_point_pct": None,
            }
        ]

        result = client._parse_shooting_category(players, "bos")

        assert 100 in result
        # Invalid/None values are filtered out, not stored as None
        assert "fg_pct" not in result[100]
        assert "three_p_pct" not in result[100]


class TestFetchPlayerSeasonStats:
    """Tests for StatPalClient.fetch_player_season_stats."""

    def test_fetch_with_mock_response(self):
        """Test fetch_player_season_stats with mocked API response."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()

        # Mock the get_team_stats_by_abbr method
        mock_response = generate_mock_team_stats("bos")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            with patch("src.teams.get_team_abbreviations", return_value=["bos"]):
                stats = client.fetch_player_season_stats(
                    season=2024,
                    rate_limit_seconds=0,  # Disable rate limiting for test
                )

        assert len(stats) == 15  # Mock generates 15 players
        assert all("player_id" in s for s in stats)
        assert all("player_name" in s for s in stats)
        assert all("team_abbr" in s for s in stats)
        assert all("season" in s for s in stats)
        assert all(s["season"] == 2024 for s in stats)
        assert all(s["team_abbr"] == "bos" for s in stats)

    def test_fetch_single_team(self):
        """Test fetching stats for a single team."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        mock_response = generate_mock_team_stats("lal")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            stats = client.fetch_player_season_stats(
                season=2024,
                team_abbr="lal",
                rate_limit_seconds=0,
            )

        assert len(stats) == 15
        assert all(s["team_abbr"] == "lal" for s in stats)

    def test_fetch_returns_correct_stat_fields(self):
        """Test that fetched stats contain correct fields."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        mock_response = generate_mock_team_stats("chi")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            stats = client.fetch_player_season_stats(
                season=2024,
                team_abbr="chi",
                rate_limit_seconds=0,
            )

        player = stats[0]

        # Required fields
        assert "player_id" in player
        assert "player_name" in player
        assert "team_abbr" in player
        assert "season" in player

        # Stat fields (from Game category)
        assert "ppg" in player
        assert "apg" in player
        assert "rpg" in player
        assert "mpg" in player

        # Stat fields (from Shooting category)
        assert "fg_pct" in player
        assert "three_p_pct" in player

    def test_fetch_normalizes_team_abbr_to_lowercase(self):
        """Test that team abbreviation is normalized to lowercase."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        mock_response = generate_mock_team_stats("BOS")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            stats = client.fetch_player_season_stats(
                season=2024,
                team_abbr="BOS",
                rate_limit_seconds=0,
            )

        assert all(s["team_abbr"] == "bos" for s in stats)

    def test_fetch_converts_stats_to_float(self):
        """Test that numeric stats are converted to float."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        mock_response = generate_mock_team_stats("den")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            stats = client.fetch_player_season_stats(
                season=2024,
                team_abbr="den",
                rate_limit_seconds=0,
            )

        player = stats[0]

        # Should be float or None
        for field in ["ppg", "apg", "rpg", "mpg", "fg_pct", "three_p_pct"]:
            value = player.get(field)
            assert value is None or isinstance(value, float), f"{field} should be float"


class TestCollectPlayerSeasonStats:
    """Tests for collect_player_season_stats function."""

    def test_collect_and_store_to_db(self):
        """Test collecting stats and storing to database."""
        from src.features.player_stats import collect_player_season_stats
        from src.statpal.client import StatPalClient

        repo = DatabaseRepository("sqlite:///:memory:")
        client = StatPalClient()

        mock_response = generate_mock_team_stats("bos")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            result = collect_player_season_stats(
                season=2024,
                team_abbr="bos",
                client=client,
                repo=repo,
            )

        assert result.success
        assert result.players_fetched == 15
        assert result.total_processed == 15
        assert result.errors == 0

        # Verify data in database
        count = repo.count_player_season_stats(season=2024)
        assert count == 15

    def test_collect_upserts_existing_records(self):
        """Test that collect updates existing records."""
        from src.features.player_stats import collect_player_season_stats
        from src.statpal.client import StatPalClient

        repo = DatabaseRepository("sqlite:///:memory:")
        client = StatPalClient()

        mock_response = generate_mock_team_stats("bos")

        # First collection
        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            result1 = collect_player_season_stats(
                season=2024,
                team_abbr="bos",
                client=client,
                repo=repo,
            )

        assert result1.players_inserted == 15

        # Second collection (should update/no_change, not insert)
        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            result2 = collect_player_season_stats(
                season=2024,
                team_abbr="bos",
                client=client,
                repo=repo,
            )

        assert result2.players_inserted == 0
        assert result2.players_no_change == 15

        # Count should still be 15
        count = repo.count_player_season_stats(season=2024)
        assert count == 15


class TestVerifyCollection:
    """Tests for verify_collection function."""

    def test_verify_succeeds_after_collection(self):
        """Test verification succeeds after successful collection."""
        from src.features.player_stats import collect_player_season_stats, verify_collection
        from src.statpal.client import StatPalClient

        repo = DatabaseRepository("sqlite:///:memory:")
        client = StatPalClient()

        mock_response = generate_mock_team_stats("bos")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            collect_player_season_stats(
                season=2024,
                team_abbr="bos",
                client=client,
                repo=repo,
            )

        # Verification should pass
        assert verify_collection(season=2024, repo=repo) is True

    def test_verify_fails_with_empty_db(self):
        """Test verification fails with no data."""
        from src.features.player_stats import verify_collection

        repo = DatabaseRepository("sqlite:///:memory:")

        # Verification should fail
        assert verify_collection(season=2024, repo=repo) is False

    def test_verify_checks_top_scorers_have_ppg(self):
        """Test verification checks that top scorers have PPG."""
        from src.features.player_stats import verify_collection

        repo = DatabaseRepository("sqlite:///:memory:")

        # Insert player with PPG
        repo.upsert_player_season_stats(
            {
                "player_id": 1,
                "player_name": "Test Player",
                "team_abbr": "bos",
                "season": 2024,
                "ppg": 25.0,
            }
        )

        assert verify_collection(season=2024, repo=repo) is True

    def test_verify_count_greater_than_zero(self):
        """[AC] Verify count_player_season_stats(season) > 0 after collection."""
        from src.features.player_stats import collect_player_season_stats
        from src.statpal.client import StatPalClient

        repo = DatabaseRepository("sqlite:///:memory:")
        client = StatPalClient()

        mock_response = generate_mock_team_stats("mia")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            collect_player_season_stats(
                season=2024,
                team_abbr="mia",
                client=client,
                repo=repo,
            )

        # AC: count > 0
        count = repo.count_player_season_stats(season=2024)
        assert count > 0

    def test_verify_top_scorers_have_ppg_populated(self):
        """[AC] Verify get_top_scorers returns players with PPG populated."""
        from src.features.player_stats import collect_player_season_stats
        from src.statpal.client import StatPalClient

        repo = DatabaseRepository("sqlite:///:memory:")
        client = StatPalClient()

        mock_response = generate_mock_team_stats("phi")

        with patch.object(client, "get_team_stats_by_abbr", return_value=mock_response):
            collect_player_season_stats(
                season=2024,
                team_abbr="phi",
                client=client,
                repo=repo,
            )

        # AC: top scorers have PPG populated
        top_scorers = repo.get_top_scorers(season=2024, limit=5)
        assert len(top_scorers) > 0

        for scorer in top_scorers:
            assert scorer.ppg is not None, "Top scorer should have PPG populated"


# =============================================================================
# Tests for nba_api Source
# =============================================================================


def _create_nba_api_mock_player_stats(num_players: int = 45, season: int | None = None) -> list[dict]:
    """
    Create mock player stats data matching nba_api response format.

    Args:
        num_players: Number of players to generate (default 45 = 3 teams * 15)
        season: Optional season override

    Returns:
        List of player stats dicts matching NbaApiClient.get_all_player_stats() format
    """
    teams = ["atl", "bos", "bkn", "cha", "chi", "cle", "dal", "den", "det", "gsw",
             "hou", "ind", "lac", "lal", "mem", "mia", "mil", "min", "nop", "nyk",
             "okc", "orl", "phi", "phx", "por", "sac", "sas", "tor", "uta", "was"]

    players = []
    for i in range(num_players):
        team_idx = i % len(teams)
        player_data = {
            "player_id": str(1000 + i),
            "player_name": f"Player {i + 1}",
            "team_abbr": teams[team_idx],
            "games_played": 40 + (i % 20),
            "ppg": round(8.0 + (i % 15) * 1.5, 1),
            "apg": round(1.5 + (i % 10) * 0.5, 1),
            "rpg": round(3.0 + (i % 12) * 0.4, 1),
            "mpg": round(20.0 + (i % 15), 1),
            "fg_pct": round(0.40 + (i % 10) * 0.01, 3),
            "three_p_pct": round(0.30 + (i % 8) * 0.01, 3),
            "ft_pct": round(0.70 + (i % 10) * 0.02, 3),
            "spg": round(0.5 + (i % 5) * 0.2, 1),
            "bpg": round(0.3 + (i % 5) * 0.15, 1),
            "topg": round(1.0 + (i % 5) * 0.3, 1),
        }
        if season is not None:
            player_data["season"] = season
        players.append(player_data)

    return players


class TestNbaApiSource:
    """Tests for nba_api data source in PlayerStatsIngester."""

    def test_source_nba_api_creates_correct_client(self):
        """Test that source='nba_api' creates NbaApiClient."""
        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
            source="nba_api",
        )

        assert isinstance(ingester.client, NbaApiClient)
        assert ingester.source == "nba_api"

    def test_source_statpal_creates_statpal_client(self):
        """Test that source='statpal' creates StatPalClient."""
        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
            source="statpal",
        )

        assert isinstance(ingester.client, StatPalClient)
        assert ingester.source == "statpal"

    def test_source_default_is_statpal(self):
        """Test that default source is 'statpal'."""
        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
        )

        assert isinstance(ingester.client, StatPalClient)
        assert ingester.source == "statpal"

    def test_nba_api_all_players_fetched(self):
        """Test that nba_api fetches all players in single API call."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_stats = _create_nba_api_mock_player_stats(num_players=45)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            source="nba_api",
        )
        ingester.repo = repo

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats = ingester.ingest_all()

        assert stats.total_players_fetched == 45
        assert stats.total_errors == 0

        # Verify all players stored in database
        total_in_db = repo.count_player_season_stats(season=2025)
        assert total_in_db == 45

    def test_nba_api_stats_fields_populated(self):
        """Test that all stats fields are correctly populated."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_stats = _create_nba_api_mock_player_stats(num_players=1)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            source="nba_api",
        )
        ingester.repo = repo

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            ingester.ingest_all()

        # Get the stored player
        player = repo.get_player_season_stats(int(mock_stats[0]["player_id"]), 2025)

        assert player is not None
        assert player.player_name == "Player 1"
        assert player.ppg == mock_stats[0]["ppg"]
        assert player.apg == mock_stats[0]["apg"]
        assert player.rpg == mock_stats[0]["rpg"]
        assert player.mpg == mock_stats[0]["mpg"]
        assert player.fg_pct == mock_stats[0]["fg_pct"]
        assert player.three_p_pct == mock_stats[0]["three_p_pct"]

    def test_nba_api_upsert_no_duplicates(self):
        """Test that running twice doesn't create duplicates."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_stats = _create_nba_api_mock_player_stats(num_players=10)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            source="nba_api",
        )
        ingester.repo = repo

        # First run - should insert
        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats1 = ingester.ingest_all()

        assert stats1.total_players_inserted == 10
        assert stats1.total_players_no_change == 0

        # Reset stats for second run
        ingester.stats = IngestionStats()

        # Second run with same data - should NOT insert new records
        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats2 = ingester.ingest_all()

        # No new inserts (either updated or no_change is acceptable)
        assert stats2.total_players_inserted == 0
        # All should be either updated or no_change
        assert stats2.total_players_updated + stats2.total_players_no_change == 10

        # Key invariant: Total in DB should still be 10 (no duplicates)
        total_in_db = repo.count_player_season_stats(season=2025)
        assert total_in_db == 10

    def test_nba_api_updates_changed_stats(self):
        """Test that changed stats trigger an update."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_stats = _create_nba_api_mock_player_stats(num_players=1)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            source="nba_api",
        )
        ingester.repo = repo

        # First run
        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats1 = ingester.ingest_all()

        assert stats1.total_players_inserted == 1

        # Reset stats
        ingester.stats = IngestionStats()

        # Update stats (increase PPG)
        mock_stats[0]["ppg"] = 30.0

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats2 = ingester.ingest_all()

        assert stats2.total_players_updated == 1
        assert stats2.total_players_inserted == 0

        # Verify new PPG in database
        player = repo.get_player_season_stats(int(mock_stats[0]["player_id"]), 2025)
        assert player.ppg == 30.0

    def test_nba_api_dry_run_mode(self):
        """Test that dry-run mode doesn't write to database."""
        mock_stats = _create_nba_api_mock_player_stats(num_players=10)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
            source="nba_api",
        )

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats = ingester.ingest_all()

        # Should count as inserted in dry-run mode
        assert stats.total_players_fetched == 10
        assert stats.total_players_inserted == 10
        assert stats.total_errors == 0

        # But repo should be None (no DB operations)
        assert ingester.repo is None

    def test_nba_api_handles_api_error(self):
        """Test that API errors are handled gracefully."""
        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
            source="nba_api",
        )

        with patch.object(
            ingester.client,
            "get_all_player_stats",
            side_effect=Exception("API Error")
        ):
            stats = ingester.ingest_all()

        assert stats.total_errors >= 1
        assert "nba_api error" in stats.error_details[0]

    def test_nba_api_tracks_teams_count(self):
        """Test that teams count is correctly tracked from players."""
        repo = DatabaseRepository("sqlite:///:memory:")
        # Create 30 players, 1 per team (will use first 30 teams cyclically)
        mock_stats = _create_nba_api_mock_player_stats(num_players=30)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            source="nba_api",
        )
        ingester.repo = repo

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats = ingester.ingest_all()

        # All 30 teams should be counted (each player has unique team)
        assert stats.total_teams == 30

    def test_nba_api_skips_players_without_name(self):
        """Test that players without names are skipped."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_stats = _create_nba_api_mock_player_stats(num_players=3)
        # Remove name from one player
        mock_stats[1]["player_name"] = ""

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            source="nba_api",
        )
        ingester.repo = repo

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats = ingester.ingest_all()

        # 2 players should be inserted (one skipped due to no name)
        assert stats.total_players_inserted == 2
        assert stats.total_errors == 1

        total_in_db = repo.count_player_season_stats(season=2025)
        assert total_in_db == 2

    def test_nba_api_single_call_vs_statpal_30_calls(self):
        """Test that nba_api uses single API call vs statpal's 30 calls."""
        mock_stats = _create_nba_api_mock_player_stats(num_players=45)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
            source="nba_api",
        )

        call_count = 0

        def track_calls(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return mock_stats

        with patch.object(ingester.client, "get_all_player_stats", side_effect=track_calls):
            ingester.ingest_all()

        # nba_api should use exactly 1 call for all players
        assert call_count == 1


@pytest.mark.integration
@pytest.mark.skipif(not HAS_API_KEY, reason=SKIP_REASON)
class TestFetchPlayerSeasonStatsIntegration:
    """Integration tests for fetch_player_season_stats with real API."""

    def test_fetch_single_team_from_api(self):
        """Test fetching stats for a single team from real API."""
        from src.statpal.client import StatPalClient

        client = StatPalClient()
        stats = client.fetch_player_season_stats(season=2025, team_abbr="bos")

        assert len(stats) > 0, "Should fetch at least one player"

        # Verify structure
        player = stats[0]
        assert "player_id" in player
        assert "player_name" in player
        assert "team_abbr" in player
        assert player["team_abbr"] == "bos"
        assert player["season"] == 2025

    def test_collect_and_verify_single_team(self):
        """[AC] Full integration: collect and verify single team."""
        from src.features.player_stats import collect_player_season_stats, verify_collection

        repo = DatabaseRepository("sqlite:///:memory:")

        result = collect_player_season_stats(
            season=2025,
            team_abbr="lal",
            repo=repo,
        )

        # Collection should succeed
        if result.success:
            assert result.players_fetched > 0

            # Verification should pass
            assert verify_collection(season=2025, repo=repo) is True

            # AC: count > 0
            assert repo.count_player_season_stats(season=2025) > 0

            # AC: top scorers have PPG
            top_scorers = repo.get_top_scorers(season=2025, limit=5)
            assert len(top_scorers) > 0
            assert top_scorers[0].ppg is not None
