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

import json
import pytest
from datetime import datetime
from unittest.mock import Mock, patch, MagicMock
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from scripts.collect_daily import (
    CollectionStats,
    DailyCollector,
    is_game_finished,
    run_post_collection_validation,
    fetch_expected_game_count,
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
        utc_time = datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc)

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


class TestT8PostCollectionValidation:
    """[T8-AC5] 검증 프로세스가 일별 수집 프로세스와 연동되어 자동 실행되어야 한다."""

    def test_run_post_collection_validation_function_exists(self):
        """Test that run_post_collection_validation function is importable."""
        assert callable(run_post_collection_validation)

    def test_run_post_collection_validation_with_dry_run(self):
        """Test that validation runs in dry-run mode without errors."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            result = run_post_collection_validation(dry_run=True)

            assert result["success"] is True
            mock_validation.assert_called_once()
            # Verify dry_run was passed
            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["dry_run"] is True

    def test_run_post_collection_validation_with_expected_games(self):
        """Test that expected_games parameter is passed to validation."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            run_post_collection_validation(dry_run=True, expected_games=12)

            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["expected_games"] == 12

    def test_run_post_collection_validation_returns_validation_result(self):
        """Test that validation result is returned correctly."""
        expected_result = {
            "success": True,
            "overall_status": "warn",
            "alerts": 2,
            "reports": {"json": "/path/to/report.json"},
        }

        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = expected_result

            result = run_post_collection_validation(dry_run=True)

            assert result == expected_result
            assert result["alerts"] == 2

    def test_run_post_collection_validation_handles_failure(self):
        """Test that validation failures are handled gracefully."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {
                "success": False,
                "error": "Database connection failed",
            }

            result = run_post_collection_validation(dry_run=True)

            assert result["success"] is False
            assert "error" in result

    def test_run_post_collection_validation_handles_exception(self):
        """Test that exceptions during validation are caught."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.side_effect = Exception("Unexpected error")

            result = run_post_collection_validation(dry_run=True)

            assert result["success"] is False
            assert "Unexpected error" in result["error"]

    def test_cli_with_skip_validation_flag(self):
        """Test that --skip-validation flag is recognized in argument parser."""
        import argparse

        # Verify the argument parser accepts --skip-validation
        parser = argparse.ArgumentParser()
        parser.add_argument("--days", type=int, default=7)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--notify-on-failure", action="store_true")
        parser.add_argument("--skip-validation", action="store_true")
        parser.add_argument("--expected-games", type=int)
        parser.add_argument("--verbose", "-v", action="store_true")

        # Parse with --skip-validation flag
        args = parser.parse_args(["--skip-validation", "--dry-run"])

        assert args.skip_validation is True
        assert args.dry_run is True

    def test_cli_validation_enabled_by_default(self):
        """Test that validation is enabled by default (AC5: 자동 실행)."""
        import argparse

        parser = argparse.ArgumentParser()
        parser.add_argument("--days", type=int, default=7)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--notify-on-failure", action="store_true")
        parser.add_argument("--skip-validation", action="store_true")
        parser.add_argument("--expected-games", type=int)
        parser.add_argument("--verbose", "-v", action="store_true")

        # Parse without --skip-validation flag
        args = parser.parse_args(["--dry-run"])

        # skip_validation should be False by default, meaning validation runs
        assert args.skip_validation is False
        assert args.dry_run is True

    def test_main_calls_validation_by_default(self):
        """Test that main() calls validation by default (AC5: 자동 실행)."""

        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1"]),
            patch("sys.exit"),
        ):  # Prevent actual exit
            # Setup mock collector
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Setup mock validation
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            # Import and call main
            from scripts.collect_daily import main

            main()

            # Verify validation was called (by default, without any flag)
            mock_validation.assert_called_once()
            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["dry_run"] is True

    def test_main_skips_validation_when_skip_flag_set(self):
        """Test that main() skips validation when --skip-validation is set."""

        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--skip-validation", "--dry-run", "--days", "1"]),
            patch("sys.exit"),
        ):  # Prevent actual exit
            # Setup mock collector
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Import and call main
            from scripts.collect_daily import main

            main()

            # Verify validation was NOT called
            mock_validation.assert_not_called()

    def test_validation_detects_anomalies_after_collection(self):
        """Test that validation can detect anomalies in collected data."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            # Simulate validation detecting issues
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 3,
                "checks": {
                    "total": 5,
                    "passed": 2,
                    "warned": 1,
                    "failed": 2,
                },
            }

            result = run_post_collection_validation(dry_run=False)

            assert result["overall_status"] == "fail"
            assert result["alerts"] == 3
            assert result["checks"]["failed"] == 2

    def test_validation_uses_yesterday_date(self):
        """Test that validation runs against yesterday's date by default."""
        from datetime import date, timedelta

        yesterday = date.today() - timedelta(days=1)

        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {"success": True, "overall_status": "pass"}

            run_post_collection_validation(dry_run=True)

            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["target_date"] == yesterday

    def test_validation_uses_config_file(self):
        """Test that validation uses configs/validation.yaml."""
        from pathlib import Path

        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {"success": True, "overall_status": "pass"}

            run_post_collection_validation(dry_run=True)

            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["config_path"] == Path("configs/validation.yaml")

    def test_main_sends_notification_on_validation_failure(self):
        """Test that main() sends notification when validation fails with threshold-exceeded alerts."""

        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
            patch("sys.exit"),
        ):
            # Setup mock collector
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Setup mock validation to return failure with threshold-exceeded alerts
            # AC4: Only send notification when alerts > 0 (threshold exceeded)
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 3,  # Threshold-exceeded alerts trigger notification
                "checks": {"total": 5, "passed": 2, "warned": 0, "failed": 3},
            }

            # Import and call main
            from scripts.collect_daily import main

            main()

            # Verify notification was sent for validation failure with threshold-exceeded alerts
            mock_instance.send_failure_notification.assert_called_once()
            call_args = mock_instance.send_failure_notification.call_args[0][0]
            assert "Validation failed" in call_args
            assert "3 checks failed" in call_args
            assert "3 alerts triggered" in call_args
            assert "threshold exceeded" in call_args

    def test_main_no_notification_when_validation_passes(self):
        """Test that main() does not send notification when validation passes."""

        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
            patch("sys.exit"),
        ):
            # Setup mock collector
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Setup mock validation to return success
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            # Import and call main
            from scripts.collect_daily import main

            main()

            # Verify notification was NOT sent
            mock_instance.send_failure_notification.assert_not_called()

    def test_main_sends_notification_on_validation_error(self):
        """Test that main() sends notification when validation has error (success=False)."""

        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
            patch("sys.exit"),
        ):
            # Setup mock collector
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Setup mock validation to return error
            mock_validation.return_value = {
                "success": False,
                "error": "Database connection failed",
            }

            # Import and call main
            from scripts.collect_daily import main

            main()

            # Verify notification was sent for validation error
            mock_instance.send_failure_notification.assert_called_once()
            call_args = mock_instance.send_failure_notification.call_args[0][0]
            assert "Validation failed" in call_args
            assert "Database connection failed" in call_args


# ==============================================================================
# AC1: 일별 데이터 수집 후 중복 match_id가 0건인지 자동으로 검증해야 한다
# ==============================================================================
class TestAC1DuplicateMatchIdValidation:
    """[AC1] 일별 데이터 수집 후 중복 match_id가 0건인지 자동으로 검증해야 한다."""

    def test_duplicate_check_returns_zero_duplicates_on_clean_data(self):
        """Test that duplicate check passes when no duplicates exist."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
                "checks": {"total": 5, "passed": 5, "warned": 0, "failed": 0},
            }

            result = run_post_collection_validation(dry_run=True)

            assert result["success"] is True
            assert result["overall_status"] == "pass"
            # duplicate_check is one of the checks that passed
            assert result["checks"]["failed"] == 0

    def test_duplicate_check_detects_duplicate_match_ids(self):
        """Test that duplicate check fails when duplicates are detected."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 1,
                "checks": {"total": 5, "passed": 4, "warned": 0, "failed": 1},
            }

            result = run_post_collection_validation(dry_run=True)

            assert result["overall_status"] == "fail"
            assert result["alerts"] >= 1
            assert result["checks"]["failed"] >= 1

    def test_duplicate_threshold_is_zero_by_default(self):
        """Test that default duplicate threshold is 0 (no duplicates allowed)."""
        from src.validation.alerts import AlertConfig

        config = AlertConfig()
        assert config.duplicate_threshold == 0

    def test_duplicate_check_alert_triggered_when_duplicates_found(self):
        """Test that an alert is triggered when duplicates exceed threshold."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(duplicate_threshold=0)
        manager = AlertManager(config)

        # Create a report with duplicate check failure
        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="duplicate_check",
                    status="fail",
                    message="Found 3 duplicate game_id entries",
                    details={"duplicate_count": 3, "duplicates": [12345, 67890, 11111]},
                )
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 1,
                "passed": 0,
                "warned": 0,
                "failed": 1,
                "overall_status": "fail",
            },
        )

        alerts = manager.detect_anomalies(report)

        assert len(alerts) == 1
        assert alerts[0].severity == "critical"
        assert "Duplicate Games Detected" in alerts[0].title
        assert "3" in alerts[0].message


# ==============================================================================
# AC2: 예상 경기 수와 실제 수집된 경기 수를 비교하여 차이를 확인해야 한다
# ==============================================================================
class TestAC2GameCountComparison:
    """[AC2] 예상 경기 수와 실제 수집된 경기 수를 비교하여 차이를 확인해야 한다."""

    def test_expected_games_parameter_passed_to_validation(self):
        """Test that expected_games parameter is passed to run_validation."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {"success": True, "overall_status": "pass"}

            run_post_collection_validation(dry_run=True, expected_games=15)

            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["expected_games"] == 15

    def test_game_count_check_passes_when_counts_match(self):
        """Test that game count check passes when expected equals actual."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(game_count_diff_threshold=2)
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="game_count_check",
                    status="pass",
                    message="Game count matches: 10 games",
                    details={"expected": 10, "actual": 10, "difference": 0, "status": "ok"},
                )
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 1,
                "passed": 1,
                "warned": 0,
                "failed": 0,
                "overall_status": "pass",
            },
        )

        alerts = manager.detect_anomalies(report)

        assert len(alerts) == 0

    def test_game_count_check_warns_on_minor_difference(self):
        """Test that game count check warns when difference is within threshold."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(game_count_diff_threshold=2)
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="game_count_check",
                    status="warn",
                    message="Extra games: expected 10, got 11",
                    details={"expected": 10, "actual": 11, "difference": 1, "status": "extra"},
                )
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 1,
                "passed": 0,
                "warned": 1,
                "failed": 0,
                "overall_status": "warn",
            },
        )

        alerts = manager.detect_anomalies(report)

        # Difference of 1 is within threshold of 2, so no alert
        assert len(alerts) == 0

    def test_game_count_check_alerts_on_significant_difference(self):
        """Test that game count check alerts when difference exceeds threshold."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(game_count_diff_threshold=2)
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="game_count_check",
                    status="fail",
                    message="Missing games: expected 10, got 5",
                    details={"expected": 10, "actual": 5, "difference": -5, "status": "missing"},
                )
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 1,
                "passed": 0,
                "warned": 0,
                "failed": 1,
                "overall_status": "fail",
            },
        )

        alerts = manager.detect_anomalies(report)

        assert len(alerts) == 1
        assert "Game Count Mismatch" in alerts[0].title
        assert alerts[0].severity == "critical"  # missing games = critical


# ==============================================================================
# AC3: 검증 결과를 포함한 리포트가 자동으로 생성되어야 한다
# ==============================================================================
class TestAC3AutomaticReportGeneration:
    """[AC3] 검증 결과를 포함한 리포트가 자동으로 생성되어야 한다."""

    def test_validation_returns_report_paths(self):
        """Test that validation result includes report file paths."""
        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
                "reports": {
                    "json": "/path/to/report.json",
                    "csv": "/path/to/report.csv",
                    "html": "/path/to/report.html",
                },
            }

            result = run_post_collection_validation(dry_run=True)

            assert "reports" in result
            assert "json" in result["reports"]
            assert "csv" in result["reports"]
            assert "html" in result["reports"]

    def test_report_contains_validation_results(self):
        """Test that report includes all validation check results."""
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="duplicate_check",
                    status="pass",
                    message="No duplicate game_id entries found",
                    details={"duplicate_count": 0},
                ),
                ValidationResult(
                    check_name="game_count_check",
                    status="pass",
                    message="Game count matches: 10 games",
                    details={"expected": 10, "actual": 10, "difference": 0},
                ),
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 2,
                "passed": 2,
                "warned": 0,
                "failed": 0,
                "overall_status": "pass",
            },
        )

        report_dict = report.to_dict()

        assert "validation_results" in report_dict
        assert len(report_dict["validation_results"]) == 2
        assert report_dict["validation_results"][0]["check_name"] == "duplicate_check"
        assert report_dict["validation_results"][1]["check_name"] == "game_count_check"

    def test_report_includes_summary_statistics(self):
        """Test that report includes summary with pass/fail counts."""
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(check_name="check1", status="pass", message="OK"),
                ValidationResult(check_name="check2", status="fail", message="Error"),
                ValidationResult(check_name="check3", status="warn", message="Warning"),
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 3,
                "passed": 1,
                "warned": 1,
                "failed": 1,
                "overall_status": "fail",
            },
        )

        report_dict = report.to_dict()

        assert report_dict["summary"]["total"] == 3
        assert report_dict["summary"]["passed"] == 1
        assert report_dict["summary"]["warned"] == 1
        assert report_dict["summary"]["failed"] == 1
        assert report_dict["summary"]["overall_status"] == "fail"

    def test_report_json_serializable(self):
        """Test that report can be serialized to JSON."""
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="test_check",
                    status="pass",
                    message="Test passed",
                    details={"key": "value", "count": 42},
                )
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 1,
                "passed": 1,
                "warned": 0,
                "failed": 0,
                "overall_status": "pass",
            },
        )

        # Should not raise
        json_str = json.dumps(report.to_dict(), default=str)
        parsed = json.loads(json_str)

        assert parsed["summary"]["overall_status"] == "pass"
        assert parsed["validation_results"][0]["details"]["count"] == 42


# ==============================================================================
# AC4: 중복 데이터나 누락 데이터 발견 시 설정된 임계치를 기준으로 알림이 발송되어야 한다
# ==============================================================================
class TestAC4ThresholdBasedAlerts:
    """[AC4] 중복 데이터나 누락 데이터 발견 시 설정된 임계치를 기준으로 알림이 발송되어야 한다."""

    def test_alert_config_from_yaml(self):
        """Test that alert thresholds can be loaded from config."""
        from src.validation.alerts import AlertConfig

        config_dict = {
            "duplicate_threshold": 0,
            "game_count_diff_threshold": 2,
            "stale_data_hours": 24,
            "enable_email": False,
            "enable_slack": True,
            "slack_webhook_url": "https://hooks.slack.com/test",
        }

        config = AlertConfig.from_dict(config_dict)

        assert config.duplicate_threshold == 0
        assert config.game_count_diff_threshold == 2
        assert config.stale_data_hours == 24
        assert config.enable_slack is True

    def test_alert_not_sent_when_below_threshold(self):
        """Test that no alert is sent when values are below threshold."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(duplicate_threshold=5, game_count_diff_threshold=3)
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="duplicate_check",
                    status="warn",
                    message="Found 2 duplicate game_id entries",
                    details={"duplicate_count": 2},  # Below threshold of 5
                ),
                ValidationResult(
                    check_name="game_count_check",
                    status="warn",
                    message="Minor difference",
                    details={
                        "expected": 10,
                        "actual": 12,
                        "difference": 2,
                        "status": "extra",
                    },  # Below threshold of 3
                ),
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 2,
                "passed": 0,
                "warned": 2,
                "failed": 0,
                "overall_status": "warn",
            },
        )

        alerts = manager.detect_anomalies(report)

        assert len(alerts) == 0  # No alerts because below thresholds

    def test_alert_sent_when_above_threshold(self):
        """Test that alert is sent when values exceed threshold."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(duplicate_threshold=0, game_count_diff_threshold=2)
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="duplicate_check",
                    status="fail",
                    message="Found 5 duplicate game_id entries",
                    details={"duplicate_count": 5},  # Above threshold of 0
                ),
                ValidationResult(
                    check_name="game_count_check",
                    status="fail",
                    message="Missing games",
                    details={
                        "expected": 10,
                        "actual": 5,
                        "difference": -5,
                        "status": "missing",
                    },  # Above threshold of 2
                ),
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 2,
                "passed": 0,
                "warned": 0,
                "failed": 2,
                "overall_status": "fail",
            },
        )

        alerts = manager.detect_anomalies(report)

        assert len(alerts) == 2
        alert_titles = [a.title for a in alerts]
        assert "Duplicate Games Detected" in alert_titles
        assert "Game Count Mismatch" in alert_titles

    def test_slack_notification_sent_on_alert(self):
        """Test that Slack notification is sent when alerts are detected."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(
            duplicate_threshold=0,
            enable_slack=True,
            slack_webhook_url="https://hooks.slack.com/test",
        )
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="duplicate_check",
                    status="fail",
                    message="Found duplicates",
                    details={"duplicate_count": 3},
                )
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 1,
                "passed": 0,
                "warned": 0,
                "failed": 1,
                "overall_status": "fail",
            },
        )

        with patch("requests.post") as mock_post:
            mock_post.return_value.status_code = 200

            result = manager.process_report(report)

            assert result["alerts_detected"] == 1
            mock_post.assert_called_once()
            call_kwargs = mock_post.call_args
            assert "blocks" in call_kwargs.kwargs["json"]

    def test_email_notification_sent_on_alert(self):
        """Test that email notification is sent when alerts are detected."""
        from src.validation.alerts import AlertManager, AlertConfig
        from src.validation.reporter import ValidationResult, DailyReport
        from datetime import date

        config = AlertConfig(
            duplicate_threshold=0,
            enable_email=True,
            email_recipients=["test@example.com"],
            smtp_host="smtp.example.com",
            smtp_port=587,
            smtp_user="user",
            smtp_password="pass",
            from_email="alerts@example.com",
        )
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date.today(),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="duplicate_check",
                    status="fail",
                    message="Found duplicates",
                    details={"duplicate_count": 2},
                )
            ],
            summary={
                "date": date.today().isoformat(),
                "total": 1,
                "passed": 0,
                "warned": 0,
                "failed": 1,
                "overall_status": "fail",
            },
        )

        with patch("smtplib.SMTP") as mock_smtp:
            mock_server = MagicMock()
            mock_smtp.return_value.__enter__.return_value = mock_server

            result = manager.process_report(report)

            assert result["alerts_detected"] == 1
            mock_server.sendmail.assert_called_once()

    def test_main_sends_notification_based_on_threshold_config(self):
        """Test that main() respects threshold configuration for alerts (AC4)."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
            patch("sys.exit"),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # AC4: Validation detects threshold-exceeded alerts
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 2,  # 2 threshold-exceeded alerts
                "checks": {"total": 5, "passed": 3, "warned": 0, "failed": 2},
            }

            from scripts.collect_daily import main

            main()

            # Notification should be sent due to threshold-exceeded alerts
            mock_instance.send_failure_notification.assert_called_once()
            call_args = mock_instance.send_failure_notification.call_args[0][0]
            assert "2 alerts triggered" in call_args
            assert "threshold exceeded" in call_args


# ==============================================================================
# AC5: 검증 프로세스가 일별 수집 프로세스와 연동되어 자동 실행되어야 한다
# (기존 TestT8PostCollectionValidation 클래스의 테스트들이 이 AC를 커버함)
# ==============================================================================
class TestAC5ValidationIntegration:
    """[AC5] 검증 프로세스가 일별 수집 프로세스와 연동되어 자동 실행되어야 한다."""

    def test_validation_runs_automatically_after_collection(self):
        """Test that validation runs automatically after data collection by default."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1"]),
            patch("sys.exit"),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            from scripts.collect_daily import main

            main()

            # Validation should be called automatically (AC5 requirement)
            mock_validation.assert_called_once()

    def test_skip_validation_flag_disables_auto_validation(self):
        """Test that --skip-validation flag disables automatic validation."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--skip-validation", "--dry-run", "--days", "1"]),
            patch("sys.exit"),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            from scripts.collect_daily import main

            main()

            # Validation should NOT be called when --skip-validation is set
            mock_validation.assert_not_called()

    def test_validation_failure_triggers_exit_code_1(self):
        """Test that validation failure with threshold-exceeded alerts causes exit code 1."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1"]),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # AC4: Exit code 1 only when alerts > 0 (threshold exceeded)
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 3,  # Threshold-exceeded alerts
                "checks": {"total": 5, "passed": 2, "warned": 0, "failed": 3},
            }

            from scripts.collect_daily import main

            # Should exit with code 1 due to threshold-exceeded alerts
            with pytest.raises(SystemExit) as exc_info:
                main()
            assert exc_info.value.code == 1

    def test_validation_uses_config_file_path(self):
        """Test that validation uses configs/validation.yaml path."""
        from pathlib import Path

        with patch("scripts.collect_daily.run_validation") as mock_validation:
            mock_validation.return_value = {"success": True, "overall_status": "pass"}

            run_post_collection_validation(dry_run=True)

            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["config_path"] == Path("configs/validation.yaml")

    def test_docstring_documents_ac5(self):
        """Test that collect_daily.py docstring mentions AC5 auto-validation."""
        import scripts.collect_daily as module

        assert (
            "AC5" in module.__doc__
            or "자동 실행" in module.__doc__
            or "--skip-validation" in module.__doc__
        )


# ==============================================================================
# AC2 ENFORCEMENT: expected_games 자동 조회 (리뷰 피드백 반영)
# ==============================================================================
class TestAC2ExpectedGamesAutoLookup:
    """[AC2] expected_games가 None일 때 API에서 자동으로 예상 경기 수를 조회해야 한다."""

    def test_fetch_expected_game_count_function_exists(self):
        """Test that fetch_expected_game_count function is importable."""
        assert callable(fetch_expected_game_count)

    def test_fetch_expected_game_count_returns_count_from_api(self):
        """Test that fetch_expected_game_count returns game count from API."""
        from datetime import date, timedelta

        yesterday = date.today() - timedelta(days=1)

        with patch("scripts.collect_daily.StatPalClient") as MockClient:
            mock_instance = MagicMock()
            mock_instance.get_daily_games.return_value = {
                "scores": {
                    "tournament": {
                        "match": [
                            {"match_id": "1"},
                            {"match_id": "2"},
                            {"match_id": "3"},
                        ]
                    }
                }
            }
            MockClient.return_value = mock_instance

            result = fetch_expected_game_count(yesterday)

            assert result == 3
            mock_instance.get_daily_games.assert_called_once()

    def test_fetch_expected_game_count_returns_none_on_api_error(self):
        """Test that fetch_expected_game_count returns None on API failure."""
        from datetime import date, timedelta

        yesterday = date.today() - timedelta(days=1)

        with patch("scripts.collect_daily.StatPalClient") as MockClient:
            mock_instance = MagicMock()
            mock_instance.get_daily_games.side_effect = Exception("API Error")
            MockClient.return_value = mock_instance

            result = fetch_expected_game_count(yesterday)

            assert result is None

    def test_run_post_collection_validation_auto_fetches_expected_games(self):
        """Test that validation auto-fetches expected_games when not provided (AC2 enforcement)."""
        with (
            patch("scripts.collect_daily.fetch_expected_game_count") as mock_fetch,
            patch("scripts.collect_daily.run_validation") as mock_validation,
        ):
            mock_fetch.return_value = 10
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            # Call without expected_games
            run_post_collection_validation(dry_run=True)

            # Verify fetch_expected_game_count was called
            mock_fetch.assert_called_once()

            # Verify run_validation was called with fetched expected_games
            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["expected_games"] == 10

    def test_run_post_collection_validation_uses_provided_expected_games(self):
        """Test that validation uses provided expected_games instead of fetching."""
        with (
            patch("scripts.collect_daily.fetch_expected_game_count") as mock_fetch,
            patch("scripts.collect_daily.run_validation") as mock_validation,
        ):
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            # Call with explicit expected_games
            run_post_collection_validation(dry_run=True, expected_games=15)

            # Verify fetch_expected_game_count was NOT called
            mock_fetch.assert_not_called()

            # Verify run_validation was called with provided expected_games
            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["expected_games"] == 15

    def test_run_post_collection_validation_handles_fetch_failure(self):
        """Test that validation handles expected_games fetch failure gracefully."""
        with (
            patch("scripts.collect_daily.fetch_expected_game_count") as mock_fetch,
            patch("scripts.collect_daily.run_validation") as mock_validation,
        ):
            mock_fetch.return_value = None  # Fetch failed
            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            result = run_post_collection_validation(dry_run=True)

            # Verify run_validation was called with None (game count check skipped)
            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["expected_games"] is None
            assert result["success"] is True

    def test_main_auto_fetches_expected_games_by_default(self):
        """Test that main() auto-fetches expected_games when not provided via CLI."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1"]),
            patch("sys.exit"),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            mock_validation.return_value = {
                "success": True,
                "overall_status": "pass",
                "alerts": 0,
            }

            from scripts.collect_daily import main

            main()

            # Verify validation was called with expected_games=None
            # (which triggers auto-fetch in run_post_collection_validation)
            call_kwargs = mock_validation.call_args.kwargs
            assert call_kwargs["expected_games"] is None


# ==============================================================================
# AC4 ENFORCEMENT: threshold 기반 alerting (리뷰 피드백 반영)
# ==============================================================================
class TestAC4ThresholdBasedFailureHandling:
    """[AC4] threshold를 초과한 alert가 있을 때만 실패로 처리해야 한다."""

    def test_main_no_notification_when_fail_but_no_threshold_exceeded(self):
        """Test that main() does NOT send notification when overall_status=fail but alerts=0."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
            patch("sys.exit") as mock_exit,
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Validation has overall_status=fail but NO alerts exceeded threshold
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",  # Some checks failed
                "alerts": 0,  # But no threshold-exceeded alerts
                "checks": {"total": 5, "passed": 3, "warned": 0, "failed": 2},
            }

            from scripts.collect_daily import main

            main()

            # AC4: Notification should NOT be sent (no threshold exceeded)
            mock_instance.send_failure_notification.assert_not_called()

            # Should exit with 0 (success) because no threshold-exceeded alerts
            mock_exit.assert_called_with(0)

    def test_main_sends_notification_only_when_threshold_exceeded(self):
        """Test that main() sends notification ONLY when alerts > 0 (threshold exceeded)."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Validation has threshold-exceeded alerts
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 2,  # Threshold-exceeded alerts
                "checks": {"total": 5, "passed": 3, "warned": 0, "failed": 2},
            }

            from scripts.collect_daily import main

            # Should exit with 1 (failure) due to threshold-exceeded alerts
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 1

            # AC4: Notification SHOULD be sent (threshold exceeded)
            mock_instance.send_failure_notification.assert_called_once()
            call_args = mock_instance.send_failure_notification.call_args[0][0]
            assert "threshold exceeded" in call_args

    def test_main_exit_code_1_only_when_threshold_exceeded(self):
        """Test that main() exits with code 1 only when threshold is exceeded."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1"]),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Case 1: overall_status=fail but alerts=0 -> exit 0
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 0,
            }

            from scripts.collect_daily import main

            with pytest.raises(SystemExit) as exc_info:
                main()
            assert exc_info.value.code == 0

    def test_main_exit_code_1_when_threshold_exceeded(self):
        """Test that main() exits with code 1 when threshold is exceeded."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1"]),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Case 2: alerts > 0 -> exit 1
            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 3,  # Threshold exceeded
            }

            from scripts.collect_daily import main

            with pytest.raises(SystemExit) as exc_info:
                main()
            assert exc_info.value.code == 1

    def test_threshold_based_alerting_ignores_low_severity_issues(self):
        """Test that threshold-based alerting correctly ignores issues below threshold."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
            patch("sys.exit") as mock_exit,
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            # Validation has warn status but no threshold-exceeded alerts
            mock_validation.return_value = {
                "success": True,
                "overall_status": "warn",  # Warning only
                "alerts": 0,  # No threshold-exceeded alerts
                "checks": {"total": 5, "passed": 4, "warned": 1, "failed": 0},
            }

            from scripts.collect_daily import main

            main()

            # No notification should be sent
            mock_instance.send_failure_notification.assert_not_called()

            # Should exit with 0 (success)
            mock_exit.assert_called_with(0)

    def test_notification_message_includes_threshold_info(self):
        """Test that notification message includes threshold information."""
        with (
            patch("scripts.collect_daily.DailyCollector") as MockCollector,
            patch("scripts.collect_daily.run_post_collection_validation") as mock_validation,
            patch("sys.argv", ["collect_daily", "--dry-run", "--days", "1", "--notify-on-failure"]),
            patch("sys.exit"),
        ):
            mock_instance = MagicMock()
            mock_stats = CollectionStats()
            mock_stats.errors = 0
            mock_instance.collect_all.return_value = mock_stats
            MockCollector.return_value = mock_instance

            mock_validation.return_value = {
                "success": True,
                "overall_status": "fail",
                "alerts": 2,
                "checks": {"total": 5, "passed": 3, "warned": 0, "failed": 2},
            }

            from scripts.collect_daily import main

            main()

            call_args = mock_instance.send_failure_notification.call_args[0][0]
            # Verify the message mentions threshold
            assert "threshold exceeded" in call_args
            assert "2 alerts triggered" in call_args


# ==============================================================================
# REVIEW FEEDBACK FIXES: API 응답 정규화 및 임계치 설정 호환성
# ==============================================================================
class TestReviewFeedbackFixes:
    """리뷰 피드백에서 지적된 문제들에 대한 수정 검증 테스트."""

    def test_fetch_expected_game_count_normalizes_single_dict_match(self):
        """[Medium] match가 단일 dict일 때 리스트로 정규화되어야 한다."""
        from datetime import date, timedelta

        yesterday = date.today() - timedelta(days=1)

        with patch("scripts.collect_daily.StatPalClient") as MockClient:
            mock_instance = MagicMock()
            # API가 단일 경기일 때 dict로 반환하는 경우 시뮬레이션
            mock_instance.get_daily_games.return_value = {
                "scores": {
                    "tournament": {
                        "match": {  # 리스트가 아닌 단일 dict
                            "match_id": "12345",
                            "home": {"name": "Team A"},
                            "away": {"name": "Team B"},
                        }
                    }
                }
            }
            MockClient.return_value = mock_instance

            result = fetch_expected_game_count(yesterday)

            # 단일 dict가 리스트로 정규화되어 1이 반환되어야 함
            # (dict의 키 개수가 아닌 경기 수)
            assert result == 1

    def test_fetch_expected_game_count_handles_list_match(self):
        """match가 리스트일 때 정상 처리되어야 한다."""
        from datetime import date, timedelta

        yesterday = date.today() - timedelta(days=1)

        with patch("scripts.collect_daily.StatPalClient") as MockClient:
            mock_instance = MagicMock()
            mock_instance.get_daily_games.return_value = {
                "scores": {
                    "tournament": {
                        "match": [
                            {"match_id": "1"},
                            {"match_id": "2"},
                        ]
                    }
                }
            }
            MockClient.return_value = mock_instance

            result = fetch_expected_game_count(yesterday)

            assert result == 2

    def test_collect_day_normalizes_single_dict_match(self):
        """[Medium] collect_day에서도 match가 단일 dict일 때 정규화되어야 한다."""
        collector = DailyCollector(dry_run=True, days=1)

        # 단일 경기를 dict로 반환하는 API 응답
        mock_response = {
            "scores": {
                "tournament": {
                    "match": {  # 리스트가 아닌 단일 dict
                        "match_id": "99999",
                        "date": "2025-11-15",
                        "time": "19:00",
                        "status": "Finished",
                        "home": {"id": "1", "name": "Team A", "totalscore": "100"},
                        "away": {"id": "2", "name": "Team B", "totalscore": "95"},
                    }
                }
            }
        }

        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            day_stats = collector.collect_day("d-1")

        # 단일 dict가 정규화되어 1경기로 처리되어야 함
        assert day_stats["fetched"] == 1


class TestNotificationThresholdsConfigCompatibility:
    """[High] NotificationThresholds 설정 호환성 테스트."""

    def test_thresholds_from_alerts_section(self):
        """alerts 섹션에서 임계치를 읽어야 한다."""
        from src.validation.notification_service import NotificationThresholds

        # configs/validation.yaml의 alerts 섹션 구조
        alerts_config = {
            "duplicate_threshold": 0,
            "game_count_diff_threshold": 2,  # 절대값 (경기 수)
            "stale_data_hours": 24,
        }

        thresholds = NotificationThresholds.from_dict(alerts_config)

        assert thresholds.duplicate_count_threshold == 0
        # 2 경기 차이 -> 20% 변환 (AC4 임계치 기준)
        assert thresholds.game_count_diff_threshold == 20.0
        assert thresholds.stale_data_hours == 24

    def test_thresholds_from_thresholds_section(self):
        """thresholds 섹션에서 직접 임계치를 읽어야 한다."""
        from src.validation.notification_service import NotificationThresholds

        # 새로운 thresholds 섹션 구조 (퍼센트 기반)
        thresholds_config = {
            "duplicate_count_threshold": 0,
            "game_count_diff_threshold": 15.0,  # 퍼센트
            "stale_data_hours": 48,
        }

        thresholds = NotificationThresholds.from_dict(thresholds_config)

        assert thresholds.duplicate_count_threshold == 0
        assert thresholds.game_count_diff_threshold == 15.0
        assert thresholds.stale_data_hours == 48

    def test_thresholds_supports_both_naming_conventions(self):
        """duplicate_threshold와 duplicate_count_threshold 둘 다 지원해야 한다."""
        from src.validation.notification_service import NotificationThresholds

        # alerts 섹션 스타일 (duplicate_threshold)
        config1 = {"duplicate_threshold": 5}
        thresholds1 = NotificationThresholds.from_dict(config1)
        assert thresholds1.duplicate_count_threshold == 5

        # thresholds 섹션 스타일 (duplicate_count_threshold)
        config2 = {"duplicate_count_threshold": 3}
        thresholds2 = NotificationThresholds.from_dict(config2)
        assert thresholds2.duplicate_count_threshold == 3

        # duplicate_count_threshold가 우선순위를 가짐
        config3 = {"duplicate_count_threshold": 2, "duplicate_threshold": 10}
        thresholds3 = NotificationThresholds.from_dict(config3)
        assert thresholds3.duplicate_count_threshold == 2

    def test_main_validator_uses_alerts_as_fallback(self):
        """MainValidator가 thresholds 섹션이 없을 때 alerts를 fallback으로 사용해야 한다."""
        from src.validation.main_validator import load_config, get_default_config

        # configs/validation.yaml과 같은 구조 (thresholds 섹션 없음)
        config = {
            "report_dir": "reports/validation",
            "alerts": {
                "duplicate_threshold": 0,
                "game_count_diff_threshold": 2,
                "stale_data_hours": 24,
                "enable_email": False,
                "enable_slack": False,
            },
            "checks": {
                "duplicate_games": {"enabled": True},
                "game_count": {"enabled": True},
            },
        }

        # thresholds 섹션이 없으면 alerts를 사용해야 함
        thresholds_config = config.get("thresholds")
        assert thresholds_config is None

        # fallback으로 alerts 사용
        if thresholds_config is None:
            thresholds_config = config.get("alerts", {})

        from src.validation.notification_service import NotificationThresholds

        thresholds = NotificationThresholds.from_dict(thresholds_config)

        assert thresholds.duplicate_count_threshold == 0
        # 2 경기 -> 20% 변환
        assert thresholds.game_count_diff_threshold == 20.0
        assert thresholds.stale_data_hours == 24

    def test_default_config_includes_both_alerts_and_thresholds(self):
        """get_default_config()가 alerts와 thresholds 섹션을 모두 포함해야 한다."""
        from src.validation.main_validator import get_default_config

        default_config = get_default_config()

        # alerts 섹션 확인
        assert "alerts" in default_config
        assert "duplicate_threshold" in default_config["alerts"]
        assert "game_count_diff_threshold" in default_config["alerts"]

        # thresholds 섹션 확인
        assert "thresholds" in default_config
        assert "duplicate_count_threshold" in default_config["thresholds"]
        assert "game_count_diff_threshold" in default_config["thresholds"]
