"""
Unit tests for boxscore ingestion.

Acceptance Criteria Tests:
- [T1] Ingest per-game player stats for finished games missing boxscores
- [T2] Resolve NBA API IDs to internal DB PKs correctly
- [T3] Skip unknown players gracefully (log warning, don't fail)
- [T4] Support dry-run, mock, and batch-size options
"""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from scripts.ingest.boxscores import (
    BoxscoreIngester,
    GameIngestionStats,
    IngestionStats,
    generate_mock_boxscore,
    get_current_season,
)
from src.db.repository import DatabaseRepository
from src.db.schema import PlayerStatRecord

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def repo():
    """Create repository with in-memory database."""
    return DatabaseRepository("sqlite:///:memory:")


@pytest.fixture
def sample_teams(repo):
    """Create sample teams in the DB. Returns dict of abbr -> TeamRecord."""
    teams = {}
    for abbr, name in [("atl", "Atlanta Hawks"), ("bos", "Boston Celtics")]:
        team = repo.upsert_team(
            {
                "team_id": abbr,
                "name": name,
                "abbreviation": abbr.upper(),
            }
        )
        teams[abbr] = team
    return teams


@pytest.fixture
def sample_players(repo, sample_teams):
    """Create sample players in the DB. Returns list of PlayerRecords."""
    players = []
    for i in range(5):
        team = sample_teams["atl"] if i < 3 else sample_teams["bos"]
        player = repo.upsert_player(
            {
                "player_id": str(2000 + i),
                "name": f"Test Player {i}",
                "team_id": team.id,
            }
        )
        players.append(player)
    return players


@pytest.fixture
def sample_games(repo, sample_teams):
    """Create sample finished games. Returns list of GameRecords."""
    games = []
    for i in range(3):
        game = repo.upsert_game(
            {
                "game_id": 100000 + i,
                "date": datetime(2025, 1, 10 + i).date(),
                "season": 2024,
                "home_team_id": sample_teams["atl"].id,
                "away_team_id": sample_teams["bos"].id,
                "home_score": 110 + i,
                "away_score": 105 + i,
                "status": "Finished",
            }
        )
        games.append(game)
    return games


# ============================================================================
# Mock data generation tests
# ============================================================================


class TestMockDataGeneration:
    """Tests for mock boxscore data generation."""

    def test_generate_mock_boxscore_structure(self):
        """Test mock boxscore has correct structure."""
        result = generate_mock_boxscore(game_id=1)

        assert isinstance(result, list)
        assert len(result) == 10  # default num_players

    def test_generate_mock_boxscore_custom_player_count(self):
        """Test mock boxscore respects num_players arg."""
        result = generate_mock_boxscore(game_id=1, num_players=5)
        assert len(result) == 5

    def test_generate_mock_boxscore_has_expected_fields(self):
        """Test mock player data has expected fields."""
        result = generate_mock_boxscore(game_id=1, num_players=1)
        player = result[0]

        assert "player_id" in player
        assert "team_id" in player
        assert "minutes_played" in player
        assert "points" in player
        assert "rebounds" in player
        assert "assists" in player
        assert "steals" in player
        assert "blocks" in player
        assert "turnovers" in player
        assert "fouls" in player
        assert "fg_made" in player
        assert "fg_attempted" in player
        assert "three_pt_made" in player
        assert "three_pt_attempted" in player

    def test_generate_mock_boxscore_different_games_have_different_ids(self):
        """Test mock data produces unique player IDs across games."""
        game1 = generate_mock_boxscore(game_id=1, num_players=5)
        game2 = generate_mock_boxscore(game_id=2, num_players=5)

        ids_game1 = {p["player_id"] for p in game1}
        ids_game2 = {p["player_id"] for p in game2}

        assert ids_game1.isdisjoint(ids_game2)


# ============================================================================
# IngestionStats tests
# ============================================================================


class TestIngestionStats:
    """Tests for IngestionStats tracking."""

    def test_stats_tracking(self):
        """Test that stats are properly aggregated."""
        stats = IngestionStats()

        game1 = GameIngestionStats(
            game_id=100,
            players_fetched=12,
            players_inserted=10,
            players_updated=0,
            players_skipped=2,
        )
        game2 = GameIngestionStats(
            game_id=200,
            players_fetched=10,
            players_inserted=8,
            players_updated=1,
            players_skipped=1,
            errors=1,
        )

        stats.add_game_stats(game1)
        stats.add_game_stats(game2)

        assert stats.total_games_processed == 2
        assert stats.total_players_fetched == 22
        assert stats.total_players_inserted == 18
        assert stats.total_players_updated == 1
        assert stats.total_players_skipped == 3
        assert stats.total_errors == 1

    def test_stats_to_dict(self):
        """Test JSON serialization of stats."""
        stats = IngestionStats(total_games=5)
        d = stats.to_dict()

        assert d["total_games"] == 5
        assert "total_games_processed" in d
        assert "error_details" in d

    def test_stats_log_summary_does_not_raise(self):
        """Test log_summary doesn't raise on empty stats."""
        stats = IngestionStats()
        stats.log_summary()  # Should not raise


# ============================================================================
# Repository upsert_player_stats tests
# ============================================================================


class TestPlayerStatsRepository:
    """Tests for player_stats database operations."""

    def test_upsert_player_stats_insert(self, repo, sample_teams, sample_players, sample_games):
        """[T1] Test inserting new player stats."""
        stats_data = {
            "player_id": sample_players[0].id,
            "game_id": sample_games[0].id,
            "team_id": sample_teams["atl"].id,
            "minutes_played": 32.5,
            "points": 25,
            "rebounds": 8,
            "assists": 5,
            "steals": 2,
            "blocks": 1,
            "turnovers": 3,
            "fouls": 2,
            "fg_made": 10,
            "fg_attempted": 20,
            "three_pt_made": 3,
            "three_pt_attempted": 7,
        }

        record, action = repo.upsert_player_stats(stats_data)

        assert action == "inserted"
        assert record.points == 25
        assert record.rebounds == 8
        assert record.minutes_played == 32.5

    def test_upsert_player_stats_update(self, repo, sample_teams, sample_players, sample_games):
        """[T1] Test updating existing player stats."""
        stats_data = {
            "player_id": sample_players[0].id,
            "game_id": sample_games[0].id,
            "team_id": sample_teams["atl"].id,
            "points": 20,
        }

        repo.upsert_player_stats(stats_data)

        stats_data["points"] = 30
        record, action = repo.upsert_player_stats(stats_data)

        assert action == "updated"
        assert record.points == 30

    def test_unique_constraint_player_game(self, repo, sample_teams, sample_players, sample_games):
        """[T1] Test unique constraint on (player_id, game_id)."""
        stats_data = {
            "player_id": sample_players[0].id,
            "game_id": sample_games[0].id,
            "team_id": sample_teams["atl"].id,
            "points": 20,
        }

        repo.upsert_player_stats(stats_data)
        repo.upsert_player_stats(stats_data)

        # Count should be 1, not 2
        with repo.get_session() as session:
            count = (
                session.query(PlayerStatRecord)
                .filter_by(
                    player_id=sample_players[0].id,
                    game_id=sample_games[0].id,
                )
                .count()
            )
        assert count == 1


# ============================================================================
# BoxscoreIngester tests
# ============================================================================


class TestBoxscoreIngester:
    """Tests for BoxscoreIngester."""

    def test_ingester_dry_run_mode(self):
        """[T4] Test that dry-run mode works correctly."""
        ingester = BoxscoreIngester(
            season=2024,
            dry_run=True,
        )

        assert ingester.repo is None
        assert ingester.dry_run is True

    def test_ingester_with_mock_data_dry_run(self):
        """[T4] Test ingester with mock mode + dry-run."""
        ingester = BoxscoreIngester(
            season=2024,
            dry_run=True,
            use_mock=True,
        )

        stats = ingester.ingest_all()

        # Dry run with no repo: _get_games_needing_boxscores returns []
        assert stats.total_games == 0
        assert stats.total_errors == 0

    def test_games_needing_boxscores_query(self, repo, sample_teams, sample_players, sample_games):
        """[T1] Test that query correctly identifies games without player_stats."""
        ingester = BoxscoreIngester(season=2024, dry_run=False)
        ingester.repo = repo

        games = ingester._get_games_needing_boxscores()

        # All 3 sample games should need boxscores (none have player_stats)
        assert len(games) == 3

    def test_games_with_stats_excluded(self, repo, sample_teams, sample_players, sample_games):
        """[T1] Test that games with existing player_stats are excluded."""
        # Add player_stats to the first game
        repo.upsert_player_stats(
            {
                "player_id": sample_players[0].id,
                "game_id": sample_games[0].id,
                "team_id": sample_teams["atl"].id,
                "points": 20,
            }
        )

        ingester = BoxscoreIngester(season=2024, dry_run=False)
        ingester.repo = repo

        games = ingester._get_games_needing_boxscores()

        # Only 2 games should need boxscores
        assert len(games) == 2
        game_ids = [g.game_id for g in games]
        assert sample_games[0].game_id not in game_ids

    def test_resolve_player_id(self, repo, sample_teams, sample_players):
        """[T2] Test resolving API player_id to internal PK."""
        ingester = BoxscoreIngester(season=2024, dry_run=False)
        ingester.repo = repo

        # Known player
        result = ingester._resolve_player_id("2000")
        assert result == sample_players[0].id

        # Unknown player
        result = ingester._resolve_player_id("99999")
        assert result is None

    def test_resolve_team_id(self, repo, sample_teams):
        """[T2] Test resolving NBA API team_id to internal PK."""
        ingester = BoxscoreIngester(season=2024, dry_run=False)
        ingester.repo = repo

        # Mock the team_mapper to return "atl" for a known nba_api ID
        ingester.team_mapper = MagicMock()
        ingester.team_mapper.nba_id_to_abbr.return_value = "atl"

        result = ingester._resolve_team_id(1610612737)
        assert result == sample_teams["atl"].id

    def test_resolve_team_id_unknown(self, repo):
        """[T2] Test resolving unknown team ID returns None."""
        ingester = BoxscoreIngester(season=2024, dry_run=False)
        ingester.repo = repo

        ingester.team_mapper = MagicMock()
        ingester.team_mapper.nba_id_to_abbr.side_effect = ValueError("Unknown")

        result = ingester._resolve_team_id(9999999)
        assert result is None

    def test_skip_unknown_players(self, repo, sample_teams, sample_games):
        """[T3] Test that unknown players are skipped gracefully."""
        ingester = BoxscoreIngester(season=2024, dry_run=False, use_mock=False)
        ingester.repo = repo

        # Create mock boxscore with unknown player IDs
        mock_data = [
            {
                "player_id": "99999",  # Not in DB
                "team_id": 1610612737,
                "minutes_played": 30.0,
                "points": 20,
                "rebounds": 5,
                "assists": 3,
                "steals": 1,
                "blocks": 0,
                "turnovers": 2,
                "fouls": 3,
                "fg_made": 8,
                "fg_attempted": 15,
                "three_pt_made": 2,
                "three_pt_attempted": 5,
            }
        ]

        with patch.object(ingester.client, "get_boxscore_player_stats", return_value=mock_data):
            game_stats = ingester._ingest_game(sample_games[0])

        # Player should be skipped, not cause an error
        assert game_stats.players_skipped == 1
        assert game_stats.errors == 0

    def test_full_ingestion_with_mock(self, repo, sample_teams, sample_players, sample_games):
        """[T1] Test full ingestion flow with mock data."""
        ingester = BoxscoreIngester(season=2024, dry_run=False, use_mock=False)
        ingester.repo = repo

        # Create mock data that references known players
        mock_data = [
            {
                "player_id": str(sample_players[0].player_id),
                "team_id": 1610612737,  # Will be mapped to ATL
                "minutes_played": 30.0,
                "points": 25,
                "rebounds": 8,
                "assists": 5,
                "steals": 2,
                "blocks": 1,
                "turnovers": 3,
                "fouls": 2,
                "fg_made": 10,
                "fg_attempted": 20,
                "three_pt_made": 3,
                "three_pt_attempted": 7,
            }
        ]

        ingester.team_mapper = MagicMock()
        ingester.team_mapper.nba_id_to_abbr.return_value = "atl"

        with patch.object(ingester.client, "get_boxscore_player_stats", return_value=mock_data):
            stats = ingester.ingest_all()

        assert stats.total_games == 3
        assert stats.total_games_processed == 3
        assert stats.total_players_inserted == 3  # 1 player x 3 games
        assert stats.total_errors == 0

    def test_batch_size_limits_games(self, repo, sample_teams, sample_players, sample_games):
        """[T4] Test that batch_size limits the number of games processed."""
        ingester = BoxscoreIngester(season=2024, dry_run=False, use_mock=False, batch_size=2)
        ingester.repo = repo

        mock_data = []  # Empty boxscore (no matching players)

        with patch.object(ingester.client, "get_boxscore_player_stats", return_value=mock_data):
            stats = ingester.ingest_all()

        # Should only process 2 of 3 games
        assert stats.total_games == 3
        assert stats.total_games_processed == 2
        assert stats.total_games_skipped == 1

    def test_ingester_handles_api_error_gracefully(
        self, repo, sample_teams, sample_players, sample_games
    ):
        """[T3] Test that API errors are handled without crashing."""
        ingester = BoxscoreIngester(season=2024, dry_run=False, use_mock=False)
        ingester.repo = repo

        def mock_failure(*args, **kwargs):
            raise Exception("API timeout")

        with patch.object(ingester.client, "get_boxscore_player_stats", side_effect=mock_failure):
            stats = ingester.ingest_all()

        # Should have processed all games but with errors
        assert stats.total_games_processed == 3
        assert stats.total_errors == 3
        assert len(stats.error_details) == 3

    def test_upsert_no_duplicates(self, repo, sample_teams, sample_players, sample_games):
        """[T1] Test that running ingestion twice doesn't create duplicate rows."""
        ingester = BoxscoreIngester(season=2024, dry_run=False, use_mock=False)
        ingester.repo = repo

        mock_data = [
            {
                "player_id": str(sample_players[0].player_id),
                "team_id": 1610612737,
                "minutes_played": 30.0,
                "points": 25,
                "rebounds": 8,
                "assists": 5,
                "steals": 2,
                "blocks": 1,
                "turnovers": 3,
                "fouls": 2,
                "fg_made": 10,
                "fg_attempted": 20,
                "three_pt_made": 3,
                "three_pt_attempted": 7,
            }
        ]

        ingester.team_mapper = MagicMock()
        ingester.team_mapper.nba_id_to_abbr.return_value = "atl"

        # First run
        with patch.object(ingester.client, "get_boxscore_player_stats", return_value=mock_data):
            stats1 = ingester.ingest_all()

        assert stats1.total_players_inserted == 3

        # Second run — games now have stats, so should find 0 games needing boxscores
        ingester.stats = IngestionStats()
        with patch.object(ingester.client, "get_boxscore_player_stats", return_value=mock_data):
            stats2 = ingester.ingest_all()

        assert stats2.total_games == 0
        assert stats2.total_games_processed == 0


# ============================================================================
# get_current_season tests
# ============================================================================


class TestGetCurrentSeason:
    """Tests for get_current_season."""

    def test_season_from_env(self, monkeypatch):
        """Test SEASON env variable is respected."""
        monkeypatch.setenv("SEASON", "2023")
        assert get_current_season() == 2023

    def test_invalid_env_falls_back(self, monkeypatch):
        """Test invalid SEASON env falls back to date-based."""
        monkeypatch.setenv("SEASON", "bad")
        season = get_current_season()
        assert 2020 <= season <= 2030

    def test_no_env_uses_date(self, monkeypatch):
        """Test missing SEASON env uses date-based detection."""
        monkeypatch.delenv("SEASON", raising=False)
        season = get_current_season()
        assert 2020 <= season <= 2030
