"""
Unit tests for injury report ingestion.

Acceptance Criteria Tests:
- [T1] Ingest injury reports for all 30 NBA teams
- [T2] Store player_id, status, description, date for each injury
- [T3] Detect and log diffs (new injuries, status changes, recoveries)
- [T4] Normalize status: "Out"/"Suspended" → "Sidelined", "Questionable"/"GTD" → "GTD"
"""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from scripts.ingest.injuries import (
    IngestionStats,
    InjuryIngester,
    TeamIngestionStats,
    generate_mock_injuries,
    normalize_status,
    parse_injury_data,
)
from src.db.repository import DatabaseRepository
from src.db.schema import InjuryRecord
from src.teams import get_team_abbreviations


def _create_nba_api_mock_injuries(team_abbr: str, num_injuries: int = 3) -> list[dict]:
    """Create mock injury data in nbainjuries format.

    Args:
        team_abbr: Team abbreviation
        num_injuries: Number of injuries to generate

    Returns:
        List of injury dicts in nbainjuries format
    """
    # Use team-specific offset for unique player names
    team_offset = sum(ord(c) for c in team_abbr) * 10

    injuries = []
    statuses = ["Sidelined", "GTD", "Sidelined", "GTD"]
    descriptions = ["Knee", "Ankle", "Back", "Rest"]

    for i in range(num_injuries):
        injuries.append({
            "player_name": f"{team_abbr.upper()} Injured Player {i + 1}",
            "team_abbr": team_abbr.lower(),
            "status": statuses[i % len(statuses)],
            "description": descriptions[i % len(descriptions)],
            "injury_date": datetime.now(),
            "player_id": None,  # nbainjuries doesn't provide player_id
        })

    return injuries


class TestStatusNormalization:
    """Tests for T4: Status normalization."""

    def test_normalize_out_to_sidelined(self):
        """[T4] 'Out' should normalize to 'Sidelined'."""
        assert normalize_status("Out") == "Sidelined"
        assert normalize_status("out") == "Sidelined"
        assert normalize_status("OUT") == "Sidelined"

    def test_normalize_suspended_to_sidelined(self):
        """[T4] 'Suspended' should normalize to 'Sidelined'."""
        assert normalize_status("Suspended") == "Sidelined"
        assert normalize_status("suspended") == "Sidelined"

    def test_normalize_injured_to_sidelined(self):
        """[T4] 'Injured' and similar should normalize to 'Sidelined'."""
        assert normalize_status("Injured") == "Sidelined"
        assert normalize_status("Inactive") == "Sidelined"
        assert normalize_status("Sidelined") == "Sidelined"

    def test_normalize_gtd_to_gtd(self):
        """[T4] 'GTD' and variations should normalize to 'GTD'."""
        assert normalize_status("GTD") == "GTD"
        assert normalize_status("gtd") == "GTD"
        assert normalize_status("Game-Time Decision") == "GTD"
        assert normalize_status("game time decision") == "GTD"

    def test_normalize_questionable_to_gtd(self):
        """[T4] 'Questionable' should normalize to 'GTD'."""
        assert normalize_status("Questionable") == "GTD"
        assert normalize_status("questionable") == "GTD"

    def test_normalize_doubtful_to_gtd(self):
        """[T4] 'Doubtful' should normalize to 'GTD'."""
        assert normalize_status("Doubtful") == "GTD"
        assert normalize_status("doubtful") == "GTD"

    def test_normalize_probable_to_gtd(self):
        """[T4] 'Probable' should normalize to 'GTD'."""
        assert normalize_status("Probable") == "GTD"

    def test_normalize_day_to_day_to_gtd(self):
        """[T4] 'Day-to-Day' variations should normalize to 'GTD'."""
        assert normalize_status("Day-to-Day") == "GTD"
        assert normalize_status("day to day") == "GTD"

    def test_normalize_none_defaults_to_sidelined(self):
        """[T4] None/empty status should default to 'Sidelined'."""
        assert normalize_status(None) == "Sidelined"
        assert normalize_status("") == "Sidelined"

    def test_normalize_unknown_status_defaults_to_gtd(self):
        """[T4] Unknown status should default to 'GTD' (uncertain)."""
        assert normalize_status("Unknown") == "GTD"
        assert normalize_status("TBD") == "GTD"

    def test_normalize_handles_whitespace(self):
        """[T4] Status normalization should handle leading/trailing whitespace."""
        assert normalize_status("  Out  ") == "Sidelined"
        assert normalize_status("\tGTD\n") == "GTD"


class TestInjuryDataParsing:
    """Tests for T2: Injury data field parsing."""

    def test_parse_injury_basic_fields(self):
        """[T2] Test parsing basic injury fields."""
        raw = {
            "player_id": 123,
            "player_name": "LeBron James",
            "status": "Out",
            "description": "Ankle sprain",
            "date": "2025-01-15",
        }

        result = parse_injury_data(raw)

        assert result is not None
        assert result["player_id"] == 123
        assert result["player_name"] == "LeBron James"
        assert result["status"] == "Sidelined"  # Normalized
        assert result["description"] == "Ankle sprain"
        assert result["injury_date"] is not None

    def test_parse_injury_alternate_id_field(self):
        """[T2] Test parsing with 'id' instead of 'player_id'."""
        raw = {
            "id": 456,
            "player_name": "Stephen Curry",
            "status": "GTD",
        }

        result = parse_injury_data(raw)

        assert result is not None
        assert result["player_id"] == 456

    def test_parse_injury_alternate_name_field(self):
        """[T2] Test parsing with 'name' or 'full_name' instead of 'player_name'."""
        raw1 = {"player_id": 1, "name": "Player A", "status": "Out"}
        result1 = parse_injury_data(raw1)
        assert result1["player_name"] == "Player A"

        raw2 = {"player_id": 2, "full_name": "Player B", "status": "Out"}
        result2 = parse_injury_data(raw2)
        assert result2["player_name"] == "Player B"

    def test_parse_injury_split_name(self):
        """[T2] Test parsing with first_name + last_name."""
        raw = {
            "player_id": 789,
            "first_name": "Kevin",
            "last_name": "Durant",
            "status": "Questionable",
        }

        result = parse_injury_data(raw)

        assert result is not None
        assert result["player_name"] == "Kevin Durant"

    def test_parse_injury_alternate_status_field(self):
        """[T2] Test parsing with 'injury_status' instead of 'status'."""
        raw = {
            "player_id": 111,
            "player_name": "Test Player",
            "injury_status": "Doubtful",
        }

        result = parse_injury_data(raw)
        assert result["status"] == "GTD"  # Normalized from Doubtful

    def test_parse_injury_alternate_description_fields(self):
        """[T2] Test parsing description from various field names."""
        raw1 = {"player_id": 1, "player_name": "P1", "status": "Out", "injury": "Knee"}
        result1 = parse_injury_data(raw1)
        assert result1["description"] == "Knee"

        raw2 = {"player_id": 2, "player_name": "P2", "status": "Out", "injury_type": "Back"}
        result2 = parse_injury_data(raw2)
        assert result2["description"] == "Back"

    def test_parse_injury_description_nullable(self):
        """[T2] Test that description can be null."""
        raw = {"player_id": 1, "player_name": "Player", "status": "Out"}
        result = parse_injury_data(raw)
        assert result["description"] is None

    def test_parse_injury_missing_required_fields(self):
        """[T2] Test that missing required fields return None."""
        # Missing player_id
        raw_no_id = {"player_name": "Test Player", "status": "Out"}
        assert parse_injury_data(raw_no_id) is None

        # Missing player_name
        raw_no_name = {"player_id": 100, "status": "Out"}
        assert parse_injury_data(raw_no_name) is None

    def test_parse_injury_invalid_id(self):
        """[T2] Test handling of invalid id values."""
        raw = {"player_id": "invalid", "player_name": "Test", "status": "Out"}
        assert parse_injury_data(raw) is None

    def test_parse_injury_date_formats(self):
        """[T2] Test parsing various date formats."""
        # ISO format
        raw1 = {"player_id": 1, "player_name": "P1", "status": "Out", "date": "2025-01-15"}
        result1 = parse_injury_data(raw1)
        assert result1["injury_date"].date() == datetime(2025, 1, 15).date()

        # ISO format with time
        raw2 = {"player_id": 2, "player_name": "P2", "status": "Out", "date": "2025-01-15T14:30:00"}
        result2 = parse_injury_data(raw2)
        assert result2["injury_date"] is not None

    def test_parse_injury_truncates_description(self):
        """[T2] Test that long descriptions are truncated."""
        long_desc = "A" * 300  # 300 characters
        raw = {"player_id": 1, "player_name": "P1", "status": "Out", "description": long_desc}
        result = parse_injury_data(raw)
        assert len(result["description"]) == 255


class TestInjuryRepository:
    """Tests for T3: Diff detection via repository operations."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_insert_new_injury(self, repo):
        """[T3] Test inserting a new injury record."""
        injury_data = {
            "player_id": 123,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "status": "Sidelined",
            "description": "Knee",
        }

        injury, action = repo.upsert_injury(injury_data)

        assert action == "inserted"
        assert injury.player_id == 123
        assert injury.active is True
        assert injury.resolved_at is None

    def test_update_existing_injury_status(self, repo):
        """[T3] Test updating injury status triggers 'updated' action."""
        injury_data = {
            "player_id": 123,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "status": "Sidelined",
            "description": "Knee",
        }

        # Insert
        repo.upsert_injury(injury_data)

        # Update status
        injury_data["status"] = "GTD"
        injury, action = repo.upsert_injury(injury_data)

        assert action == "updated"
        assert injury.status == "GTD"

    def test_update_existing_injury_description(self, repo):
        """[T3] Test updating injury description triggers 'updated' action."""
        injury_data = {
            "player_id": 123,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "status": "Sidelined",
            "description": "Knee",
        }

        repo.upsert_injury(injury_data)

        injury_data["description"] = "ACL Tear"
        injury, action = repo.upsert_injury(injury_data)

        assert action == "updated"
        assert injury.description == "ACL Tear"

    def test_no_change_same_data(self, repo):
        """[T3] Test that same data returns 'no_change'."""
        injury_data = {
            "player_id": 123,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "status": "Sidelined",
            "description": "Knee",
        }

        repo.upsert_injury(injury_data)
        injury, action = repo.upsert_injury(injury_data)

        assert action == "no_change"

    def test_resolve_missing_injuries(self, repo):
        """[T3] Test resolving injuries when player is no longer in list."""
        # Insert 3 injuries for a team
        for i in range(3):
            repo.upsert_injury(
                {
                    "player_id": 100 + i,
                    "player_name": f"Player {i}",
                    "team_abbr": "bos",
                    "status": "Sidelined",
                }
            )

        # Verify 3 active injuries
        active = repo.get_active_injuries_by_team("bos")
        assert len(active) == 3

        # Player 101 recovered - only 100 and 102 still injured
        resolved_count = repo.resolve_missing_injuries("bos", [100, 102])

        assert resolved_count == 1

        # Verify 2 active injuries remain
        active = repo.get_active_injuries_by_team("bos")
        assert len(active) == 2
        player_ids = {i.player_id for i in active}
        assert player_ids == {100, 102}

    def test_resolved_injury_has_resolved_at(self, repo):
        """[T3] Test that resolved injuries have resolved_at timestamp."""
        repo.upsert_injury(
            {
                "player_id": 100,
                "player_name": "Injured Player",
                "team_abbr": "bos",
                "status": "Sidelined",
            }
        )

        resolved_time = datetime(2025, 2, 1, 12, 0, 0)
        repo.resolve_missing_injuries("bos", [], resolved_at=resolved_time)

        # Get all injuries (including inactive)
        with repo.get_session() as session:
            injury = session.query(InjuryRecord).filter_by(player_id=100).first()
            assert injury.active is False
            assert injury.resolved_at == resolved_time

    def test_get_active_injuries_by_team(self, repo):
        """[T3] Test getting active injuries filtered by team."""
        # Add injuries to different teams
        repo.upsert_injury(
            {"player_id": 1, "player_name": "P1", "team_abbr": "bos", "status": "Sidelined"}
        )
        repo.upsert_injury(
            {"player_id": 2, "player_name": "P2", "team_abbr": "bos", "status": "GTD"}
        )
        repo.upsert_injury(
            {"player_id": 3, "player_name": "P3", "team_abbr": "lal", "status": "Sidelined"}
        )

        bos_injuries = repo.get_active_injuries_by_team("bos")
        lal_injuries = repo.get_active_injuries_by_team("lal")

        assert len(bos_injuries) == 2
        assert len(lal_injuries) == 1

    def test_get_all_active_injuries(self, repo):
        """[T3] Test getting all active injuries across teams."""
        repo.upsert_injury(
            {"player_id": 1, "player_name": "P1", "team_abbr": "bos", "status": "Sidelined"}
        )
        repo.upsert_injury(
            {"player_id": 2, "player_name": "P2", "team_abbr": "lal", "status": "GTD"}
        )
        repo.upsert_injury(
            {"player_id": 3, "player_name": "P3", "team_abbr": "gs", "status": "Sidelined"}
        )

        all_injuries = repo.get_all_active_injuries()

        assert len(all_injuries) == 3

    def test_count_injuries(self, repo):
        """[T3] Test counting total and active injuries."""
        repo.upsert_injury(
            {"player_id": 1, "player_name": "P1", "team_abbr": "bos", "status": "Sidelined"}
        )
        repo.upsert_injury(
            {"player_id": 2, "player_name": "P2", "team_abbr": "bos", "status": "GTD"}
        )

        # Resolve one
        repo.resolve_missing_injuries("bos", [1])

        assert repo.count_injuries(active_only=False) == 2
        assert repo.count_injuries(active_only=True) == 1


class TestMockInjuryData:
    """Tests for mock injury data generation."""

    def test_mock_injuries_generates_data(self):
        """Test that mock injuries generates valid data."""
        injuries = generate_mock_injuries("bos")

        assert "injuries" in injuries
        assert len(injuries["injuries"]) >= 2  # 2-4 injuries per team

        for injury in injuries["injuries"]:
            assert "player_id" in injury
            assert "player_name" in injury
            assert "status" in injury
            assert "description" in injury

    def test_mock_injuries_different_teams(self):
        """Test that different teams get different mock data."""
        bos_injuries = generate_mock_injuries("bos")
        lal_injuries = generate_mock_injuries("lal")

        # Player IDs should be different
        bos_ids = {i["player_id"] for i in bos_injuries["injuries"]}
        lal_ids = {i["player_id"] for i in lal_injuries["injuries"]}

        assert bos_ids.isdisjoint(lal_ids)


class TestIngestionStats:
    """Tests for ingestion statistics tracking."""

    def test_stats_accumulation(self):
        """Test that stats properly accumulate across teams."""
        stats = IngestionStats()

        team1 = TeamIngestionStats(
            team_abbr="bos",
            injuries_fetched=5,
            injuries_inserted=3,
            injuries_updated=1,
            injuries_resolved=1,
        )
        team2 = TeamIngestionStats(
            team_abbr="lal",
            injuries_fetched=3,
            injuries_inserted=2,
            injuries_updated=1,
            injuries_resolved=0,
        )

        stats.add_team_stats(team1)
        stats.add_team_stats(team2)

        assert stats.total_teams == 2
        assert stats.total_injuries_fetched == 8
        assert stats.total_injuries_inserted == 5
        assert stats.total_injuries_updated == 2
        assert stats.total_injuries_resolved == 1

    def test_stats_to_dict(self):
        """Test stats serialization to dict."""
        stats = IngestionStats()
        stats.total_teams = 30
        stats.total_injuries_fetched = 90
        stats.total_errors = 0

        result = stats.to_dict()

        assert result["total_teams"] == 30
        assert result["total_injuries_fetched"] == 90
        assert "error_details" in result


class TestIngesterIntegration:
    """Integration tests for InjuryIngester."""

    def test_ingester_with_mock_data_dry_run(self):
        """Test ingester in dry-run mode with mock data."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=True,
        )

        # Patch to use only 2 teams for faster test
        with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos", "lal"]):
            stats = ingester.ingest_all()

        assert stats.total_teams == 2
        assert stats.total_injuries_fetched >= 4  # At least 2 per team
        assert stats.total_errors == 0

    def test_ingester_full_mock_with_database(self):
        """Test full ingestion with mock data and real database."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = InjuryIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=True,
        )
        ingester.repo = repo

        # Run with just 3 teams for speed
        with patch(
            "scripts.ingest.injuries.get_team_abbreviations", return_value=["bos", "lal", "gs"]
        ):
            stats = ingester.ingest_all()

        assert stats.total_teams == 3
        assert stats.total_errors == 0

        # Verify database
        total_active = repo.count_injuries(active_only=True)
        assert total_active == stats.total_injuries_inserted

    def test_ingester_processes_all_30_teams(self):
        """[T1] Test that ingester processes all 30 teams."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=True,
        )

        stats = ingester.ingest_all()

        assert stats.total_teams == 30
        assert len(stats.team_stats) == 30

        # Verify all team abbreviations were processed
        processed_teams = set(stats.team_stats.keys())
        expected_teams = set(get_team_abbreviations())
        assert processed_teams == expected_teams

    def test_ingester_diff_detection_new_injury(self):
        """[T3] Test that ingester detects new injuries."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = InjuryIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=True,
        )
        ingester.repo = repo

        with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
            stats = ingester.ingest_all()

        # First run should insert all as new
        assert stats.total_injuries_inserted > 0
        assert stats.total_injuries_updated == 0

    def test_ingester_diff_detection_recovery(self):
        """[T3] Test that ingester detects player recovery (resolved injuries)."""
        repo = DatabaseRepository("sqlite:///:memory:")

        # Pre-populate with injuries
        repo.upsert_injury(
            {
                "player_id": 999,
                "player_name": "Previously Injured",
                "team_abbr": "bos",
                "status": "Sidelined",
            }
        )

        ingester = InjuryIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=True,
        )
        ingester.repo = repo

        # Mock fetch returns different players (player 999 recovered)
        def mock_fetch(team_abbr):
            if team_abbr == "bos":
                return [{"player_id": 500, "player_name": "New Injury", "status": "Out"}]
            return []

        with patch.object(ingester, "_fetch_injuries", mock_fetch):
            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats = ingester.ingest_all()

        # Player 999 should be resolved
        assert stats.total_injuries_resolved >= 1


class TestEdgeCases:
    """Edge case tests."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_same_player_multiple_teams(self, repo):
        """Test handling of same player injured on multiple teams (trade scenario)."""
        # Player starts injured on BOS
        repo.upsert_injury(
            {
                "player_id": 100,
                "player_name": "Traded Player",
                "team_abbr": "bos",
                "status": "Sidelined",
            }
        )

        # Player traded to LAL, still injured
        repo.upsert_injury(
            {
                "player_id": 100,
                "player_name": "Traded Player",
                "team_abbr": "lal",
                "status": "Sidelined",
            }
        )

        # Should have 2 separate injury records
        bos_injuries = repo.get_active_injuries_by_team("bos")
        lal_injuries = repo.get_active_injuries_by_team("lal")

        assert len(bos_injuries) == 1
        assert len(lal_injuries) == 1

    def test_reinjury_after_recovery(self, repo):
        """Test that a player can be re-injured after recovery."""
        # Initial injury
        repo.upsert_injury(
            {
                "player_id": 100,
                "player_name": "Fragile Player",
                "team_abbr": "bos",
                "status": "Sidelined",
                "description": "Knee",
            }
        )

        # Recovery
        repo.resolve_missing_injuries("bos", [])

        # Re-injury with different description
        repo.upsert_injury(
            {
                "player_id": 100,
                "player_name": "Fragile Player",
                "team_abbr": "bos",
                "status": "Sidelined",
                "description": "Hamstring",
            }
        )

        # Should have 2 total injury records (1 resolved, 1 active)
        assert repo.count_injuries(active_only=False) == 2
        assert repo.count_injuries(active_only=True) == 1

        # Active injury should have new description
        active = repo.get_active_injuries_by_team("bos")
        assert len(active) == 1
        assert active[0].description == "Hamstring"

    def test_team_abbr_case_insensitive(self, repo):
        """Test that team abbreviation is stored lowercase."""
        repo.upsert_injury(
            {
                "player_id": 100,
                "player_name": "Test Player",
                "team_abbr": "BOS",  # Uppercase
                "status": "Sidelined",
            }
        )

        # Should find with lowercase search
        injuries = repo.get_active_injuries_by_team("bos")
        assert len(injuries) == 1

    def test_empty_injuries_response(self, repo):
        """Test handling of team with no injuries."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=False,
        )
        ingester.repo = repo

        # Pre-populate with an injury
        repo.upsert_injury(
            {
                "player_id": 100,
                "player_name": "Was Injured",
                "team_abbr": "bos",
                "status": "Sidelined",
            }
        )

        # Mock empty response
        with patch.object(ingester, "_fetch_injuries", return_value=[]):
            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats = ingester.ingest_all()

        # All injuries should be resolved
        assert stats.total_injuries_resolved == 1
        assert repo.count_injuries(active_only=True) == 0


class TestApiResponseParsing:
    """Tests for API response structure parsing: team.report[]."""

    def test_fetch_injuries_parses_team_report_structure(self):
        """Test that _fetch_injuries correctly parses team.report[] structure."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Simulated actual StatPal API response structure
        team_report_response = {
            "team": {
                "report": [
                    {
                        "player_id": 100,
                        "player_name": "LeBron James",
                        "status": "Out",
                        "description": "Ankle sprain",
                        "date": "2025-01-20",
                    },
                    {
                        "player_id": 101,
                        "player_name": "Anthony Davis",
                        "status": "GTD",
                        "description": "Knee soreness",
                        "date": "2025-01-20",
                    },
                ]
            }
        }

        with patch.object(
            ingester.client, "get_injuries_by_abbr", return_value=team_report_response
        ):
            injuries = ingester._fetch_injuries("lal")

        assert len(injuries) == 2
        assert injuries[0]["player_name"] == "LeBron James"
        assert injuries[1]["player_name"] == "Anthony Davis"

    def test_fetch_injuries_falls_back_to_injuries_key(self):
        """Test backward compatibility with 'injuries' key."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Old format with 'injuries' key
        fallback_response = {
            "injuries": [
                {"player_id": 200, "player_name": "Player 1", "status": "Out"},
                {"player_id": 201, "player_name": "Player 2", "status": "GTD"},
            ]
        }

        with patch.object(ingester.client, "get_injuries_by_abbr", return_value=fallback_response):
            injuries = ingester._fetch_injuries("bos")

        assert len(injuries) == 2

    def test_fetch_injuries_falls_back_to_players_key(self):
        """Test backward compatibility with 'players' key."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Old format with 'players' key
        fallback_response = {
            "players": [
                {"player_id": 300, "player_name": "Player 3", "status": "Questionable"},
            ]
        }

        with patch.object(ingester.client, "get_injuries_by_abbr", return_value=fallback_response):
            injuries = ingester._fetch_injuries("gs")

        assert len(injuries) == 1

    def test_fetch_injuries_team_report_takes_priority(self):
        """Test that team.report[] structure takes priority over fallback keys."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Response with both structures - team.report[] should win
        mixed_response = {
            "team": {
                "report": [
                    {"player_id": 400, "player_name": "Primary Injury", "status": "Out"},
                ]
            },
            "injuries": [
                {"player_id": 401, "player_name": "Fallback Injury 1", "status": "GTD"},
                {"player_id": 402, "player_name": "Fallback Injury 2", "status": "Out"},
            ],
        }

        with patch.object(ingester.client, "get_injuries_by_abbr", return_value=mixed_response):
            injuries = ingester._fetch_injuries("chi")

        # Should use team.report[] (1 injury) not injuries (2 injuries)
        assert len(injuries) == 1
        assert injuries[0]["player_name"] == "Primary Injury"

    def test_fetch_injuries_handles_empty_team_report(self):
        """Test handling of empty team.report[] falls back to other keys."""
        ingester = InjuryIngester(
            season=2025,
            dry_run=True,
            interval_seconds=0,
            use_mock=False,
        )

        # Empty team.report[] should fall back
        empty_team_response = {
            "team": {
                "report": []
            },
            "injuries": [
                {"player_id": 500, "player_name": "Fallback Injury", "status": "Out"},
            ],
        }

        with patch.object(ingester.client, "get_injuries_by_abbr", return_value=empty_team_response):
            injuries = ingester._fetch_injuries("mia")

        # Should fall back to 'injuries' key since team.report is empty
        assert len(injuries) == 1
        assert injuries[0]["player_name"] == "Fallback Injury"

    def test_full_ingestion_with_team_report_structure(self):
        """Integration test: full ingestion with team.report[] structure."""
        repo = DatabaseRepository("sqlite:///:memory:")

        ingester = InjuryIngester(
            season=2025,
            dry_run=False,
            interval_seconds=0,
            use_mock=False,
        )
        ingester.repo = repo

        team_report_response = {
            "team": {
                "report": [
                    {"player_id": 1, "player_name": "Injured Star", "status": "Out"},
                    {"player_id": 2, "player_name": "Questionable Player", "status": "GTD"},
                ]
            }
        }

        with patch.object(
            ingester.client, "get_injuries_by_abbr", return_value=team_report_response
        ):
            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats = ingester.ingest_all()

        assert stats.total_teams == 1
        assert stats.total_injuries_fetched == 2
        assert stats.total_injuries_inserted == 2
        assert stats.total_errors == 0

        # Verify in database
        active = repo.get_active_injuries_by_team("bos")
        assert len(active) == 2


class TestInjuryRecordSchema:

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_injury_record_has_required_fields(self, repo):
        """[T2] Test that injury record stores all required fields."""
        detected_time = datetime(2025, 1, 15, 10, 0, 0)
        injury_date = datetime(2025, 1, 14)

        repo.upsert_injury(
            {
                "player_id": 123,
                "player_name": "Test Player",
                "team_abbr": "bos",
                "status": "Sidelined",
                "description": "Knee sprain",
                "injury_date": injury_date,
            },
            detected_at=detected_time,
        )

        with repo.get_session() as session:
            injury = session.query(InjuryRecord).filter_by(player_id=123).first()

            assert injury.player_id == 123
            assert injury.player_name == "Test Player"
            assert injury.team_abbr == "bos"
            assert injury.status == "Sidelined"
            assert injury.description == "Knee sprain"
            assert injury.injury_date == injury_date
            assert injury.detected_at == detected_time
            assert injury.active is True
            assert injury.resolved_at is None


class TestNbaApiSource:
    """Tests for nba_api injury source (nbainjuries package)."""

    @pytest.fixture
    def repo(self):
        """Create repository with in-memory database."""
        return DatabaseRepository("sqlite:///:memory:")

    def test_nba_api_source_initializes_injury_client(self):
        """Test that nba_api source initializes InjuryClient."""
        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            ingester = InjuryIngester(
                season=2025,
                dry_run=True,
                interval_seconds=0,
                source="nba_api",
            )

            MockInjuryClient.assert_called_once()
            assert ingester.injury_client is not None
            assert ingester.client is None  # StatPalClient not initialized

    def test_nba_api_source_fetches_injuries_for_team(self):
        """Test that nba_api source fetches injuries for a team."""
        mock_injuries = _create_nba_api_mock_injuries("bos", num_injuries=3)

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.return_value = mock_injuries
            MockInjuryClient.return_value = mock_client

            ingester = InjuryIngester(
                season=2025,
                dry_run=True,
                interval_seconds=0,
                source="nba_api",
            )

            injuries = ingester._fetch_injuries("bos")

            assert len(injuries) == 3
            # nba_api source should generate player_id from name hash
            for inj in injuries:
                assert "player_id" in inj
                assert inj["player_id"] is not None
                assert isinstance(inj["player_id"], int)

    def test_nba_api_source_generates_stable_player_ids(self):
        """Test that player_id generation is deterministic."""
        mock_injuries = _create_nba_api_mock_injuries("bos", num_injuries=2)

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.return_value = mock_injuries
            MockInjuryClient.return_value = mock_client

            ingester = InjuryIngester(
                season=2025,
                dry_run=True,
                interval_seconds=0,
                source="nba_api",
            )

            injuries1 = ingester._fetch_injuries("bos")
            injuries2 = ingester._fetch_injuries("bos")

            # Same player name should generate same ID
            for i in range(len(injuries1)):
                assert injuries1[i]["player_id"] == injuries2[i]["player_id"]

    def test_nba_api_source_full_ingestion_dry_run(self):
        """Test full ingestion with nba_api source in dry-run mode."""
        mock_injuries = {
            "bos": _create_nba_api_mock_injuries("bos", num_injuries=3),
            "lal": _create_nba_api_mock_injuries("lal", num_injuries=2),
        }

        def mock_get_team_injuries(team_abbr):
            return mock_injuries.get(team_abbr, [])

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.side_effect = mock_get_team_injuries
            MockInjuryClient.return_value = mock_client

            ingester = InjuryIngester(
                season=2025,
                dry_run=True,
                interval_seconds=0,
                source="nba_api",
            )

            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos", "lal"]):
                stats = ingester.ingest_all()

            assert stats.total_teams == 2
            assert stats.total_injuries_fetched == 5  # 3 + 2
            assert stats.total_errors == 0

    def test_nba_api_source_full_ingestion_with_database(self, repo):
        """Test full ingestion with nba_api source and real database."""
        mock_injuries = {
            "bos": _create_nba_api_mock_injuries("bos", num_injuries=2),
            "lal": _create_nba_api_mock_injuries("lal", num_injuries=1),
        }

        def mock_get_team_injuries(team_abbr):
            return mock_injuries.get(team_abbr, [])

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.side_effect = mock_get_team_injuries
            MockInjuryClient.return_value = mock_client

            ingester = InjuryIngester(
                season=2025,
                dry_run=False,
                interval_seconds=0,
                source="nba_api",
            )
            ingester.repo = repo

            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos", "lal"]):
                stats = ingester.ingest_all()

            assert stats.total_teams == 2
            assert stats.total_injuries_inserted == 3  # 2 + 1

            # Verify database
            bos_injuries = repo.get_active_injuries_by_team("bos")
            lal_injuries = repo.get_active_injuries_by_team("lal")
            assert len(bos_injuries) == 2
            assert len(lal_injuries) == 1

    def test_nba_api_source_upsert_no_duplicates(self, repo):
        """Test that running twice doesn't create duplicates."""
        mock_injuries = _create_nba_api_mock_injuries("bos", num_injuries=2)

        def mock_get_team_injuries(team_abbr):
            return mock_injuries if team_abbr == "bos" else []

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.side_effect = mock_get_team_injuries
            MockInjuryClient.return_value = mock_client

            # First run
            ingester1 = InjuryIngester(
                season=2025,
                dry_run=False,
                interval_seconds=0,
                source="nba_api",
            )
            ingester1.repo = repo

            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats1 = ingester1.ingest_all()

            assert stats1.total_injuries_inserted == 2

            # Second run with same data - should update or no_change, not insert
            ingester2 = InjuryIngester(
                season=2025,
                dry_run=False,
                interval_seconds=0,
                source="nba_api",
            )
            ingester2.repo = repo

            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats2 = ingester2.ingest_all()

            # Same number of injuries, no new inserts
            assert stats2.total_injuries_fetched == 2
            assert stats2.total_injuries_inserted == 0
            # Should be updated or no_change
            assert stats2.total_injuries_updated + stats2.total_errors == 2 or \
                   stats2.total_injuries_updated == 0  # no_change not tracked in stats

            # Total in DB should still be 2
            total_active = repo.count_injuries(active_only=True)
            assert total_active == 2

    def test_nba_api_source_handles_status_normalization(self, repo):
        """Test that nba_api injuries have properly normalized status."""
        mock_injuries = [
            {
                "player_name": "Test Player 1",
                "team_abbr": "bos",
                "status": "Sidelined",  # Already normalized by InjuryClient
                "description": "Knee",
                "injury_date": datetime.now(),
                "player_id": None,
            },
            {
                "player_name": "Test Player 2",
                "team_abbr": "bos",
                "status": "GTD",  # Already normalized by InjuryClient
                "description": "Back",
                "injury_date": datetime.now(),
                "player_id": None,
            },
        ]

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.return_value = mock_injuries
            MockInjuryClient.return_value = mock_client

            ingester = InjuryIngester(
                season=2025,
                dry_run=False,
                interval_seconds=0,
                source="nba_api",
            )
            ingester.repo = repo

            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats = ingester.ingest_all()

            assert stats.total_injuries_inserted == 2

            # Verify status values in database
            injuries = repo.get_active_injuries_by_team("bos")
            statuses = {i.status for i in injuries}
            assert statuses == {"Sidelined", "GTD"}

    def test_nba_api_source_recovery_detection(self, repo):
        """Test that resolved injuries are detected when player recovers."""
        # Pre-populate with an injury
        repo.upsert_injury({
            "player_id": 999999,
            "player_name": "Previously Injured",
            "team_abbr": "bos",
            "status": "Sidelined",
        })

        # Mock returns different players (player 999999 recovered)
        mock_injuries = _create_nba_api_mock_injuries("bos", num_injuries=1)

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.return_value = mock_injuries
            MockInjuryClient.return_value = mock_client

            ingester = InjuryIngester(
                season=2025,
                dry_run=False,
                interval_seconds=0,
                source="nba_api",
            )
            ingester.repo = repo

            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats = ingester.ingest_all()

            # Player 999999 should be resolved
            assert stats.total_injuries_resolved >= 1

            # Verify only 1 active injury (from mock)
            active = repo.get_active_injuries_by_team("bos")
            assert len(active) == 1
            assert active[0].player_id != 999999

    def test_nba_api_source_handles_empty_response(self, repo):
        """Test handling of team with no injuries from nba_api."""
        # Pre-populate with an injury
        repo.upsert_injury({
            "player_id": 123,
            "player_name": "Was Injured",
            "team_abbr": "bos",
            "status": "Sidelined",
        })

        with patch("scripts.ingest.injuries.InjuryClient") as MockInjuryClient:
            mock_client = MagicMock()
            mock_client.get_team_injuries.return_value = []  # No injuries
            MockInjuryClient.return_value = mock_client

            ingester = InjuryIngester(
                season=2025,
                dry_run=False,
                interval_seconds=0,
                source="nba_api",
            )
            ingester.repo = repo

            with patch("scripts.ingest.injuries.get_team_abbreviations", return_value=["bos"]):
                stats = ingester.ingest_all()

            # All injuries should be resolved
            assert stats.total_injuries_resolved == 1
            assert repo.count_injuries(active_only=True) == 0
