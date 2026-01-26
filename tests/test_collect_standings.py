"""
Unit tests for team standings collection (scripts/collect_standings.py).

Acceptance Criteria Tests:
- [T1] 30개 팀의 현재 순위(전체/컨퍼런스 내), 승/패, 홈/원정 기록이 standings 테이블에 30행으로 저장된다
- [T2] 각 팀 레코드에 컨퍼런스(동/서)와 디비전 정보가 함께 저장된다
- [T3] 각 팀 레코드에 last_10(최근 10경기 성적)과 streak(연승/연패, 길이 포함) 폼 지표가 저장된다
- [T4] standings 테이블 DDL이 필수 컬럼/타입/제약(팀 식별자 유니크, 시즌/날짜 키)을 포함해 생성된다
- [T5] API 응답 파싱 로직이 누락/이상 값(팀 수≠30, 필드 null, 값 형식 불일치)에서 안전하게 실패하거나 스킵 처리한다
- [T6] 갱신 스크립트는 매일 1회 실행되며 동일 날짜/시즌에 대해 중복 INSERT 없이 upsert(또는 replace)로 최신 상태로 갱신된다
"""

import json
from datetime import date
from unittest.mock import Mock, patch

import pytest

from scripts.collect_standings import (
    API_TEAM_ID_TO_ABBR,
    EXPECTED_TEAM_COUNT,
    CollectionStats,
    StandingsCollector,
    get_current_season,
    normalize_conference,
    parse_games_behind,
    parse_record,
    parse_streak,
)
from src.db.repository import DatabaseRepository

# Real StatPal API team IDs for testing (subset)
SAMPLE_API_IDS = list(API_TEAM_ID_TO_ABBR.keys())[:30]


# Sample API response data for testing
def create_sample_team(
    team_id: int,
    name: str,
    conference: str,
    division: str,
    wins: int = 15,
    losses: int = 10,
    home: str = "10-3",
    away: str = "5-7",
    last_10: str = "7-3",
    streak: str = "W3",
    gb: str = "2.5",
    rank_conference: int = 3,
) -> dict:
    """Create a sample team dict for testing."""
    return {
        "team_id": team_id,
        "name": name,
        "conference": conference,
        "division": division,
        "wins": wins,
        "losses": losses,
        "w": wins,
        "l": losses,
        "home": home,
        "away": away,
        "last_10": last_10,
        "streak": streak,
        "gb": gb,
        "rank_conference": rank_conference,
    }


def create_30_teams_response() -> dict:
    """Create a mock API response with 30 teams using real StatPal API IDs."""
    teams = []
    east_divisions = ["Atlantic", "Central", "Southeast"]
    west_divisions = ["Northwest", "Pacific", "Southwest"]

    # Use real API IDs from the mapping
    api_ids = list(API_TEAM_ID_TO_ABBR.keys())

    # 15 Eastern Conference teams
    for i in range(15):
        teams.append(
            create_sample_team(
                team_id=api_ids[i],
                name=f"East Team {i + 1}",
                conference="East",
                division=east_divisions[i % 3],
                wins=20 - i,
                losses=10 + i,
                rank_conference=i + 1,
            )
        )

    # 15 Western Conference teams
    for i in range(15):
        teams.append(
            create_sample_team(
                team_id=api_ids[i + 15],
                name=f"West Team {i + 1}",
                conference="West",
                division=west_divisions[i % 3],
                wins=22 - i,
                losses=8 + i,
                rank_conference=i + 1,
            )
        )

    return {"standings": teams}


def populate_test_teams(repo: DatabaseRepository) -> None:
    """Pre-populate teams table with teams matching API_TEAM_ID_TO_ABBR mapping."""
    for api_id, abbr in API_TEAM_ID_TO_ABBR.items():
        repo.upsert_team({
            "team_id": abbr,  # Use abbreviation as team_id
            "name": f"Team {abbr.upper()}",
            "abbreviation": abbr.upper(),
        })


class TestT1ThirtyTeamsStored:
    """[T1] 30개 팀의 현재 순위, 승/패, 홈/원정 기록이 standings 테이블에 30행으로 저장된다."""

    @pytest.fixture
    def collector_with_db(self):
        """Create collector with in-memory database and pre-populated teams."""
        collector = StandingsCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        # Pre-populate teams to enable team_id resolution
        populate_test_teams(collector.repo)
        return collector

    def test_30_teams_fetched(self, collector_with_db):
        """Test that 30 teams are fetched from API."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            stats = collector_with_db.collect()

        assert stats.teams_fetched == EXPECTED_TEAM_COUNT

    def test_30_teams_stored_in_database(self, collector_with_db):
        """Test that 30 team standings are stored in database."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        # Verify 30 records in database
        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )
        assert len(standings) == EXPECTED_TEAM_COUNT

    def test_rankings_stored_correctly(self, collector_with_db):
        """Test that overall and conference rankings are stored."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        # Check that all have valid rankings
        for standing in standings:
            assert standing.rank_overall is not None
            assert 1 <= standing.rank_overall <= 30
            assert standing.rank_conference is not None
            assert 1 <= standing.rank_conference <= 15

    def test_win_loss_records_stored(self, collector_with_db):
        """Test that wins, losses are stored correctly."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        for standing in standings:
            assert standing.wins is not None
            assert standing.wins >= 0
            assert standing.losses is not None
            assert standing.losses >= 0

    def test_home_away_records_stored(self, collector_with_db):
        """Test that home/away records are stored."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        for standing in standings:
            # Home/away records should be populated
            assert standing.home_wins is not None
            assert standing.home_losses is not None
            assert standing.away_wins is not None
            assert standing.away_losses is not None


class TestT2ConferenceDivisionInfo:
    """[T2] 각 팀 레코드에 컨퍼런스(동/서)와 디비전 정보가 함께 저장된다."""

    @pytest.fixture
    def collector_with_db(self):
        """Create collector with in-memory database and pre-populated teams."""
        collector = StandingsCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        populate_test_teams(collector.repo)
        return collector

    def test_conference_stored(self, collector_with_db):
        """Test that conference is stored for each team."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        for standing in standings:
            assert standing.conference in ("East", "West")

    def test_division_stored(self, collector_with_db):
        """Test that division is stored for each team."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        valid_divisions = {"Atlantic", "Central", "Southeast", "Northwest", "Pacific", "Southwest"}

        for standing in standings:
            assert standing.division in valid_divisions

    def test_conference_normalization(self):
        """Test that various conference formats are normalized."""
        assert normalize_conference("East") == "East"
        assert normalize_conference("Eastern") == "East"
        assert normalize_conference("West") == "West"
        assert normalize_conference("Western") == "West"
        assert normalize_conference("eastern conference") == "East"
        assert normalize_conference("WEST") == "West"
        assert normalize_conference("Invalid") is None
        assert normalize_conference(None) is None

    def test_fifteen_teams_per_conference(self, collector_with_db):
        """Test that there are 15 teams in each conference."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        east_count = sum(1 for s in standings if s.conference == "East")
        west_count = sum(1 for s in standings if s.conference == "West")

        assert east_count == 15
        assert west_count == 15


class TestT3FormIndicators:
    """[T3] 각 팀 레코드에 last_10(최근 10경기 성적)과 streak(연승/연패, 길이 포함) 폼 지표가 저장된다."""

    @pytest.fixture
    def collector_with_db(self):
        """Create collector with in-memory database and pre-populated teams."""
        collector = StandingsCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        populate_test_teams(collector.repo)
        return collector

    def test_last_10_stored(self, collector_with_db):
        """Test that last_10 record is stored."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        for standing in standings:
            assert standing.last_10_wins is not None
            assert standing.last_10_losses is not None
            # last_10 should sum to at most 10
            assert standing.last_10_wins + standing.last_10_losses <= 10

    def test_streak_stored(self, collector_with_db):
        """Test that streak type and length are stored."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            collector_with_db.collect()

        standings = collector_with_db.repo.get_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )

        for standing in standings:
            assert standing.streak_type in ("W", "L", None)
            assert standing.streak_length >= 0

    def test_parse_record_variations(self):
        """Test parsing of various record formats."""
        assert parse_record("15-10") == (15, 10)
        assert parse_record("7-3") == (7, 3)
        assert parse_record("0-0") == (0, 0)
        assert parse_record("") == (0, 0)
        assert parse_record(None) == (0, 0)

    def test_parse_streak_variations(self):
        """Test parsing of various streak formats."""
        assert parse_streak("W5") == ("W", 5)
        assert parse_streak("L3") == ("L", 3)
        assert parse_streak("Won 7") == ("W", 7)
        assert parse_streak("Lost 2") == ("L", 2)
        assert parse_streak("") == (None, 0)
        assert parse_streak(None) == (None, 0)


class TestT4StandingsTableDDL:
    """[T4] standings 테이블 DDL이 필수 컬럼/타입/제약을 포함해 생성된다."""

    def test_standings_table_exists(self):
        """Test that standings table is created."""
        repo = DatabaseRepository("sqlite:///:memory:")

        # Check table exists
        from sqlalchemy import inspect

        inspector = inspect(repo.engine)
        tables = inspector.get_table_names()

        assert "standings" in tables

    def test_required_columns_exist(self):
        """Test that all required columns exist in standings table."""
        repo = DatabaseRepository("sqlite:///:memory:")

        from sqlalchemy import inspect

        inspector = inspect(repo.engine)
        columns = {col["name"] for col in inspector.get_columns("standings")}

        required_columns = {
            "id",
            "team_id",
            "season",
            "snapshot_date",
            "rank_overall",
            "rank_conference",
            "conference",
            "division",
            "wins",
            "losses",
            "win_pct",
            "games_behind",
            "home_wins",
            "home_losses",
            "away_wins",
            "away_losses",
            "last_10_wins",
            "last_10_losses",
            "streak_type",
            "streak_length",
            "created_at",
            "updated_at",
        }

        for col in required_columns:
            assert col in columns, f"Missing required column: {col}"

    def test_unique_constraint_team_season_date(self):
        """Test that unique constraint exists for team_id + season + snapshot_date."""
        repo = DatabaseRepository("sqlite:///:memory:")

        from sqlalchemy import inspect

        inspector = inspect(repo.engine)
        indexes = inspector.get_indexes("standings")

        # Find the unique index
        unique_index = None
        for idx in indexes:
            if idx.get("unique") and set(idx["column_names"]) == {
                "team_id",
                "season",
                "snapshot_date",
            }:
                unique_index = idx
                break

        assert unique_index is not None, (
            "Unique constraint on (team_id, season, snapshot_date) not found"
        )

    def test_foreign_key_constraint(self):
        """Test that team_id has foreign key to teams table."""
        repo = DatabaseRepository("sqlite:///:memory:")

        from sqlalchemy import inspect

        inspector = inspect(repo.engine)
        fks = inspector.get_foreign_keys("standings")

        # Find FK to teams table
        teams_fk = None
        for fk in fks:
            if fk["referred_table"] == "teams":
                teams_fk = fk
                break

        assert teams_fk is not None, "Foreign key to teams table not found"
        assert "team_id" in teams_fk["constrained_columns"]


class TestT5SafeParsingAndValidation:
    """[T5] API 응답 파싱 로직이 누락/이상 값에서 안전하게 실패하거나 스킵 처리한다."""

    def test_team_count_not_30_logs_warning(self):
        """Test that non-30 team count logs warning but continues."""
        collector = StandingsCollector(dry_run=True)

        # Response with only 5 teams
        mock_response = {
            "standings": [
                create_sample_team(i, f"Team {i}", "East", "Atlantic") for i in range(1, 6)
            ]
        }

        with patch.object(collector.client, "get_standings", return_value=mock_response):
            stats = collector.collect()

        assert stats.teams_fetched == 5
        assert stats.teams_fetched != EXPECTED_TEAM_COUNT

    def test_empty_response_raises_error(self):
        """Test that empty response raises error."""
        collector = StandingsCollector(dry_run=True)

        mock_response = {"standings": []}

        with patch.object(collector.client, "get_standings", return_value=mock_response):
            with pytest.raises(ValueError, match="No teams found"):
                collector.collect()

    def test_null_fields_handled(self):
        """Test that null fields are handled gracefully."""
        collector = StandingsCollector(dry_run=True)

        mock_response = {
            "standings": [
                {
                    "team_id": 1,
                    "name": "Test Team",
                    "conference": "East",
                    "division": "Atlantic",
                    "wins": None,  # Null field
                    "losses": None,
                    "home": None,
                    "away": None,
                    "last_10": None,
                    "streak": None,
                }
            ]
        }

        with patch.object(collector.client, "get_standings", return_value=mock_response):
            stats = collector.collect()

        # Should handle nulls gracefully (defaults to 0)
        assert stats.errors == 0 or stats.validation_errors == 0

    def test_invalid_conference_skipped(self):
        """Test that invalid conference value causes record to be skipped."""
        collector = StandingsCollector(dry_run=True)

        mock_response = {
            "standings": [
                {
                    "team_id": 1,
                    "name": "Test Team",
                    "conference": "North",  # Invalid
                    "division": "Atlantic",
                    "wins": 10,
                    "losses": 5,
                }
            ]
        }

        with patch.object(collector.client, "get_standings", return_value=mock_response):
            stats = collector.collect()

        # Should have validation error
        assert stats.validation_errors >= 1

    def test_invalid_record_format_handled(self):
        """Test that invalid record format is handled."""
        assert parse_record("invalid") == (0, 0)
        assert parse_record("abc-def") == (0, 0)
        assert parse_record("-") == (0, 0)

    def test_invalid_streak_format_handled(self):
        """Test that invalid streak format is handled."""
        assert parse_streak("invalid") == (None, 0)
        assert parse_streak("X5") == (None, 0)

    def test_parse_games_behind_variations(self):
        """Test parsing of games behind values."""
        assert parse_games_behind("2.5") == 2.5
        assert parse_games_behind("0") == 0.0
        assert parse_games_behind("-") == 0.0
        assert parse_games_behind("--") == 0.0
        assert parse_games_behind("invalid") is None
        assert parse_games_behind(None) is None


class TestT6UpsertNoDuplicates:
    """[T6] 동일 날짜/시즌에 대해 중복 INSERT 없이 upsert로 최신 상태로 갱신된다."""

    @pytest.fixture
    def collector_with_db(self):
        """Create collector with in-memory database and pre-populated teams."""
        collector = StandingsCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        populate_test_teams(collector.repo)
        return collector

    def test_same_day_no_duplicates(self, collector_with_db):
        """Test that running twice on same day doesn't create duplicates."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            # Run twice
            collector_with_db.collect()

            # Reset stats for second run
            collector_with_db.stats = CollectionStats()
            collector_with_db.collect()

        # Count total standings
        count = collector_with_db.repo.count_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )
        assert count == EXPECTED_TEAM_COUNT

    def test_second_run_shows_skipped(self, collector_with_db):
        """Test that second run shows teams as skipped (no change)."""
        mock_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=mock_response):
            # First run
            collector_with_db.collect()

            # Reset stats for second run
            collector_with_db.stats = CollectionStats()
            stats = collector_with_db.collect()

        # Second run should skip all (no changes)
        assert stats.teams_skipped == EXPECTED_TEAM_COUNT
        assert stats.teams_inserted == 0

    def test_changed_data_triggers_update(self, collector_with_db):
        """Test that changed data triggers update, not insert."""
        initial_response = create_30_teams_response()

        with patch.object(collector_with_db.client, "get_standings", return_value=initial_response):
            collector_with_db.collect()

        # Modify one team's wins
        modified_response = create_30_teams_response()
        modified_response["standings"][0]["wins"] = 99

        with patch.object(
            collector_with_db.client, "get_standings", return_value=modified_response
        ):
            collector_with_db.stats = CollectionStats()
            stats = collector_with_db.collect()

        # Should have 1 update, rest skipped
        assert stats.teams_updated == 1
        assert stats.teams_skipped == 29
        assert stats.teams_inserted == 0

        # Total count should still be 30
        count = collector_with_db.repo.count_standings_by_date(
            collector_with_db.snapshot_date, collector_with_db.season
        )
        assert count == EXPECTED_TEAM_COUNT

    def test_upsert_updates_existing_record(self, collector_with_db):
        """Test that upsert updates the actual values in database."""
        initial_response = create_30_teams_response()
        # Set wins=10 and adjust home/away to match (e.g., 5-2 home, 5-3 away = 10 wins)
        initial_response["standings"][0]["wins"] = 10
        initial_response["standings"][0]["losses"] = 5
        initial_response["standings"][0]["home"] = "5-2"
        initial_response["standings"][0]["away"] = "5-3"

        # Get the first API ID and its corresponding internal team ID
        first_api_id = list(API_TEAM_ID_TO_ABBR.keys())[0]
        first_abbr = API_TEAM_ID_TO_ABBR[first_api_id]
        first_team = collector_with_db.repo.get_team_by_abbreviation(first_abbr)
        first_team_id = first_team.id

        with patch.object(collector_with_db.client, "get_standings", return_value=initial_response):
            collector_with_db.collect()

        # Get initial record
        initial_standing = collector_with_db.repo.get_team_standing(
            team_id=first_team_id,
            season=collector_with_db.season,
            snapshot_date=collector_with_db.snapshot_date,
        )
        assert initial_standing is not None
        assert initial_standing.wins == 10

        # Update with new value - keep home/away consistent
        modified_response = create_30_teams_response()
        modified_response["standings"][0]["wins"] = 25
        modified_response["standings"][0]["losses"] = 10
        modified_response["standings"][0]["home"] = "15-3"
        modified_response["standings"][0]["away"] = "10-7"

        with patch.object(
            collector_with_db.client, "get_standings", return_value=modified_response
        ):
            collector_with_db.stats = CollectionStats()
            collector_with_db.collect()

        # Verify updated
        updated_standing = collector_with_db.repo.get_team_standing(
            team_id=first_team_id,
            season=collector_with_db.season,
            snapshot_date=collector_with_db.snapshot_date,
        )
        assert updated_standing is not None
        assert updated_standing.wins == 25


class TestNestedApiResponseParsing:
    """Tests for nested API response structure: standings.tournament.league[].division[].team[]."""

    def test_extract_teams_from_nested_structure(self):
        """Test extracting teams from nested tournament structure."""
        collector = StandingsCollector(dry_run=True)

        # Simulated actual StatPal API response structure
        nested_response = {
            "standings": {
                "tournament": {
                    "league": [
                        {
                            "name": "Eastern Conference",
                            "division": [
                                {
                                    "name": "Atlantic",
                                    "team": [
                                        {
                                            "team_id": 1,
                                            "name": "Boston Celtics",
                                            "won": 35,
                                            "lost": 10,
                                            "home": "20-3",
                                            "away": "15-7",
                                            "last_10": "8-2",
                                            "streak": "W5",
                                            "gb": "-",
                                        },
                                        {
                                            "team_id": 2,
                                            "name": "New York Knicks",
                                            "won": 28,
                                            "lost": 17,
                                            "home": "15-5",
                                            "away": "13-12",
                                            "last_10": "6-4",
                                            "streak": "L1",
                                            "gb": "7.0",
                                        },
                                    ],
                                },
                                {
                                    "name": "Central",
                                    "team": [
                                        {
                                            "team_id": 3,
                                            "name": "Cleveland Cavaliers",
                                            "won": 32,
                                            "lost": 13,
                                            "home": "18-4",
                                            "away": "14-9",
                                            "last_10": "7-3",
                                            "streak": "W2",
                                            "gb": "3.0",
                                        },
                                    ],
                                },
                            ],
                        },
                        {
                            "name": "Western Conference",
                            "division": [
                                {
                                    "name": "Pacific",
                                    "team": [
                                        {
                                            "team_id": 4,
                                            "name": "Golden State Warriors",
                                            "won": 25,
                                            "lost": 20,
                                            "home": "14-8",
                                            "away": "11-12",
                                            "last_10": "5-5",
                                            "streak": "L2",
                                            "gb": "-",
                                        },
                                    ],
                                },
                            ],
                        },
                    ]
                }
            }
        }

        teams = collector._extract_teams_from_response(nested_response)

        assert len(teams) == 4

        # Verify conference was set from parent
        boston = next(t for t in teams if t["name"] == "Boston Celtics")
        assert boston["conference"] == "East"
        assert boston["division"] == "Atlantic"

        warriors = next(t for t in teams if t["name"] == "Golden State Warriors")
        assert warriors["conference"] == "West"
        assert warriors["division"] == "Pacific"

    def test_extract_teams_uses_won_lost_fields(self):
        """Test that 'won' and 'lost' field names are supported."""
        collector = StandingsCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        populate_test_teams(collector.repo)

        # Use real API ID for Boston Celtics
        boston_api_id = 2566  # BOS in API_TEAM_ID_TO_ABBR

        response = {
            "standings": {
                "tournament": {
                    "league": [
                        {
                            "name": "Eastern Conference",
                            "division": [
                                {
                                    "name": "Atlantic",
                                    "team": [
                                        {
                                            "team_id": boston_api_id,
                                            "name": "Boston Celtics",
                                            "won": 35,  # Using "won" instead of "wins"
                                            "lost": 10,  # Using "lost" instead of "losses"
                                        },
                                    ],
                                },
                            ],
                        },
                    ]
                }
            }
        }

        teams = collector._extract_teams_from_response(response)
        assert len(teams) == 1

        # Parse the team and verify wins/losses are extracted correctly
        standing = collector._parse_team_standing(teams[0], 1)
        assert standing is not None
        assert standing["wins"] == 35
        assert standing["losses"] == 10

    def test_fallback_to_flat_list_when_no_nested_structure(self):
        """Test that flat list format still works (backward compatibility)."""
        collector = StandingsCollector(dry_run=True)

        flat_response = {
            "standings": [
                {"team_id": 1, "name": "Team 1", "conference": "East", "wins": 20, "losses": 10},
                {"team_id": 2, "name": "Team 2", "conference": "West", "wins": 18, "losses": 12},
            ]
        }

        teams = collector._extract_teams_from_response(flat_response)

        assert len(teams) == 2
        assert teams[0]["wins"] == 20
        assert teams[1]["wins"] == 18

    def test_full_collection_with_nested_structure(self):
        """Integration test: collection with nested API structure."""
        collector = StandingsCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        populate_test_teams(collector.repo)

        # Use real API IDs for the test
        api_ids = list(API_TEAM_ID_TO_ABBR.keys())[:5]

        # Simplified nested response with 5 teams
        nested_response = {
            "standings": {
                "tournament": {
                    "league": [
                        {
                            "name": "Eastern Conference",
                            "division": [
                                {
                                    "name": "Atlantic",
                                    "team": [
                                        {
                                            "team_id": api_ids[i],
                                            "name": f"East Team {i + 1}",
                                            "won": 30 - i,
                                            "lost": 10 + i,
                                            "home": "15-5",
                                            "away": "15-5",
                                            "last_10": "7-3",
                                            "streak": "W3",
                                            "gb": "-" if i == 0 else str(i),
                                        }
                                        for i in range(5)
                                    ],
                                },
                            ],
                        },
                    ]
                }
            }
        }

        with patch.object(collector.client, "get_standings", return_value=nested_response):
            stats = collector.collect()

        assert stats.teams_fetched == 5
        # All should have East conference
        assert stats.validation_errors == 0


class TestStatsLogging:

    def test_stats_to_dict(self):
        """Test that stats can be converted to dict."""
        stats = CollectionStats()
        stats.teams_fetched = 30
        stats.teams_inserted = 30
        stats.teams_updated = 0
        stats.teams_skipped = 0

        result = stats.to_dict()

        assert result["teams_fetched"] == 30
        assert result["teams_inserted"] == 30

    def test_stats_json_serializable(self):
        """Test that stats can be serialized to JSON."""
        stats = CollectionStats()
        stats.teams_fetched = 30
        stats.error_details = ["Error 1", "Error 2"]

        # Should not raise
        json_str = json.dumps(stats.to_dict())
        parsed = json.loads(json_str)

        assert parsed["teams_fetched"] == 30

    def test_log_summary_contains_all_fields(self, caplog):
        """Test that log summary contains all required fields."""
        import logging

        with caplog.at_level(logging.INFO):
            stats = CollectionStats()
            stats.teams_fetched = 30
            stats.teams_inserted = 25
            stats.teams_updated = 5
            stats.teams_skipped = 0
            stats.validation_errors = 0
            stats.errors = 0

            stats.log_summary()

        log_text = caplog.text

        assert "Teams fetched" in log_text
        assert "Teams inserted" in log_text
        assert "STATS_JSON" in log_text


class TestSeasonCalculation:
    """Test NBA season calculation."""

    def test_season_before_october(self):
        """Test season calculation before October (Jan-Sep)."""
        # In January 2025, season should be 2024
        with patch("scripts.collect_standings.date") as mock_date:
            mock_date.today.return_value = date(2025, 1, 15)
            mock_date.side_effect = lambda *args, **kwargs: date(*args, **kwargs)
            assert get_current_season() == 2024

    def test_season_after_october(self):
        """Test season calculation after October starts."""
        # In November 2025, season should be 2025
        with patch("scripts.collect_standings.date") as mock_date:
            mock_date.today.return_value = date(2025, 11, 15)
            mock_date.side_effect = lambda *args, **kwargs: date(*args, **kwargs)
            assert get_current_season() == 2025


class TestNotificationHandling:
    """Test failure notification handling."""

    def test_notification_sent_once(self):
        """Test that notification is sent only once."""
        collector = StandingsCollector(dry_run=True)
        collector.notify_webhook = "https://hooks.slack.com/test"

        with patch("requests.post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = Mock()

            # Send notification twice
            result1 = collector.send_failure_notification("Error 1")
            result2 = collector.send_failure_notification("Error 2")

            # First should succeed, second should be blocked
            assert result1 is True
            assert result2 is False

            # requests.post should only be called once
            assert mock_post.call_count == 1

    def test_notification_not_sent_without_webhook(self):
        """Test that notification fails gracefully without webhook."""
        collector = StandingsCollector(dry_run=True)
        collector.notify_webhook = None

        result = collector.send_failure_notification("Test error")

        assert result is False
        assert collector._notification_sent is False


class TestNbaApiSource:
    """Tests for nba_api data source integration."""

    @pytest.fixture
    def nba_api_collector(self):
        """Create collector configured to use nba_api source."""
        collector = StandingsCollector(dry_run=False, source="nba_api")
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        # Pre-populate teams with standard abbreviations
        self._populate_nba_api_teams(collector.repo)
        return collector

    def _populate_nba_api_teams(self, repo: DatabaseRepository) -> None:
        """Pre-populate teams table with standard NBA abbreviations."""
        teams = [
            ("atl", "Atlanta Hawks"),
            ("bos", "Boston Celtics"),
            ("bkn", "Brooklyn Nets"),
            ("cha", "Charlotte Hornets"),
            ("chi", "Chicago Bulls"),
            ("cle", "Cleveland Cavaliers"),
            ("dal", "Dallas Mavericks"),
            ("den", "Denver Nuggets"),
            ("det", "Detroit Pistons"),
            ("gsw", "Golden State Warriors"),
            ("hou", "Houston Rockets"),
            ("ind", "Indiana Pacers"),
            ("lac", "Los Angeles Clippers"),
            ("lal", "Los Angeles Lakers"),
            ("mem", "Memphis Grizzlies"),
            ("mia", "Miami Heat"),
            ("mil", "Milwaukee Bucks"),
            ("min", "Minnesota Timberwolves"),
            ("nop", "New Orleans Pelicans"),
            ("nyk", "New York Knicks"),
            ("okc", "Oklahoma City Thunder"),
            ("orl", "Orlando Magic"),
            ("phi", "Philadelphia 76ers"),
            ("phx", "Phoenix Suns"),
            ("por", "Portland Trail Blazers"),
            ("sac", "Sacramento Kings"),
            ("sas", "San Antonio Spurs"),
            ("tor", "Toronto Raptors"),
            ("uta", "Utah Jazz"),
            ("was", "Washington Wizards"),
        ]
        for abbr, name in teams:
            repo.upsert_team({
                "team_id": abbr,
                "name": name,
                "abbreviation": abbr.upper(),
            })

    def _create_nba_api_mock_standings(self, season: int | None = None) -> list[dict]:
        """Create mock nba_api standings response.

        Args:
            season: Season year. If None, omit from mock data to use collector's default.
        """
        teams_data = [
            ("atl", "East", "Southeast"),
            ("bos", "East", "Atlantic"),
            ("bkn", "East", "Atlantic"),
            ("cha", "East", "Southeast"),
            ("chi", "East", "Central"),
            ("cle", "East", "Central"),
            ("dal", "West", "Southwest"),
            ("den", "West", "Northwest"),
            ("det", "East", "Central"),
            ("gsw", "West", "Pacific"),
            ("hou", "West", "Southwest"),
            ("ind", "East", "Central"),
            ("lac", "West", "Pacific"),
            ("lal", "West", "Pacific"),
            ("mem", "West", "Southwest"),
            ("mia", "East", "Southeast"),
            ("mil", "East", "Central"),
            ("min", "West", "Northwest"),
            ("nop", "West", "Southwest"),
            ("nyk", "East", "Atlantic"),
            ("okc", "West", "Northwest"),
            ("orl", "East", "Southeast"),
            ("phi", "East", "Atlantic"),
            ("phx", "West", "Pacific"),
            ("por", "West", "Northwest"),
            ("sac", "West", "Pacific"),
            ("sas", "West", "Southwest"),
            ("tor", "East", "Atlantic"),
            ("uta", "West", "Northwest"),
            ("was", "East", "Southeast"),
        ]

        standings = []
        for i, (abbr, conf, div) in enumerate(teams_data):
            standing = {
                "team_abbr": abbr,
                "conference": conf,
                "division": div,
                "wins": 30 - i,
                "losses": 10 + i,
                "win_pct": (30 - i) / (40 + i) if (40 + i) > 0 else 0.0,
                "home_wins": 15 - i // 2,
                "home_losses": 5 + i // 2,
                "home_record": f"{15 - i // 2}-{5 + i // 2}",
                "away_wins": 15 - i // 2,
                "away_losses": 5 + i // 2,
                "away_record": f"{15 - i // 2}-{5 + i // 2}",
                "last_10_wins": 7,
                "last_10_losses": 3,
                "streak_type": "W" if i % 2 == 0 else "L",
                "streak_length": 3,
                "streak": "W3" if i % 2 == 0 else "L3",
                "rank_conference": (i % 15) + 1,
                "rank_overall": i + 1,
                "games_behind": float(i * 0.5) if i > 0 else 0.0,
            }
            if season is not None:
                standing["season"] = season
            standings.append(standing)

        return standings

    def test_source_nba_api_creates_correct_client(self):
        """Test that source='nba_api' creates NbaApiClient."""
        from src.nba_api_client import NbaApiClient

        collector = StandingsCollector(dry_run=True, source="nba_api")
        assert isinstance(collector.client, NbaApiClient)

    def test_source_statpal_creates_statpal_client(self):
        """Test that source='statpal' (default) creates StatPalClient."""
        from src.statpal.client import StatPalClient

        collector = StandingsCollector(dry_run=True, source="statpal")
        assert isinstance(collector.client, StatPalClient)

    def test_nba_api_30_teams_stored(self, nba_api_collector):
        """Test that 30 teams are stored from nba_api source."""
        mock_standings = self._create_nba_api_mock_standings()

        with patch.object(nba_api_collector.client, "get_standings", return_value=mock_standings):
            stats = nba_api_collector.collect()

        assert stats.teams_fetched == 30
        assert stats.teams_inserted == 30
        assert stats.validation_errors == 0

    def test_nba_api_conference_division_stored(self, nba_api_collector):
        """Test that conference and division from nba_api are stored correctly."""
        mock_standings = self._create_nba_api_mock_standings()

        with patch.object(nba_api_collector.client, "get_standings", return_value=mock_standings):
            nba_api_collector.collect()

        standings = nba_api_collector.repo.get_standings_by_date(
            nba_api_collector.snapshot_date, nba_api_collector.season
        )

        east_count = sum(1 for s in standings if s.conference == "East")
        west_count = sum(1 for s in standings if s.conference == "West")

        assert east_count == 15
        assert west_count == 15

        # Check divisions
        valid_divisions = {"Atlantic", "Central", "Southeast", "Northwest", "Pacific", "Southwest"}
        for standing in standings:
            assert standing.division in valid_divisions

    def test_nba_api_form_indicators_stored(self, nba_api_collector):
        """Test that last_10 and streak from nba_api are stored correctly."""
        mock_standings = self._create_nba_api_mock_standings()

        with patch.object(nba_api_collector.client, "get_standings", return_value=mock_standings):
            nba_api_collector.collect()

        standings = nba_api_collector.repo.get_standings_by_date(
            nba_api_collector.snapshot_date, nba_api_collector.season
        )

        for standing in standings:
            assert standing.last_10_wins is not None
            assert standing.last_10_losses is not None
            assert standing.streak_type in ("W", "L", None)
            assert standing.streak_length >= 0

    def test_nba_api_upsert_no_duplicates(self, nba_api_collector):
        """Test that running twice doesn't create duplicates."""
        mock_standings = self._create_nba_api_mock_standings()

        with patch.object(nba_api_collector.client, "get_standings", return_value=mock_standings):
            nba_api_collector.collect()

            # Reset stats and run again
            nba_api_collector.stats = CollectionStats()
            stats = nba_api_collector.collect()

        # Second run should skip all (no changes)
        assert stats.teams_skipped == 30
        assert stats.teams_inserted == 0

        # Total count should still be 30
        count = nba_api_collector.repo.count_standings_by_date(
            nba_api_collector.snapshot_date, nba_api_collector.season
        )
        assert count == 30

    def test_process_nba_api_standings_maps_team_id(self, nba_api_collector):
        """Test that _process_nba_api_standings maps team_abbr to internal team_id."""
        mock_standings = [
            {
                "team_abbr": "bos",
                # No season - will use collector's default
                "conference": "East",
                "division": "Atlantic",
                "wins": 35,
                "losses": 10,
                "win_pct": 0.778,
                "home_wins": 20,
                "home_losses": 3,
                "away_wins": 15,
                "away_losses": 7,
                "last_10_wins": 8,
                "last_10_losses": 2,
                "streak_type": "W",
                "streak_length": 5,
                "rank_conference": 1,
                "rank_overall": 1,
                "games_behind": 0.0,
            }
        ]

        processed = nba_api_collector._process_nba_api_standings(mock_standings)

        assert len(processed) == 1
        # team_id should be internal integer ID, not abbreviation
        assert isinstance(processed[0]["team_id"], int)
        assert processed[0]["wins"] == 35
        assert processed[0]["conference"] == "East"

    def test_nba_api_dry_run_mode(self):
        """Test that dry-run mode works with nba_api source."""
        collector = StandingsCollector(dry_run=True, source="nba_api")

        mock_standings = [
            {
                "team_abbr": "bos",
                # No season - will use collector's default
                "conference": "East",
                "division": "Atlantic",
                "wins": 35,
                "losses": 10,
                "win_pct": 0.778,
                "home_wins": 20,
                "home_losses": 3,
                "away_wins": 15,
                "away_losses": 7,
                "last_10_wins": 8,
                "last_10_losses": 2,
                "streak_type": "W",
                "streak_length": 5,
                "rank_conference": 1,
                "games_behind": 0.0,
            }
        ]

        # Mock _resolve_team_id since dry_run mode has no repo
        with patch.object(collector.client, "get_standings", return_value=mock_standings), \
             patch.object(collector, "_resolve_team_id", return_value=1):
            stats = collector.collect()

        assert stats.teams_fetched == 1
        # In dry-run, nothing is written to DB
        assert collector.repo is None
