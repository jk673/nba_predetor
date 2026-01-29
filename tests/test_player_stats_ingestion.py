"""
Unit tests for player statistics ingestion.

Acceptance Criteria Tests:
- [T1] Collect PPG, APG, RPG, MPG, FG%, 3P% for each player
- [T2] Store season cumulative stats with UPSERT logic
- [T3] Handle API errors with resilience
"""

from unittest.mock import patch

import pytest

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
            use_mock=True,
        )

        # Mock the API call to return stats for 2 teams (30 players)
        mock_stats = _create_nba_api_mock_player_stats(num_players=30)
        # Set teams to only bos and lal
        for i, player in enumerate(mock_stats):
            player["team_abbr"] = "bos" if i < 15 else "lal"

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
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
        """[T2] Test full ingestion with mock data and real database."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            use_mock=True,
        )
        ingester.repo = repo

        mock_stats = _create_nba_api_mock_player_stats(num_players=15)

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats = ingester.ingest_all()

        # Should have fetched players from mock data
        assert stats.total_players_fetched > 0
        assert stats.total_errors == 0

        # Verify database has stats
        total_stats = repo.count_player_season_stats(season=2025)
        assert total_stats > 0

    def test_ingester_merges_game_and_shooting_stats(self):
        """[T2] Test that ingester correctly stores both game and shooting stats."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            use_mock=True,
        )
        ingester.repo = repo

        # Mock the API call to return stats for BOS team
        mock_stats = _create_nba_api_mock_player_stats(num_players=15)
        for player in mock_stats:
            player["team_abbr"] = "bos"

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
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
        """[T3] Test that ingester handles API errors gracefully."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
            use_mock=False,
        )
        ingester.repo = repo

        # Mock the client to raise an error
        def mock_fetch_failure(*args, **kwargs):
            raise Exception("API Error")

        with patch.object(ingester.client, "get_all_player_stats", side_effect=mock_fetch_failure):
            # Should not raise, but log error
            stats = ingester.ingest_all()

        # Should have recorded the error
        assert stats.total_errors > 0 or len(stats.error_details) > 0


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


# ==============================================================================
# nba_api source tests
# ==============================================================================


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

    def test_ingester_creates_nba_api_client(self):
        """Test that ingester creates NbaApiClient."""
        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
        )

        assert isinstance(ingester.client, NbaApiClient)

    def test_nba_api_all_players_fetched(self):
        """Test that nba_api fetches all players in single API call."""
        repo = DatabaseRepository("sqlite:///:memory:")
        mock_stats = _create_nba_api_mock_player_stats(num_players=45)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=False,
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

        # Verify updated value in database
        player = repo.get_player_season_stats(int(mock_stats[0]["player_id"]), 2025)
        assert player.ppg == 30.0

    def test_nba_api_dry_run_mode(self):
        """Test that dry-run mode works correctly."""
        mock_stats = _create_nba_api_mock_player_stats(num_players=10)

        ingester = PlayerStatsIngester(
            season=2025,
            dry_run=True,
        )

        # repo should be None in dry-run mode
        assert ingester.repo is None

        with patch.object(ingester.client, "get_all_player_stats", return_value=mock_stats):
            stats = ingester.ingest_all()

        # Should have fetched all players
        assert stats.total_players_fetched == 10
        # In dry-run mode, counts "would-be-inserted" for reporting purposes
        # (no actual DB writes occur since repo is None)
        assert stats.total_players_inserted == 10
        assert stats.total_errors == 0
