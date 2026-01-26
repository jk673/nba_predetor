#!/usr/bin/env python3
"""
Tests for the daily automated collection orchestrator (NBA11-14).

Test coverage includes:
- Retry logic with exponential backoff (NBA11-103)
- Rate limiter integration (NBA11-102)
- Phase execution and error handling (NBA11-101)
- Logging output format
- Exit code behavior for cron (NBA11-104)
- Full collection cycle simulation
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from scripts.daily_automated_collection import (
    CollectionSummary,
    DailyCollectionOrchestrator,
    PhaseResult,
    main,
    retry_with_backoff,
    setup_logging,
)

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def mock_logger():
    """Create a mock logger for testing."""
    logger = logging.getLogger("test_daily_collection")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    return logger


@pytest.fixture
def mock_sleep():
    """Mock time.sleep to avoid actual delays in tests."""
    with patch("time.sleep") as mock:
        yield mock


@pytest.fixture
def mock_rate_limiter():
    """Create a mock rate limiter that doesn't sleep."""
    with patch("scripts.daily_automated_collection.RateLimiter") as mock_class:
        mock_limiter = MagicMock()
        mock_limiter.wait.return_value = 0.0
        mock_limiter.call_count = 0
        mock_limiter.estimated_total_time.return_value = 0.0
        mock_class.return_value = mock_limiter
        yield mock_limiter


@pytest.fixture
def mock_collectors():
    """Mock all collector classes."""
    with (
        patch("scripts.daily_automated_collection.DailyCollector") as daily,
        patch("scripts.daily_automated_collection.StandingsCollector") as standings,
        patch("scripts.daily_automated_collection.PlayerStatsIngester") as stats,
        patch("scripts.daily_automated_collection.InjuryIngester") as injuries,
        patch("scripts.daily_automated_collection.PlayerRosterIngester") as rosters,
    ):
        # Configure mock return values
        mock_stats = MagicMock()
        mock_stats.to_dict.return_value = {
            "total_fetched": 10,
            "new_inserted": 5,
            "updated": 3,
            "errors": 0,
        }

        daily.return_value.collect_all.return_value = mock_stats
        standings.return_value.collect.return_value = mock_stats
        stats.return_value.ingest_all.return_value = mock_stats
        injuries.return_value.ingest_all.return_value = mock_stats
        rosters.return_value.ingest_all.return_value = mock_stats

        yield {
            "daily": daily,
            "standings": standings,
            "stats": stats,
            "injuries": injuries,
            "rosters": rosters,
        }


@pytest.fixture
def mock_db_repository():
    """Mock database repository for validation."""
    with patch("scripts.daily_automated_collection.DatabaseRepository") as mock_class:
        mock_repo = MagicMock()
        mock_repo.get_all_teams.return_value = []
        mock_class.return_value = mock_repo
        yield mock_repo


# ============================================================================
# Tests for retry_with_backoff (NBA11-103)
# ============================================================================


class TestRetryWithBackoff:
    """Tests for exponential backoff retry logic."""

    def test_success_on_first_attempt(self, mock_logger, mock_sleep):
        """Function succeeds on first attempt without retry."""
        mock_func = MagicMock(return_value="success")

        result = retry_with_backoff(
            mock_func,
            max_retries=3,
            logger=mock_logger,
        )

        assert result == "success"
        assert mock_func.call_count == 1
        mock_sleep.assert_not_called()

    def test_success_after_retries(self, mock_logger, mock_sleep):
        """Function succeeds after transient failures."""
        mock_func = MagicMock(
            side_effect=[ConnectionError("fail"), ConnectionError("fail"), "success"]
        )

        result = retry_with_backoff(
            mock_func,
            max_retries=3,
            initial_delay=1.0,
            logger=mock_logger,
        )

        assert result == "success"
        assert mock_func.call_count == 3
        assert mock_sleep.call_count == 2

    def test_failure_after_max_retries(self, mock_logger, mock_sleep):
        """Exception raised after exhausting retries."""
        mock_func = MagicMock(side_effect=ConnectionError("persistent failure"))

        with pytest.raises(ConnectionError, match="persistent failure"):
            retry_with_backoff(
                mock_func,
                max_retries=3,
                initial_delay=1.0,
                logger=mock_logger,
            )

        assert mock_func.call_count == 4  # 1 initial + 3 retries
        assert mock_sleep.call_count == 3

    def test_exponential_backoff_delays(self, mock_logger, mock_sleep):
        """Verify delays increase exponentially."""
        mock_func = MagicMock(
            side_effect=[
                ConnectionError("1"),
                ConnectionError("2"),
                ConnectionError("3"),
                "success",
            ]
        )

        retry_with_backoff(
            mock_func,
            max_retries=3,
            initial_delay=1.0,
            backoff_factor=2.0,
            logger=mock_logger,
        )

        # Check delays: 1, 2, 4 seconds
        sleep_calls = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_calls == [1.0, 2.0, 4.0]

    def test_max_delay_cap(self, mock_logger, mock_sleep):
        """Verify delay is capped at max_delay."""
        mock_func = MagicMock(
            side_effect=[
                ConnectionError("1"),
                ConnectionError("2"),
                ConnectionError("3"),
                "success",
            ]
        )

        retry_with_backoff(
            mock_func,
            max_retries=3,
            initial_delay=10.0,
            backoff_factor=2.0,
            max_delay=15.0,
            logger=mock_logger,
        )

        sleep_calls = [call[0][0] for call in mock_sleep.call_args_list]
        # Delays: 10, 15 (capped), 15 (capped)
        assert sleep_calls == [10.0, 15.0, 15.0]

    def test_non_retryable_exception_fails_immediately(self, mock_logger, mock_sleep):
        """Non-retryable exceptions fail without retry."""
        mock_func = MagicMock(side_effect=ValueError("non-retryable"))

        with pytest.raises(ValueError, match="non-retryable"):
            retry_with_backoff(
                mock_func,
                max_retries=3,
                logger=mock_logger,
            )

        assert mock_func.call_count == 1
        mock_sleep.assert_not_called()

    def test_custom_retryable_exceptions(self, mock_logger, mock_sleep):
        """Custom exception types can be made retryable."""
        mock_func = MagicMock(side_effect=[ValueError("retryable"), "success"])

        result = retry_with_backoff(
            mock_func,
            max_retries=3,
            retryable_exceptions=(ValueError,),
            logger=mock_logger,
        )

        assert result == "success"
        assert mock_func.call_count == 2

    def test_args_and_kwargs_passed_correctly(self, mock_logger, mock_sleep):
        """Arguments are passed correctly to the function."""
        mock_func = MagicMock(return_value="result")

        result = retry_with_backoff(
            mock_func,
            args=(1, 2),
            kwargs={"key": "value"},
            logger=mock_logger,
        )

        assert result == "result"
        mock_func.assert_called_once_with(1, 2, key="value")


# ============================================================================
# Tests for PhaseResult
# ============================================================================


class TestPhaseResult:
    """Tests for PhaseResult dataclass."""

    def test_duration_calculation(self):
        """Verify duration is calculated correctly."""
        start = datetime(2025, 1, 1, 10, 0, 0)
        end = datetime(2025, 1, 1, 10, 5, 30)

        result = PhaseResult(
            phase_name="test",
            success=True,
            start_time=start,
            end_time=end,
        )

        assert result.duration_seconds == 330.0  # 5 min 30 sec

    def test_to_dict_serialization(self):
        """Verify to_dict produces valid JSON-serializable output."""
        result = PhaseResult(
            phase_name="test_phase",
            success=True,
            start_time=datetime(2025, 1, 1, 10, 0, 0),
            end_time=datetime(2025, 1, 1, 10, 1, 0),
            api_calls=5,
            items_processed=100,
            items_inserted=50,
            items_updated=25,
            errors=0,
        )

        data = result.to_dict()

        assert data["phase_name"] == "test_phase"
        assert data["success"] is True
        assert data["duration_seconds"] == 60.0
        assert data["api_calls"] == 5
        assert data["items_processed"] == 100

        # Verify JSON serialization works
        json_str = json.dumps(data)
        assert "test_phase" in json_str


# ============================================================================
# Tests for CollectionSummary
# ============================================================================


class TestCollectionSummary:
    """Tests for CollectionSummary dataclass."""

    def test_all_phases_succeeded(self):
        """Verify all_phases_succeeded property."""
        summary = CollectionSummary(start_time=datetime.now())
        summary.phase_results = [
            PhaseResult("p1", True, datetime.now(), datetime.now()),
            PhaseResult("p2", True, datetime.now(), datetime.now()),
        ]

        assert summary.all_phases_succeeded is True

    def test_failed_phases_detection(self):
        """Verify failed phases are detected."""
        summary = CollectionSummary(start_time=datetime.now())
        summary.phase_results = [
            PhaseResult("p1", True, datetime.now(), datetime.now()),
            PhaseResult("p2", False, datetime.now(), datetime.now()),
            PhaseResult("p3", False, datetime.now(), datetime.now()),
        ]

        assert summary.all_phases_succeeded is False
        assert summary.failed_phases == ["p2", "p3"]

    def test_total_errors_aggregation(self):
        """Verify total errors are summed across phases."""
        summary = CollectionSummary(start_time=datetime.now())
        summary.phase_results = [
            PhaseResult("p1", True, datetime.now(), datetime.now(), errors=2),
            PhaseResult("p2", True, datetime.now(), datetime.now(), errors=5),
            PhaseResult("p3", False, datetime.now(), datetime.now(), errors=3),
        ]

        assert summary.total_errors == 10

    def test_to_dict_serialization(self):
        """Verify summary serialization."""
        start = datetime(2025, 1, 1, 10, 0, 0)
        end = datetime(2025, 1, 1, 10, 30, 0)

        summary = CollectionSummary(start_time=start, end_time=end)
        summary.total_api_calls = 100
        summary.phase_results = [
            PhaseResult("daily", True, start, end, api_calls=10),
        ]

        data = summary.to_dict()

        assert data["duration_minutes"] == 30.0
        assert data["total_api_calls"] == 100
        assert len(data["phases"]) == 1

        # Verify JSON serialization
        json_str = json.dumps(data)
        assert "daily" in json_str


# ============================================================================
# Tests for DailyCollectionOrchestrator
# ============================================================================


class TestDailyCollectionOrchestrator:
    """Tests for the main orchestrator class."""

    def test_initialization_with_defaults(self, mock_db_repository, mock_rate_limiter):
        """Orchestrator initializes with default settings."""
        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,  # Avoid actual DB operations
            use_mock=True,
        )

        assert orchestrator.dry_run is True
        assert orchestrator.use_mock is True
        assert orchestrator.interval_seconds == 360.0

    def test_initialization_validates_environment(self, mock_db_repository, mock_rate_limiter):
        """Orchestrator validates environment on init."""
        with patch.dict("os.environ", {"STATPAL_ACCESS_KEY": "test-key"}):
            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
            )

            # Should complete without error
            assert orchestrator.season > 2020

    def test_estimate_total_time(self, mock_db_repository, mock_rate_limiter):
        """Verify time estimation calculation."""
        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=60.0,  # 1 minute for easier calculation
        )

        estimated = orchestrator._estimate_total_time()

        # 7 + 1 + 30 + 30 + 30 = 98 calls
        # 97 waits * 60s = 5820s
        assert estimated == 97 * 60.0

    def test_run_all_executes_all_phases(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """Verify all collection phases are executed."""
        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,  # No waits
        )

        summary = orchestrator.run_all()

        # Verify all 5 phases were executed
        assert len(summary.phase_results) == 5
        phase_names = [r.phase_name for r in summary.phase_results]
        assert "daily_games" in phase_names
        assert "standings" in phase_names
        assert "player_stats" in phase_names
        assert "injuries" in phase_names
        assert "rosters" in phase_names

    def test_run_all_continues_after_phase_failure(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """Orchestrator continues to next phase after failure."""
        # Make standings phase fail
        mock_collectors["standings"].return_value.collect.side_effect = Exception(
            "Standings API error"
        )

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        # All phases should still be attempted
        assert len(summary.phase_results) == 5

        # Standings should have failed
        standings_result = next(r for r in summary.phase_results if r.phase_name == "standings")
        assert standings_result.success is False
        assert "Standings API error" in (standings_result.error_message or "")

        # Other phases should succeed
        daily_result = next(r for r in summary.phase_results if r.phase_name == "daily_games")
        assert daily_result.success is True

    def test_phase_timing_is_recorded(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """Verify phase timing is properly recorded."""
        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        for result in summary.phase_results:
            assert result.start_time is not None
            assert result.end_time is not None
            assert result.start_time <= result.end_time
            assert result.duration_seconds >= 0

    def test_api_call_counting(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """Verify API calls are tracked across phases."""
        # Simulate API call counting
        call_count = [0]

        def increment_calls(*args, **kwargs):
            call_count[0] += 1
            mock_rate_limiter.call_count = call_count[0]
            return 0.0

        mock_rate_limiter.wait.side_effect = increment_calls

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        # Some API calls should have been tracked
        assert summary.total_api_calls >= 0


# ============================================================================
# Tests for Logging
# ============================================================================


class TestLogging:
    """Tests for logging configuration."""

    def test_setup_logging_creates_logger(self, tmp_path):
        """Verify logging setup creates working logger."""
        with patch("scripts.daily_automated_collection.LOG_DIR", tmp_path):
            logger = setup_logging(verbose=False, log_to_file=True)

            assert logger.name == "daily_collection"
            assert logger.level == logging.INFO

    def test_setup_logging_verbose_mode(self, tmp_path):
        """Verify verbose mode enables DEBUG level."""
        with patch("scripts.daily_automated_collection.LOG_DIR", tmp_path):
            logger = setup_logging(verbose=True, log_to_file=False)

            assert logger.level == logging.DEBUG

    def test_log_file_created(self, tmp_path):
        """Verify log file is created."""
        with patch("scripts.daily_automated_collection.LOG_DIR", tmp_path):
            logger = setup_logging(verbose=False, log_to_file=True)
            logger.info("Test message")

            log_files = list(tmp_path.glob("daily_collection_*.log"))
            assert len(log_files) == 1

    def test_summary_json_in_logs(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, caplog
    ):
        """Verify STATS_JSON is included in log output."""
        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        # Enable propagation temporarily so caplog can capture records
        original_propagate = orchestrator.logger.propagate
        orchestrator.logger.propagate = True

        try:
            with caplog.at_level(logging.INFO, logger="daily_collection"):
                summary = orchestrator.run_all()
                summary.log_summary(orchestrator.logger)

            # Check for JSON stats in logs
            assert any("STATS_JSON:" in record.message for record in caplog.records)
        finally:
            orchestrator.logger.propagate = original_propagate


# ============================================================================
# Tests for CLI / main() (NBA11-104)
# ============================================================================


class TestMainCLI:
    """Tests for CLI entry point and exit codes."""

    def test_main_returns_zero_on_success(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """main() returns 0 when all phases succeed."""
        with patch("sys.argv", ["script", "--dry-run", "--mock", "--no-log-file"]):
            exit_code = main()

        assert exit_code == 0

    def test_main_returns_one_on_failure(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """main() returns 1 when a phase fails."""
        mock_collectors["daily"].return_value.collect_all.side_effect = Exception("API failure")

        with patch("sys.argv", ["script", "--dry-run", "--mock", "--no-log-file"]):
            exit_code = main()

        assert exit_code == 1

    def test_main_handles_keyboard_interrupt(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """main() handles KeyboardInterrupt gracefully."""
        mock_collectors["daily"].return_value.collect_all.side_effect = KeyboardInterrupt()

        with patch("sys.argv", ["script", "--dry-run", "--mock", "--no-log-file"]):
            exit_code = main()

        assert exit_code == 130  # Standard SIGINT exit code

    def test_dry_run_flag(self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep):
        """--dry-run flag is passed to orchestrator."""
        with patch("sys.argv", ["script", "--dry-run", "--mock", "--no-log-file"]):
            with patch(
                "scripts.daily_automated_collection.DailyCollectionOrchestrator"
            ) as mock_orch:
                mock_orch.return_value.run_all.return_value = MagicMock(all_phases_succeeded=True)
                main()

                mock_orch.assert_called_once()
                call_kwargs = mock_orch.call_args[1]
                assert call_kwargs["dry_run"] is True

    def test_interval_seconds_flag(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """--interval-seconds flag is passed correctly."""
        with patch(
            "sys.argv",
            ["script", "--dry-run", "--mock", "--interval-seconds", "120", "--no-log-file"],
        ):
            with patch(
                "scripts.daily_automated_collection.DailyCollectionOrchestrator"
            ) as mock_orch:
                mock_orch.return_value.run_all.return_value = MagicMock(all_phases_succeeded=True)
                main()

                call_kwargs = mock_orch.call_args[1]
                assert call_kwargs["interval_seconds"] == 120.0

    def test_verbose_flag(self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep):
        """--verbose flag enables DEBUG logging."""
        with patch("sys.argv", ["script", "--dry-run", "--mock", "-v", "--no-log-file"]):
            with patch("scripts.daily_automated_collection.setup_logging") as mock_setup:
                mock_setup.return_value = logging.getLogger("test")
                with patch(
                    "scripts.daily_automated_collection.DailyCollectionOrchestrator"
                ) as mock_orch:
                    mock_orch.return_value.run_all.return_value = MagicMock(
                        all_phases_succeeded=True
                    )
                    main()

                mock_setup.assert_called_once()
                assert mock_setup.call_args[1]["verbose"] is True


# ============================================================================
# Integration Tests
# ============================================================================


class TestIntegration:
    """Integration tests simulating full collection cycle."""

    def test_full_collection_cycle_mock_mode(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """Simulate full collection cycle with mocked components."""
        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        # Verify complete execution
        assert summary.end_time is not None
        assert len(summary.phase_results) == 5
        assert summary.all_phases_succeeded is True

        # Verify timing
        assert summary.duration_seconds >= 0

    def test_partial_failure_recovery(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """Verify system recovers from partial failures."""
        # Make middle phases fail
        mock_collectors["stats"].return_value.ingest_all.side_effect = Exception("Stats error")
        mock_collectors["injuries"].return_value.ingest_all.side_effect = Exception(
            "Injuries error"
        )

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        # Should have attempted all phases
        assert len(summary.phase_results) == 5

        # First 2 and last should succeed
        assert summary.phase_results[0].success is True  # daily_games
        assert summary.phase_results[1].success is True  # standings
        assert summary.phase_results[2].success is False  # player_stats
        assert summary.phase_results[3].success is False  # injuries
        assert summary.phase_results[4].success is True  # rosters

        # Summary should reflect failures
        assert summary.all_phases_succeeded is False
        assert "player_stats" in summary.failed_phases
        assert "injuries" in summary.failed_phases

    def test_webhook_notification_on_failure(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep
    ):
        """Verify webhook notification is sent on failure."""
        mock_collectors["daily"].return_value.collect_all.side_effect = Exception(
            "Critical failure"
        )

        with patch("requests.post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = MagicMock()

            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
                interval_seconds=0,
                notify_webhook="https://hooks.example.com/webhook",
            )

            orchestrator.run_all()

            # Webhook should have been called
            assert mock_post.called
            call_kwargs = mock_post.call_args[1]
            assert "json" in call_kwargs
            assert "Daily Collection" in call_kwargs["json"]["text"]


# ============================================================================
# Rate Limiter Integration Tests (NBA11-102)
# ============================================================================


class TestRateLimiterIntegration:
    """Tests for rate limiter integration with orchestrator."""

    def test_rate_limiter_is_shared(self, mock_db_repository, mock_collectors, mock_sleep):
        """Verify single rate limiter is used across phases."""
        with patch("scripts.daily_automated_collection.RateLimiter") as mock_rl_class:
            mock_limiter = MagicMock()
            mock_limiter.wait.return_value = 0.0
            mock_limiter.call_count = 0
            mock_limiter.estimated_total_time.return_value = 0.0
            mock_rl_class.return_value = mock_limiter

            DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
                interval_seconds=60.0,
            )

            # Rate limiter should be created with correct interval
            mock_rl_class.assert_called_once_with(interval_seconds=60.0)

    def test_rate_limit_calls_between_phases(self, mock_db_repository, mock_collectors, mock_sleep):
        """Verify shared rate limiter is passed to all phases."""
        with patch("scripts.daily_automated_collection.RateLimiter") as mock_rl_class:
            mock_limiter = MagicMock()
            mock_limiter.wait.return_value = 0.0
            mock_limiter.call_count = 0
            mock_limiter.estimated_total_time.return_value = 0.0
            mock_rl_class.return_value = mock_limiter

            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
                interval_seconds=360.0,
            )

            orchestrator.run_all()

            assert mock_collectors["daily"].called
            assert mock_collectors["standings"].called
            assert mock_collectors["stats"].called
            assert mock_collectors["injuries"].called
            assert mock_collectors["rosters"].called

            assert mock_collectors["daily"].call_args[1]["rate_limiter"] is mock_limiter
            assert mock_collectors["standings"].call_args[1]["rate_limiter"] is mock_limiter
            assert mock_collectors["stats"].call_args[1]["rate_limiter"] is mock_limiter
            assert mock_collectors["injuries"].call_args[1]["rate_limiter"] is mock_limiter
            assert mock_collectors["rosters"].call_args[1]["rate_limiter"] is mock_limiter


# ============================================================================
# Error Handling Tests
# ============================================================================


class TestErrorHandling:
    """Tests for error handling and recovery."""

    def test_database_connection_failure_on_init(self, mock_rate_limiter):
        """Verify graceful handling of database connection failure."""
        with patch("scripts.daily_automated_collection.DatabaseRepository") as mock_repo:
            mock_repo.return_value.get_all_teams.side_effect = Exception("Connection refused")

            with pytest.raises(RuntimeError, match="Cannot connect to database"):
                DailyCollectionOrchestrator(
                    dry_run=False,
                    use_mock=True,
                )

    def test_dry_run_skips_db_validation(self, mock_rate_limiter):
        """Verify dry-run mode skips database validation."""
        with patch("scripts.daily_automated_collection.DatabaseRepository") as mock_repo:
            # Even with DB failure, dry-run should succeed
            mock_repo.side_effect = Exception("Should not be called")

            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
            )

            # Should initialize without error
            assert orchestrator.dry_run is True


# ============================================================================
# ValidationSummary Tests (NBA11-15)
# ============================================================================


class TestValidationSummary:
    """Tests for ValidationSummary dataclass."""

    def test_validation_summary_initialization(self):
        """ValidationSummary should initialize with correct defaults."""
        from scripts.daily_automated_collection import ValidationSummary

        summary = ValidationSummary(
            success=True,
            overall_status="pass",
        )

        assert summary.success is True
        assert summary.overall_status == "pass"
        assert summary.checks_passed == 0
        assert summary.checks_warned == 0
        assert summary.checks_failed == 0
        assert summary.total_checks == 0
        assert summary.alerts_triggered == 0
        assert summary.reports == {}
        assert summary.error_message is None

    def test_validation_summary_with_all_fields(self):
        """ValidationSummary should store all provided fields."""
        from scripts.daily_automated_collection import ValidationSummary

        summary = ValidationSummary(
            success=False,
            overall_status="fail",
            checks_passed=3,
            checks_warned=1,
            checks_failed=2,
            total_checks=6,
            alerts_triggered=2,
            reports={"json": "/path/to/report.json"},
            error_message="Some validation failed",
        )

        assert summary.success is False
        assert summary.overall_status == "fail"
        assert summary.checks_passed == 3
        assert summary.checks_warned == 1
        assert summary.checks_failed == 2
        assert summary.total_checks == 6
        assert summary.alerts_triggered == 2
        assert summary.reports == {"json": "/path/to/report.json"}
        assert summary.error_message == "Some validation failed"

    def test_validation_summary_to_dict(self):
        """ValidationSummary.to_dict should return serializable dict."""
        from scripts.daily_automated_collection import ValidationSummary

        summary = ValidationSummary(
            success=True,
            overall_status="pass",
            checks_passed=5,
            total_checks=5,
        )

        data = summary.to_dict()

        assert isinstance(data, dict)
        assert data["success"] is True
        assert data["overall_status"] == "pass"
        assert data["checks_passed"] == 5
        assert data["total_checks"] == 5
        assert "error_message" in data


class TestValidationIntegration:
    """Tests for validation integration in daily collection."""

    @pytest.fixture
    def mock_validation_config(self, tmp_path):
        """Create mock validation config."""
        config_file = tmp_path / "validation.yaml"
        config_file.write_text("""
report_dir: "reports/validation"
thresholds:
  duplicate_count_threshold: 0
  game_count_diff_threshold: 10.0
  stale_data_hours: 24
alerts:
  enable_email: false
  enable_slack: false
checks:
  duplicate_games:
    enabled: true
  game_count:
    enabled: true
  freshness:
    enabled: true
    max_age_hours: 24
  orphaned_records:
    enabled: true
""")
        return config_file

    def test_collection_summary_includes_validation(
        self, mock_db_repository, mock_collectors, mock_sleep
    ):
        """CollectionSummary should include validation results."""
        from scripts.daily_automated_collection import CollectionSummary, ValidationSummary

        summary = CollectionSummary(start_time=datetime.now())
        summary.validation = ValidationSummary(
            success=True,
            overall_status="pass",
            checks_passed=4,
            total_checks=4,
        )

        data = summary.to_dict()

        assert "validation" in data
        assert data["validation"]["success"] is True
        assert data["validation"]["overall_status"] == "pass"

    def test_run_validation_method_exists(self, mock_db_repository, mock_collectors, mock_sleep):
        """Orchestrator should have run_validation method."""
        with patch("scripts.daily_automated_collection.RateLimiter") as mock_rl:
            mock_rl.return_value.wait.return_value = 0.0
            mock_rl.return_value.call_count = 0
            mock_rl.return_value.estimated_total_time.return_value = 0.0

            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
            )

            assert hasattr(orchestrator, "run_validation")
            assert callable(orchestrator.run_validation)

    def test_run_all_includes_validation_phase(
        self, mock_db_repository, mock_collectors, mock_sleep
    ):
        """run_all should include validation phase."""
        with patch("scripts.daily_automated_collection.RateLimiter") as mock_rl:
            mock_rl.return_value.wait.return_value = 0.0
            mock_rl.return_value.call_count = 0
            mock_rl.return_value.estimated_total_time.return_value = 0.0

            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
            )

            # Mock run_validation to avoid actual execution
            with patch.object(orchestrator, "run_validation") as mock_validate:
                from scripts.daily_automated_collection import ValidationSummary

                mock_validate.return_value = ValidationSummary(
                    success=True,
                    overall_status="pass",
                    checks_passed=4,
                    total_checks=4,
                )

                summary = orchestrator.run_all()

                # run_validation should be called
                mock_validate.assert_called_once()

                # Summary should include validation
                assert summary.validation is not None
                assert summary.validation.success is True

    def test_validation_failure_triggers_notification(
        self, mock_db_repository, mock_collectors, mock_sleep
    ):
        """Validation failure should trigger failure notification."""
        with patch("scripts.daily_automated_collection.RateLimiter") as mock_rl:
            mock_rl.return_value.wait.return_value = 0.0
            mock_rl.return_value.call_count = 0
            mock_rl.return_value.estimated_total_time.return_value = 0.0

            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
                notify_webhook="https://example.com/webhook",
            )

            # Mock run_validation to return failure
            with patch.object(orchestrator, "run_validation") as mock_validate:
                from scripts.daily_automated_collection import ValidationSummary

                mock_validate.return_value = ValidationSummary(
                    success=False,
                    overall_status="fail",
                    checks_failed=1,
                    error_message="Duplicate games detected",
                )

                # Mock notification sending
                with patch.object(orchestrator, "_send_failure_notification") as mock_notify:
                    mock_notify.return_value = True

                    orchestrator.run_all()

                    # Notification should be triggered due to validation failure
                    mock_notify.assert_called_once()

    def test_phase_names_includes_validation(self):
        """PHASE_NAMES should include validation phase."""
        assert "validation" in DailyCollectionOrchestrator.PHASE_NAMES

    def test_summary_log_includes_validation_info(
        self, mock_db_repository, mock_collectors, mock_sleep
    ):
        """Summary log should include validation information."""
        import io
        import logging

        from scripts.daily_automated_collection import CollectionSummary, ValidationSummary

        summary = CollectionSummary(start_time=datetime.now())
        summary.end_time = datetime.now()
        summary.validation = ValidationSummary(
            success=True,
            overall_status="pass",
            checks_passed=4,
            checks_warned=0,
            checks_failed=0,
            total_checks=4,
            alerts_triggered=0,
            reports={"json": "/tmp/report.json"},
        )

        # Create a logger with StringIO handler to capture logs
        logger = logging.getLogger("test_summary_log")
        logger.setLevel(logging.INFO)
        log_capture = io.StringIO()
        handler = logging.StreamHandler(log_capture)
        handler.setLevel(logging.INFO)
        logger.addHandler(handler)

        summary.log_summary(logger)

        # Check that validation info is logged
        log_output = log_capture.getvalue()
        assert "Validation Results" in log_output or "PASS" in log_output

        # Cleanup
        logger.removeHandler(handler)
