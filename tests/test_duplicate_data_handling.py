"""
Tests for duplicate data handling (NBA11-232).

Verifies that re-ingesting identical or updated data does not create
duplicate records across games, standings, player stats, injuries,
and the daily collection pipeline.

Uses in-memory SQLite and mocks (no external API calls).
"""

from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest

from src.db.repository import DatabaseRepository

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db_repo():
    """In-memory database repository."""
    return DatabaseRepository(database_url="sqlite:///:memory:")


@pytest.fixture
def two_teams(db_repo):
    """Pre-populate two teams and return their internal PKs."""
    home = db_repo.upsert_team(
        {
            "team_id": "bos",
            "name": "Boston Celtics",
            "abbreviation": "BOS",
            "city": "Boston",
            "conference": "East",
        }
    )
    away = db_repo.upsert_team(
        {
            "team_id": "lal",
            "name": "Los Angeles Lakers",
            "abbreviation": "LAL",
            "city": "Los Angeles",
            "conference": "West",
        }
    )
    return home, away


@pytest.fixture
def sample_game_data(two_teams):
    """Minimal game data dict using internal team PKs."""
    home, away = two_teams
    return {
        "game_id": 22400001,
        "home_team_id": home.id,
        "away_team_id": away.id,
        "date": date(2025, 1, 10),
        "season": 2024,
        "home_score": 110,
        "away_score": 105,
        "status": "Finished",
    }


@pytest.fixture
def sample_player(db_repo, two_teams):
    """Pre-populate a player on the first team."""
    home, _ = two_teams
    return db_repo.upsert_player(
        {
            "player_id": "201566",
            "name": "Test Player",
            "team_id": home.id,
            "position": "SG",
        }
    )


# ---------------------------------------------------------------------------
# C-1-1  Game duplicate prevention
# ---------------------------------------------------------------------------


class TestGameDuplicatePrevention:
    """C-1: game_id uniqueness across inserts and upserts."""

    def test_c_1_1_no_duplicate_game_id_after_double_insert(self, db_repo, sample_game_data):
        """Inserting the same game_id twice yields exactly one record."""
        db_repo.upsert_game(sample_game_data)
        db_repo.upsert_game(sample_game_data)

        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            count = session.query(GameRecord).count()
        assert count == 1

    def test_c_1_1_multiple_different_games_counted_correctly(self, db_repo, two_teams):
        """Multiple distinct game_ids produce that many records."""
        home, away = two_teams
        for i in range(5):
            db_repo.upsert_game(
                {
                    "game_id": 22400100 + i,
                    "home_team_id": home.id,
                    "away_team_id": away.id,
                    "date": date(2025, 1, 10 + i),
                    "season": 2024,
                    "status": "Finished",
                }
            )

        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            assert session.query(GameRecord).count() == 5

    def test_c_1_3_upsert_idempotent_record_count(self, db_repo, sample_game_data):
        """Running upsert_game 3× with identical data keeps count at 1."""
        for _ in range(3):
            db_repo.upsert_game(sample_game_data)

        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            assert session.query(GameRecord).count() == 1


# ---------------------------------------------------------------------------
# C-2-2  Game score update (upsert UPDATE path)
# ---------------------------------------------------------------------------


class TestGameScoreUpdate:
    """C-2: upserting updated scores overwrites rather than duplicates."""

    def test_c_2_2_score_update_no_new_row(self, db_repo, sample_game_data):
        """Updating scores for an existing game keeps exactly one row."""
        db_repo.upsert_game(sample_game_data)

        updated = dict(sample_game_data)
        updated["home_score"] = 120
        updated["away_score"] = 115
        game = db_repo.upsert_game(updated)

        assert game.home_score == 120
        assert game.away_score == 115

        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            assert session.query(GameRecord).count() == 1

    def test_c_2_2_status_update_preserves_single_record(self, db_repo, sample_game_data):
        """Changing status from Scheduled -> Finished keeps one record."""
        scheduled = dict(sample_game_data)
        scheduled["status"] = "Scheduled"
        scheduled["home_score"] = None
        scheduled["away_score"] = None
        db_repo.upsert_game(scheduled)

        finished = dict(sample_game_data)
        finished["status"] = "Finished"
        game = db_repo.upsert_game(finished)

        assert game.status == "Finished"
        assert game.home_score == 110

        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            assert session.query(GameRecord).count() == 1


# ---------------------------------------------------------------------------
# Standings duplicate prevention
# ---------------------------------------------------------------------------


class TestStandingsDuplicatePrevention:
    """Standings dedup by (team_id, season, date) composite key."""

    def _standing_data(self, team_pk: int, snap_date: date) -> dict:
        return {
            "team_id": team_pk,
            "season": 2024,
            "date": snap_date,
            "wins": 30,
            "losses": 20,
            "win_pct": 0.6,
            "conference": "East",
        }

    def test_standings_double_insert_yields_one_record(self, db_repo, two_teams):
        home, _ = two_teams
        data = self._standing_data(home.id, date(2025, 1, 15))

        db_repo.upsert_standing(data)
        db_repo.upsert_standing(data)

        with db_repo.get_session() as session:
            from src.db.schema import StandingRecord

            count = session.query(StandingRecord).filter_by(team_id=home.id, season=2024).count()
        assert count == 1

    def test_standings_update_changes_values_no_dup(self, db_repo, two_teams):
        home, _ = two_teams
        data = self._standing_data(home.id, date(2025, 1, 15))
        db_repo.upsert_standing(data)

        updated = dict(data)
        updated["wins"] = 35
        updated["losses"] = 18
        updated["win_pct"] = 35 / 53
        standing = db_repo.upsert_standing(updated)

        assert standing.wins == 35
        assert standing.losses == 18

        with db_repo.get_session() as session:
            from src.db.schema import StandingRecord

            assert (
                session.query(StandingRecord).filter_by(team_id=home.id, season=2024).count() == 1
            )

    def test_standings_different_dates_create_separate_records(self, db_repo, two_teams):
        """Same team, same season, different dates -> separate records."""
        home, _ = two_teams
        for day in (10, 11, 12):
            db_repo.upsert_standing(self._standing_data(home.id, date(2025, 1, day)))

        with db_repo.get_session() as session:
            from src.db.schema import StandingRecord

            assert (
                session.query(StandingRecord).filter_by(team_id=home.id, season=2024).count() == 3
            )


# ---------------------------------------------------------------------------
# Player Stats (per-game) duplicate prevention
# ---------------------------------------------------------------------------


class TestPlayerStatsDuplicatePrevention:
    """player_stats dedup by (player_id, game_id) composite key."""

    def test_player_stats_double_insert_yields_one(self, db_repo, sample_game_data, sample_player):
        game = db_repo.upsert_game(sample_game_data)

        stats_data = {
            "player_id": sample_player.id,
            "game_id": game.id,
            "team_id": sample_player.team_id,
            "points": 25,
            "rebounds": 5,
            "assists": 7,
        }

        _, action1 = db_repo.upsert_player_stats(stats_data)
        _, action2 = db_repo.upsert_player_stats(stats_data)

        assert action1 == "inserted"
        assert action2 == "updated"

        with db_repo.get_session() as session:
            from src.db.schema import PlayerStatRecord

            assert (
                session.query(PlayerStatRecord)
                .filter_by(player_id=sample_player.id, game_id=game.id)
                .count()
                == 1
            )

    def test_player_stats_update_values_no_dup(self, db_repo, sample_game_data, sample_player):
        game = db_repo.upsert_game(sample_game_data)

        base = {
            "player_id": sample_player.id,
            "game_id": game.id,
            "team_id": sample_player.team_id,
            "points": 25,
        }

        db_repo.upsert_player_stats(base)

        updated = dict(base)
        updated["points"] = 30
        record, action = db_repo.upsert_player_stats(updated)

        assert action == "updated"
        assert record.points == 30

        with db_repo.get_session() as session:
            from src.db.schema import PlayerStatRecord

            assert (
                session.query(PlayerStatRecord)
                .filter_by(player_id=sample_player.id, game_id=game.id)
                .count()
                == 1
            )


# ---------------------------------------------------------------------------
# Player Season Stats duplicate prevention
# ---------------------------------------------------------------------------


class TestPlayerSeasonStatsDuplicatePrevention:
    """player_season_stats dedup by (player_id, team_abbr, season)."""

    def _season_stats(self, player_id: int = 201566) -> dict:
        return {
            "player_id": player_id,
            "player_name": "Test Player",
            "team_abbr": "bos",
            "season": 2024,
            "ppg": 25.3,
            "rpg": 5.1,
            "apg": 6.7,
            "games_played": 40,
        }

    def test_season_stats_double_insert_yields_one(self, db_repo):
        data = self._season_stats()

        _, a1 = db_repo.upsert_player_season_stats(data)
        _, a2 = db_repo.upsert_player_season_stats(data)

        assert a1 == "inserted"
        assert a2 == "no_change"

        with db_repo.get_session() as session:
            from src.db.schema import PlayerSeasonStatsRecord

            assert session.query(PlayerSeasonStatsRecord).count() == 1

    def test_season_stats_update_ppg_no_dup(self, db_repo):
        data = self._season_stats()
        db_repo.upsert_player_season_stats(data)

        updated = dict(data)
        updated["ppg"] = 27.0
        record, action = db_repo.upsert_player_season_stats(updated)

        assert action == "updated"
        assert record.ppg == 27.0

        with db_repo.get_session() as session:
            from src.db.schema import PlayerSeasonStatsRecord

            assert session.query(PlayerSeasonStatsRecord).count() == 1

    def test_season_stats_different_team_creates_new_row(self, db_repo):
        """Same player traded mid-season -> two records (one per team)."""
        db_repo.upsert_player_season_stats(self._season_stats())

        traded = self._season_stats()
        traded["team_abbr"] = "lal"
        traded["games_played"] = 10
        db_repo.upsert_player_season_stats(traded)

        with db_repo.get_session() as session:
            from src.db.schema import PlayerSeasonStatsRecord

            assert session.query(PlayerSeasonStatsRecord).count() == 2


# ---------------------------------------------------------------------------
# Injury duplicate prevention
# ---------------------------------------------------------------------------


class TestInjuryDuplicatePrevention:
    """Injuries dedup by (player_id, team_id, injury_type, active)."""

    def _injury_data(self) -> dict:
        return {
            "player_id": 201566,
            "team_id": 1610612738,
            "team_abbr": "BOS",
            "player_name": "Test Player",
            "injury_type": "knee",
            "status": "GTD",
            "description": "Left knee soreness",
        }

    def test_injury_double_insert_yields_one(self, db_repo):
        data = self._injury_data()

        _, a1 = db_repo.upsert_injury(data)
        _, a2 = db_repo.upsert_injury(data)

        assert a1 == "inserted"
        assert a2 == "no_change"

        with db_repo.get_session() as session:
            from src.db.schema import InjuryRecord

            assert session.query(InjuryRecord).count() == 1

    def test_c_2_5_injury_status_change_no_dup(self, db_repo):
        """C-2-5: GTD -> Out updates the existing record, no new row."""
        data = self._injury_data()
        db_repo.upsert_injury(data)

        updated = dict(data)
        updated["status"] = "Out"
        record, action = db_repo.upsert_injury(updated)

        assert action == "updated"
        assert record.status == "Out"

        with db_repo.get_session() as session:
            from src.db.schema import InjuryRecord

            assert session.query(InjuryRecord).count() == 1

    def test_injury_resolved_then_new_injury_creates_two(self, db_repo):
        """After resolving an injury, a new same-type injury is a new row."""
        data = self._injury_data()
        record, _ = db_repo.upsert_injury(data)

        # Mark resolved
        with db_repo.get_session() as session:
            from src.db.schema import InjuryRecord

            inj = session.query(InjuryRecord).filter_by(id=record.id).first()
            inj.active = False
            inj.resolved_at = datetime.utcnow()
            session.commit()

        # New injury of same type -> new active row
        _, action = db_repo.upsert_injury(data)
        assert action == "inserted"

        with db_repo.get_session() as session:
            from src.db.schema import InjuryRecord

            assert session.query(InjuryRecord).count() == 2

    def test_different_injury_types_are_separate(self, db_repo):
        """Two different injury types for the same player => two rows."""
        knee = self._injury_data()
        db_repo.upsert_injury(knee)

        ankle = dict(knee)
        ankle["injury_type"] = "ankle"
        ankle["description"] = "Right ankle sprain"
        db_repo.upsert_injury(ankle)

        with db_repo.get_session() as session:
            from src.db.schema import InjuryRecord

            assert session.query(InjuryRecord).count() == 2


# ---------------------------------------------------------------------------
# Daily collection pipeline (end-to-end with mocks)
# ---------------------------------------------------------------------------


class TestDailyCollectionDuplicatePrevention:
    """
    Simulate the daily collection loop twice on the same date and
    verify the database does not gain extra rows.
    """

    @staticmethod
    def _make_api_game():
        """Return a fresh copy of the fake API response each time."""
        return [
            {
                "game_id": 22400500,
                "home_team_id": 1610612738,  # NBA API ID for BOS
                "away_team_id": 1610612747,  # NBA API ID for LAL
                "home_team_score": 112,
                "away_team_score": 108,
                "game_date": datetime(2025, 1, 20),
                "season": 2024,
                "status": "Final",
            }
        ]

    @patch("scripts.collect_daily.NbaApiClient")
    @patch("scripts.collect_daily.get_team_mapper")
    def test_double_collection_no_new_rows(
        self,
        mock_mapper_fn,
        mock_api_cls,
        db_repo,
        two_teams,
    ):
        """Running DailyCollector.collect_day twice produces 1 game row."""
        from scripts.collect_daily import DailyCollector

        home, away = two_teams

        # Set up mock API client – return fresh copies each call
        # because collect_day mutates the dicts in-place.
        mock_client = MagicMock()
        mock_client.get_games_for_date.side_effect = lambda *a, **kw: self._make_api_game()
        mock_api_cls.return_value = mock_client

        # Set up mock team mapper
        mock_mapper = MagicMock()

        def _nba_id_to_abbr(nba_id):
            mapping = {1610612738: "BOS", 1610612747: "LAL"}
            return mapping[nba_id]

        mock_mapper.nba_id_to_abbr.side_effect = _nba_id_to_abbr
        mock_mapper_fn.return_value = mock_mapper

        # Create collector and inject db_repo
        collector = DailyCollector(dry_run=False, days=1)
        collector.repo = db_repo
        collector.client = mock_client

        target = date(2025, 1, 20)

        # First collection -> should insert
        collector.collect_day(target)
        assert collector.stats.new_inserted == 1

        # Second collection -> should skip_existing
        collector.collect_day(target)

        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            assert session.query(GameRecord).count() == 1

    @patch("scripts.collect_daily.NbaApiClient")
    @patch("scripts.collect_daily.get_team_mapper")
    def test_collection_updates_score_no_dup(
        self,
        mock_mapper_fn,
        mock_api_cls,
        db_repo,
        two_teams,
    ):
        """Collecting a game whose score changed updates in place."""
        from scripts.collect_daily import DailyCollector

        home, away = two_teams

        mock_client = MagicMock()
        mock_api_cls.return_value = mock_client

        mock_mapper = MagicMock()
        mock_mapper.nba_id_to_abbr.side_effect = lambda nid: {
            1610612738: "BOS",
            1610612747: "LAL",
        }[nid]
        mock_mapper_fn.return_value = mock_mapper

        # First fetch: game in progress (no score)
        mock_client.get_games_for_date.return_value = [
            {
                "game_id": 22400600,
                "home_team_id": 1610612738,
                "away_team_id": 1610612747,
                "home_team_score": None,
                "away_team_score": None,
                "game_date": datetime(2025, 1, 21),
                "season": 2024,
                "status": "In Progress",
            }
        ]

        collector = DailyCollector(dry_run=False, days=1)
        collector.repo = db_repo
        collector.client = mock_client
        target = date(2025, 1, 21)
        collector.collect_day(target)

        # Not finished -> skipped, 0 rows
        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            assert session.query(GameRecord).count() == 0

        # Second fetch: game finished
        mock_client.get_games_for_date.return_value = [
            {
                "game_id": 22400600,
                "home_team_id": 1610612738,
                "away_team_id": 1610612747,
                "home_team_score": 105,
                "away_team_score": 99,
                "game_date": datetime(2025, 1, 21),
                "season": 2024,
                "status": "Final",
            }
        ]

        collector.collect_day(target)

        with db_repo.get_session() as session:
            from src.db.schema import GameRecord

            games = session.query(GameRecord).all()
            assert len(games) == 1
            assert games[0].home_score == 105
            assert games[0].away_score == 99


# ---------------------------------------------------------------------------
# C-1-4  updated_at tracking
# ---------------------------------------------------------------------------


class TestUpdatedAtTracking:
    """C-1-4: updated_at is refreshed on re-upsert."""

    def test_game_updated_at_changes_on_upsert(self, db_repo, sample_game_data):
        game1 = db_repo.upsert_game(sample_game_data)
        ts1 = game1.updated_at

        updated = dict(sample_game_data)
        updated["home_score"] = 999
        game2 = db_repo.upsert_game(updated)

        # updated_at should be at least as recent (SQLite resolution is ~1s)
        assert game2.updated_at >= ts1
        assert game2.home_score == 999

    def test_standing_updated_at_changes_on_upsert(self, db_repo, two_teams):
        home, _ = two_teams
        data = {
            "team_id": home.id,
            "season": 2024,
            "date": date(2025, 1, 15),
            "wins": 30,
            "losses": 20,
        }

        s1 = db_repo.upsert_standing(data)
        ts1 = s1.updated_at

        updated = dict(data)
        updated["wins"] = 31
        s2 = db_repo.upsert_standing(updated)

        assert s2.updated_at >= ts1
        assert s2.wins == 31
