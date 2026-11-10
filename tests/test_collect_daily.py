"""
Unit tests for daily match collection (scripts/collect_daily.py).

Acceptance Criteria Tests:
- [T1] d-1 ~ d-7 날짜 범위로 수집 요청이 정확히 발생한다
- [T2] 이미 존재하는 match_id는 "INSERT"가 발생하지 않으며 스킵 처리된다
- [T3] "새로 종료된 경기만" INSERT/UPDATE 한다
- [T4] match_id 기준 Upsert가 "정확히" 동작한다 (Insert vs Update)
- [T5] 실행 로그에 "수집 건수"가 구조적으로 기록된다
- [T6] 스케줄이 "매일 오전 9시 KST"로 설정된다
- [T7] 실패 시 알림이 1회 전송된다 (중복 전송 방지 포함)
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from scripts.collect_daily import (
    CollectionStats,
    DailyCollector,
    is_game_finished,
)


class TestT1DayOffsetRange:
    """[T1] d-1 ~ d-7 날짜 범위로 수집 요청이 정확히 발생한다."""

    def test_default_day_offsets(self):
        """Test that default collection covers d-1 to d-7."""
        collector = DailyCollector(dry_run=True, days=7)
        offsets = collector._get_day_offsets()

        assert offsets == ["d-1", "d-2", "d-3", "d-4", "d-5", "d-6", "d-7"]

    def test_custom_day_range(self):
        """Test custom day range (e.g., 3 days)."""
        collector = DailyCollector(dry_run=True, days=3)
        offsets = collector._get_day_offsets()

        assert offsets == ["d-1", "d-2", "d-3"]

    def test_api_called_for_each_day(self):
        """Test that API is called exactly once for each day offset."""
        collector = DailyCollector(dry_run=True, days=7)

        with patch.object(collector.client, "get_daily_games") as mock_get:
            mock_get.return_value = {"scores": {"tournament": {"match": []}}}

            collector.collect_all()

            # Verify 7 calls were made
            assert mock_get.call_count == 7

            # Verify each day offset was called
            called_offsets = [call[0][0] for call in mock_get.call_args_list]
            assert called_offsets == ["d-1", "d-2", "d-3", "d-4", "d-5", "d-6", "d-7"]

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

        # Mock API response with same game
        mock_response = {
            "scores": {
                "tournament": {
                    "match": [
                        {
                            "match_id": "99999",
                            "date": "2025-11-20",
                            "time": "19:00",
                            "status": "Finished",
                            "home": {"id": "1", "name": "Team A", "totalscore": "100"},
                            "away": {"id": "2", "name": "Team B", "totalscore": "95"},
                        }
                    ]
                }
            }
        }

        with patch.object(collector_with_db.client, "get_daily_games", return_value=mock_response):
            collector_with_db.collect_day("d-1")

        assert collector_with_db.stats.skipped_existing == 1
        assert collector_with_db.stats.new_inserted == 0


class TestT3OnlyFinishedGames:
    """[T3] "새로 종료된 경기만" INSERT/UPDATE 한다."""

    def test_not_started_game_skipped(self):
        """Test that 'Not Started' games are skipped."""
        collector = DailyCollector(dry_run=True)

        game_data = {
            "game_id": 11111,
            "is_completed": False,
            "status": "Scheduled",
        }

        should_upsert, action = collector._should_upsert(game_data)

        assert should_upsert is False
        assert action == "skip_not_finished"

    def test_in_progress_game_skipped(self):
        """Test that 'In Progress' games are skipped."""
        collector = DailyCollector(dry_run=True)

        game_data = {
            "game_id": 22222,
            "is_completed": False,
            "status": "In Progress",
        }

        should_upsert, action = collector._should_upsert(game_data)

        assert should_upsert is False
        assert action == "skip_not_finished"

    def test_finished_game_inserted(self):
        """Test that 'Finished' games are inserted."""
        collector = DailyCollector(dry_run=True)

        game_data = {
            "game_id": 33333,
            "is_completed": True,
            "status": "Finished",
        }

        should_upsert, action = collector._should_upsert(game_data)

        assert should_upsert is True
        assert action == "insert"

    def test_overtime_game_inserted(self):
        """Test that overtime games are inserted."""
        collector = DailyCollector(dry_run=True)

        game_data = {
            "game_id": 44444,
            "is_completed": True,
            "status": "After Over Time",
        }

        should_upsert, action = collector._should_upsert(game_data)

        assert should_upsert is True
        assert action == "insert"

    def test_is_game_finished_variations(self):
        """Test various status strings for is_game_finished."""
        assert is_game_finished("Finished") is True
        assert is_game_finished("FT") is True
        assert is_game_finished("After Over Time") is True
        assert is_game_finished("AOT") is True
        assert is_game_finished("Not Started") is False
        assert is_game_finished("In Progress") is False
        assert is_game_finished("Scheduled") is False


class TestT4UpsertLogic:
    """[T4] match_id 기준 Upsert가 "정확히" 동작한다 (Insert vs Update)."""

    @pytest.fixture
    def collector_with_db(self):
        """Create collector with in-memory database."""
        from src.db.repository import DatabaseRepository

        collector = DailyCollector(dry_run=False)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        return collector

    def test_new_game_is_inserted(self, collector_with_db):
        """Test that a new game_id results in INSERT."""
        game_data = {
            "game_id": 55555,
            "home_team_id": 1,
            "away_team_id": 2,
            "game_date": datetime(2025, 11, 25, 19, 0),
            "season": 2025,
            "home_team_score": 120,
            "away_team_score": 115,
            "status": "Finished",
            "is_completed": True,
        }

        should_upsert, action = collector_with_db._should_upsert(game_data)

        assert should_upsert is True
        assert action == "insert"

        # Actually insert
        collector_with_db.repo.upsert_game(game_data)
        stored = collector_with_db.repo.get_game(55555)

        assert stored is not None
        assert stored.home_team_score == 120

    def test_changed_score_triggers_update(self, collector_with_db):
        """Test that changed score results in UPDATE."""
        # Insert initial game
        initial_game = {
            "game_id": 66666,
            "home_team_id": 1,
            "away_team_id": 2,
            "game_date": datetime(2025, 11, 26, 19, 0),
            "season": 2025,
            "home_team_score": 100,
            "away_team_score": 95,
            "status": "Finished",
            "is_completed": True,
        }
        collector_with_db.repo.upsert_game(initial_game)

        # Check updated game (score changed)
        updated_game = initial_game.copy()
        updated_game["home_team_score"] = 105  # Score corrected

        should_upsert, action = collector_with_db._should_upsert(updated_game)

        assert should_upsert is True
        assert action == "update"

    def test_status_change_triggers_update(self, collector_with_db):
        """Test that status change results in UPDATE."""
        # Insert game marked as not completed
        initial_game = {
            "game_id": 77777,
            "home_team_id": 1,
            "away_team_id": 2,
            "game_date": datetime(2025, 11, 27, 19, 0),
            "season": 2025,
            "home_team_score": 110,
            "away_team_score": 108,
            "status": "In Progress",
            "is_completed": False,
        }
        collector_with_db.repo.upsert_game(initial_game)

        # Now game is completed
        updated_game = initial_game.copy()
        updated_game["status"] = "After Over Time"
        updated_game["is_completed"] = True

        should_upsert, action = collector_with_db._should_upsert(updated_game)

        assert should_upsert is True
        assert action == "update"

    def test_no_duplicate_inserts(self, collector_with_db):
        """Test that same game_id doesn't create duplicates."""
        game_data = {
            "game_id": 88888,
            "home_team_id": 1,
            "away_team_id": 2,
            "game_date": datetime(2025, 11, 28, 19, 0),
            "season": 2025,
            "home_team_score": 99,
            "away_team_score": 97,
            "status": "Finished",
            "is_completed": True,
        }

        # Insert twice
        collector_with_db.repo.upsert_game(game_data)
        collector_with_db.repo.upsert_game(game_data)

        # Verify only one record exists
        game = collector_with_db.repo.get_game(88888)
        assert game is not None

        # Get all games for this date to verify no duplicates
        games = collector_with_db.repo.get_games_by_date(datetime(2025, 11, 28, 19, 0))
        assert len(games) == 1


class TestT5StructuredLogging:
    """[T5] 실행 로그에 "수집 건수"가 구조적으로 기록된다."""

    def test_stats_to_dict(self):
        """Test that stats can be converted to dict."""
        stats = CollectionStats()
        stats.total_fetched = 10
        stats.new_inserted = 5
        stats.updated = 2
        stats.skipped_existing = 2
        stats.skipped_not_finished = 1
        stats.day_stats = {"d-1": {"fetched": 5, "inserted": 3}}

        result = stats.to_dict()

        assert result["total_fetched"] == 10
        assert result["new_inserted"] == 5
        assert result["day_stats"]["d-1"]["fetched"] == 5

    def test_stats_json_serializable(self):
        """Test that stats can be serialized to JSON."""
        stats = CollectionStats()
        stats.total_fetched = 15
        stats.day_stats = {"d-1": {"fetched": 8}, "d-2": {"fetched": 7}}

        # Should not raise
        json_str = json.dumps(stats.to_dict())
        parsed = json.loads(json_str)

        assert parsed["total_fetched"] == 15

    def test_log_summary_contains_all_fields(self, caplog):
        """Test that log summary contains all required fields."""
        import logging

        with caplog.at_level(logging.INFO):
            stats = CollectionStats()
            stats.total_fetched = 20
            stats.new_inserted = 10
            stats.updated = 3
            stats.skipped_existing = 5
            stats.skipped_not_finished = 2
            stats.errors = 0
            stats.day_stats = {"d-1": {"fetched": 10, "inserted": 5, "updated": 2}}

            stats.log_summary()

        log_text = caplog.text

        assert "Total games fetched" in log_text
        assert "New games inserted" in log_text
        assert "STATS_JSON" in log_text

    def test_collection_logs_per_day_stats(self):
        """Test that collection logs per-day statistics."""
        collector = DailyCollector(dry_run=True, days=2)

        mock_response = {
            "scores": {
                "tournament": {
                    "match": [
                        {
                            "match_id": "1",
                            "date": "2025-11-15",
                            "time": "19:00",
                            "status": "Finished",
                            "home": {"id": "1", "name": "Team A", "totalscore": "100"},
                            "away": {"id": "2", "name": "Team B", "totalscore": "95"},
                        }
                    ]
                }
            }
        }

        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            collector.collect_all()

        assert "d-1" in collector.stats.day_stats
        assert "d-2" in collector.stats.day_stats


class TestT6CronSchedule:
    """[T6] 스케줄이 "매일 오전 9시 KST"로 설정된다."""

    def test_cron_schedule_in_workflow(self):
        """Test that workflow has correct cron schedule for 9 AM KST."""

        workflow_path = Path(".github/workflows/daily-collection.yml")
        assert workflow_path.exists(), "Workflow file should exist"

        with open(workflow_path) as f:
            # Use safe_load with string keys (YAML parses 'on' as True without quotes)
            content = f.read()

        # Parse with explicit handling for 'on' key
        # YAML treats 'on' as boolean True, so we need to check raw content
        assert "schedule:" in content
        assert 'cron: "0 0 * * *"' in content  # 9 AM KST = 0:00 UTC

    def test_cron_time_correct_for_kst(self):
        """Verify 0:00 UTC = 9:00 KST."""
        from datetime import datetime, timedelta, timezone

        # UTC midnight
        utc_time = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)

        # Convert to KST (UTC+9)
        kst = timezone(timedelta(hours=9))
        kst_time = utc_time.astimezone(kst)

        assert kst_time.hour == 9  # 9 AM KST


class TestT7FailureNotification:
    """[T7] 실패 시 알림이 1회 전송된다 (중복 전송 방지 포함)."""

    def test_notification_sent_once(self):
        """Test that notification is sent only once."""
        collector = DailyCollector(dry_run=True)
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

    def test_notification_flag_prevents_duplicate(self):
        """Test that _notification_sent flag prevents duplicates."""
        collector = DailyCollector(dry_run=True)

        # Manually set flag
        collector._notification_sent = True

        with patch("requests.post") as mock_post:
            result = collector.send_failure_notification("Test error")

            assert result is False
            mock_post.assert_not_called()

    def test_notification_not_sent_without_webhook(self):
        """Test that notification fails gracefully without webhook."""
        collector = DailyCollector(dry_run=True)
        collector.notify_webhook = None

        result = collector.send_failure_notification("Test error")

        assert result is False
        assert collector._notification_sent is False

    def test_notification_payload_contains_stats(self):
        """Test that notification payload includes stats."""
        collector = DailyCollector(dry_run=True)
        collector.notify_webhook = "https://hooks.slack.com/test"
        collector.stats.total_fetched = 10
        collector.stats.errors = 2

        with patch("requests.post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = Mock()

            collector.send_failure_notification("Collection failed")

            # Check payload
            call_kwargs = mock_post.call_args
            payload = call_kwargs.kwargs["json"]

            assert "text" in payload
            assert "Collection Failed" in payload["text"]
            assert "total_fetched" in payload["text"]


class TestEdgeCases:
    """Additional edge case tests."""

    def test_empty_api_response(self):
        """Test handling of empty API response."""
        collector = DailyCollector(dry_run=True, days=1)

        with patch.object(collector.client, "get_daily_games", return_value={}):
            stats = collector.collect_all()

        assert stats.total_fetched == 0
        assert stats.errors == 0

    def test_api_error_handling(self):
        """Test that API errors are handled gracefully."""
        collector = DailyCollector(dry_run=True, days=2)

        def mock_api(day_offset, **kwargs):
            if day_offset == "d-1":
                raise Exception("API Error")
            return {"scores": {"tournament": {"match": []}}}

        with patch.object(collector.client, "get_daily_games", side_effect=mock_api):
            stats = collector.collect_all()

        # d-1 should have error recorded
        assert "d-1" in stats.day_stats
        assert "error" in stats.day_stats["d-1"]

        # d-2 should succeed
        assert stats.day_stats["d-2"].get("fetched") == 0

    def test_parse_various_date_formats(self):
        """Test parsing of various date formats."""
        collector = DailyCollector(dry_run=True)

        test_matches = [
            {
                "match_id": "1",
                "date": "2025-11-15",
                "time": "19:00",
                "status": "Finished",
                "home": {"name": "A", "totalscore": "100"},
                "away": {"name": "B", "totalscore": "95"},
            },
        ]

        for match in test_matches:
            result = collector._parse_match(match, "d-1")
            assert result is not None
            assert result["game_date"].year == 2025
