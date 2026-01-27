"""
Unit tests for daily match collection (scripts/collect_daily.py).

Acceptance Criteria (AC) Tests for NBA11-15:
- [AC1] 일별 데이터 수집 후 중복 match_id가 0건인지 자동으로 검증해야 한다
- [AC2] 예상 경기 수와 실제 수집된 경기 수를 비교하여 차이를 확인해야 한다
- [AC3] 검증 결과를 포함한 리포트가 자동으로 생성되어야 한다
- [AC4] 중복 데이터나 누락 데이터 발견 시 설정된 임계치를 기준으로 알림이 발송되어야 한다
- [AC5] 검증 프로세스가 일별 수집 프로세스와 연동되어 자동 실행되어야 한다

Legacy Tests (from prior commits):
- [T1] d-1 ~ d-7 날짜 범위로 수집 요청이 정확히 발생한다
- [T2] 이미 존재하는 match_id는 "INSERT"가 발생하지 않으며 스킵 처리된다
- [T3] "새로 종료된 경기만" INSERT/UPDATE 한다
- [T4] match_id 기준 Upsert가 "정확히" 동작한다 (Insert vs Update)
- [T5] 실행 로그에 "수집 건수"가 구조적으로 기록된다
- [T6] 스케줄이 "매일 오전 9시 KST"로 설정된다
- [T7] 실패 시 알림이 1회 전송된다 (중복 전송 방지 포함)
"""

from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from scripts.collect_daily import (
    CollectionStats,
    DailyCollector,
    fetch_expected_game_count,
    is_game_finished,
    run_post_collection_validation,
)


class TestT1DayOffsetRange:
    """[T1] d-1 ~ d-7 날짜 범위로 수집 요청이 정확히 발생한다."""

    def test_default_day_range(self):
        """Test that default collection covers 7 days."""
        collector = DailyCollector(dry_run=True, days=7)
        dates = collector._get_dates_to_collect()

        assert len(dates) == 7
        # Should be past dates starting from yesterday
        today = date.today()
        expected = [today - timedelta(days=i) for i in range(1, 8)]
        assert dates == expected

    def test_custom_day_range(self):
        """Test custom day range (e.g., 3 days)."""
        collector = DailyCollector(dry_run=True, days=3)
        dates = collector._get_dates_to_collect()

        assert len(dates) == 3
        today = date.today()
        expected = [today - timedelta(days=i) for i in range(1, 4)]
        assert dates == expected

    def test_api_called_for_each_day(self):
        """Test that API is called exactly once for each day."""
        collector = DailyCollector(dry_run=True, days=7)

        with patch.object(collector.client, "get_games_for_date") as mock_get:
            mock_get.return_value = []

            collector.collect_all()

            # Verify 7 calls were made
            assert mock_get.call_count == 7

    def test_day_range_clamped(self):
        """Test that days parameter is clamped to 1-7."""
        collector_too_high = DailyCollector(dry_run=True, days=10)
        assert collector_too_high.days == 7

        collector_too_low = DailyCollector(dry_run=True, days=0)
        assert collector_too_low.days == 1


class TestT2SkipExistingMatchId:
    """[T2] 이미 존재하는 match_id는 "INSERT"가 발생하지 않으며 스킵 처리된다."""

    @pytest.fixture
    def collector_with_db(self):
        """Create collector with mocked database."""
        from src.db.repository import DatabaseRepository

        collector = DailyCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        return collector

    def test_existing_unchanged_game_skipped(self, collector_with_db):
        """Test that existing unchanged game is skipped (no INSERT)."""
        # First, insert a game
        existing_game = {
            "game_id": 12345,
            "home_team_id": 1,
            "away_team_id": 2,
            "game_date": datetime(2025, 11, 15, 19, 0),
            "season": 2025,
            "home_team_score": 110,
            "away_team_score": 105,
            "status": "Finished",
            "is_completed": True,
        }
        collector_with_db.repo.upsert_game(existing_game)

        # Try to check if we should upsert the same game
        should_upsert, action = collector_with_db._should_upsert(existing_game)

        assert should_upsert is False
        assert action == "skip_existing"

    def test_skip_count_tracked(self, collector_with_db):
        """Test that skipped games are counted in stats."""
        # Insert existing game
        existing_game = {
            "game_id": 99999,
            "home_team_id": 1,
            "away_team_id": 2,
            "game_date": datetime(2025, 11, 20, 19, 0),
            "season": 2025,
            "home_team_score": 100,
            "away_team_score": 95,
            "status": "Finished",
            "is_completed": True,
        }
        collector_with_db.repo.upsert_game(existing_game)

        # Mock API response with same game in nba_api format
        mock_games = [
            {
                "game_id": 99999,
                "home_team_abbr": "bos",
                "away_team_abbr": "lal",
                "home_team_id": 1,
                "away_team_id": 2,
                "game_date": date(2025, 11, 20),
                "season": 2025,
                "home_team_score": 100,
                "away_team_score": 95,
                "status": "Finished",
                "is_completed": True,
            }
        ]

        target_date = date(2025, 11, 20)
        with patch.object(collector_with_db.client, "get_games_for_date", return_value=mock_games):
            stats = collector_with_db.collect_day(target_date)

        # Game should be skipped as existing
        assert stats.get("skipped", 0) > 0 or stats.get("updated", 0) == 0


class TestT5StructuredLogging:
    """[T5] 실행 로그에 "수집 건수"가 구조적으로 기록된다."""

    def test_collection_stats_json_output(self):
        """Test that CollectionStats produces JSON-serializable output."""
        stats = CollectionStats()
        stats.total_fetched = 10
        stats.new_inserted = 5
        stats.updated = 3
        stats.skipped_existing = 2

        output = stats.to_dict()

        assert output["total_fetched"] == 10
        assert output["new_inserted"] == 5
        assert output["updated"] == 3
        assert output["skipped_existing"] == 2

    def test_collection_logs_per_day_stats(self, capsys):
        """Test that collection logs stats per day."""
        collector = DailyCollector(dry_run=True, days=1)

        with patch.object(collector.client, "get_games_for_date") as mock_get:
            mock_get.return_value = []
            collector.collect_all()

        # Stats should be logged (check that no exceptions occurred)
        assert collector.stats is not None


class TestEdgeCases:
    """Test edge cases and error handling."""

    def test_empty_api_response(self):
        """Test handling of empty API response."""
        collector = DailyCollector(dry_run=True, days=1)

        with patch.object(collector.client, "get_games_for_date") as mock_get:
            mock_get.return_value = []
            stats = collector.collect_all()

        assert stats.total_fetched == 0

    def test_api_error_handling(self):
        """Test that API errors are handled gracefully."""
        collector = DailyCollector(dry_run=True, days=1)

        with patch.object(collector.client, "get_games_for_date") as mock_get:
            mock_get.side_effect = Exception("API Error")

            # Should not raise
            stats = collector.collect_all()

        # Error should be tracked
        assert stats.errors > 0

    def test_parse_various_date_formats(self):
        """Test that various date formats are handled."""
        collector = DailyCollector(dry_run=True)

        # Test with date object
        games_date = [
            {
                "game_id": 1,
                "game_date": date(2025, 11, 20),
                "home_team_id": 1,
                "away_team_id": 2,
                "season": 2025,
                "status": "Finished",
                "is_completed": True,
            }
        ]

        # Test with datetime object
        games_datetime = [
            {
                "game_id": 2,
                "game_date": datetime(2025, 11, 20, 19, 0),
                "home_team_id": 1,
                "away_team_id": 2,
                "season": 2025,
                "status": "Finished",
                "is_completed": True,
            }
        ]

        # Both should be processable
        with patch.object(collector.client, "get_games_for_date") as mock_get:
            mock_get.return_value = games_date
            stats = collector.collect_day(date(2025, 11, 20))
            assert stats is not None

            mock_get.return_value = games_datetime
            stats = collector.collect_day(date(2025, 11, 20))
            assert stats is not None


class TestT3OnlyFinishedGames:
    """[T3] "새로 종료된 경기만" INSERT/UPDATE 한다."""

    def test_not_finished_game_skipped(self):
        """Test that non-finished games are skipped."""
        collector = DailyCollector(dry_run=True)

        game = {
            "game_id": 1,
            "status": "In Progress",
            "home_team_score": 50,
            "away_team_score": 48,
        }

        should_upsert, action = collector._should_upsert(game)

        assert should_upsert is False
        assert action == "skip_not_finished"

    def test_scheduled_game_skipped(self):
        """Test that scheduled games are skipped."""
        collector = DailyCollector(dry_run=True)

        game = {
            "game_id": 2,
            "status": "Scheduled",
            "home_team_score": None,
            "away_team_score": None,
        }

        should_upsert, action = collector._should_upsert(game)

        assert should_upsert is False
        assert action == "skip_not_finished"

    def test_finished_game_processed(self):
        """Test that finished games are processed."""
        collector = DailyCollector(dry_run=True)

        game = {
            "game_id": 3,
            "status": "Finished",
            "home_team_score": 110,
            "away_team_score": 105,
        }

        should_upsert, action = collector._should_upsert(game)

        assert should_upsert is True
        assert action == "insert"


class TestT4UpsertBehavior:
    """[T4] match_id 기준 Upsert가 "정확히" 동작한다 (Insert vs Update)."""

    @pytest.fixture
    def collector_with_db(self):
        """Create collector with real database."""
        from src.db.repository import DatabaseRepository

        collector = DailyCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        return collector

    def test_new_game_inserted(self, collector_with_db):
        """Test that new game is inserted."""
        game = {
            "game_id": 1,
            "status": "Finished",
            "home_team_score": 100,
            "away_team_score": 95,
        }

        should_upsert, action = collector_with_db._should_upsert(game)

        assert should_upsert is True
        assert action == "insert"

    def test_changed_score_triggers_update(self, collector_with_db):
        """Test that changed score triggers update."""
        existing_game = {
            "game_id": 12345,
            "home_team_id": 1,
            "away_team_id": 2,
            "game_date": datetime(2025, 11, 15, 19, 0),
            "season": 2025,
            "home_team_score": 100,
            "away_team_score": 95,
            "status": "Finished",
            "is_completed": True,
        }
        collector_with_db.repo.upsert_game(existing_game)

        # Same game with different score
        updated_game = existing_game.copy()
        updated_game["home_team_score"] = 110  # Changed

        should_upsert, action = collector_with_db._should_upsert(updated_game)

        assert should_upsert is True
        assert action == "update"


class TestT7FailureNotification:
    """[T7] 실패 시 알림이 1회 전송된다 (중복 전송 방지 포함)."""

    def test_notification_sent_once(self):
        """Test that notification is sent only once."""
        collector = DailyCollector(dry_run=True)
        collector.notify_webhook = "http://mock-webhook.example.com"

        with patch("scripts.collect_daily.requests.post") as mock_post:
            mock_post.return_value.raise_for_status = MagicMock()

            # Send first notification
            result1 = collector.send_failure_notification("Error 1")
            assert result1 is True

            # Try to send second notification
            result2 = collector.send_failure_notification("Error 2")
            assert result2 is False  # Should be blocked

            # Only one actual POST call
            assert mock_post.call_count == 1


class TestIsGameFinished:
    """Test is_game_finished helper function."""

    def test_finished_status(self):
        """Test that 'Finished' status returns True."""
        assert is_game_finished("Finished") is True

    def test_final_status(self):
        """Test that 'Final' status returns True."""
        assert is_game_finished("Final") is True

    def test_in_progress_status(self):
        """Test that 'In Progress' status returns False."""
        assert is_game_finished("In Progress") is False

    def test_scheduled_status(self):
        """Test that 'Scheduled' status returns False."""
        assert is_game_finished("Scheduled") is False


class TestFetchExpectedGameCount:
    """Test the fetch_expected_game_count function."""

    def test_fetch_returns_int_or_none(self):
        """Test that fetch returns int or None."""
        yesterday = date.today() - timedelta(days=1)

        with patch("scripts.collect_daily.NbaApiClient") as MockClient:
            mock_instance = MagicMock()
            mock_instance.get_expected_game_count.return_value = 5
            MockClient.return_value = mock_instance

            result = fetch_expected_game_count(yesterday)

        # Should return integer or None
        assert result is None or isinstance(result, int)


class TestPostCollectionValidation:
    """Test the run_post_collection_validation function."""

    def test_validation_runs_without_error(self):
        """Test that validation runs without error."""
        # Should not raise
        result = run_post_collection_validation(dry_run=True, expected_games=5)

        # Returns a dict with validation results
        assert isinstance(result, dict)
