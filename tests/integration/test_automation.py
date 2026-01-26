#!/usr/bin/env python3
"""
Automation Pipeline Tests (NBA11-231).

This module contains integration tests to verify the automated data collection
pipeline functionality, including cron scheduling, execution monitoring, and
manual trigger capabilities.

Test Coverage:
- B-1-*: Daily Automated Collection Script verification (NBA11-238)
- B-2-*: Manual Trigger Tests (NBA11-239)

See docs/PRD_DATA_PIPELINE_INTEGRATION_TEST.md for detailed specifications.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Project root for script discovery
PROJECT_ROOT = Path(__file__).parent.parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
WORKFLOW_FILE = PROJECT_ROOT / ".github" / "workflows" / "daily-collection.yml"


# ============================================================================
# Fixtures for Automation Tests
# ============================================================================


@pytest.fixture(scope="module")
def github_workflow_path() -> Path:
    """Get path to GitHub Actions workflow file.

    Returns:
        Path to daily-collection.yml workflow file
    """
    return WORKFLOW_FILE


@pytest.fixture(scope="module")
def log_directory() -> Path:
    """Get path to log directory.

    Returns:
        Path to logs directory
    """
    return LOG_DIR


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
def mock_db_repository():
    """Mock database repository for validation."""
    with patch("scripts.daily_automated_collection.DatabaseRepository") as mock_class:
        mock_repo = MagicMock()
        mock_repo.get_all_teams.return_value = []
        mock_class.return_value = mock_repo
        yield mock_repo


@pytest.fixture
def mock_collectors():
    """Mock all collector classes for testing without API calls."""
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
def mock_sleep():
    """Mock time.sleep to avoid actual delays in tests."""
    with patch("time.sleep") as mock:
        yield mock


@pytest.fixture
def mock_validation():
    """Mock validation to avoid real API calls and DB initialization.

    This prevents run_all() from triggering fetch_expected_game_count()
    and MainValidator which would make real HTTP requests.
    """
    from scripts.daily_automated_collection import ValidationSummary

    mock_summary = ValidationSummary(
        success=True,
        overall_status="pass",
        checks_passed=4,
        checks_warned=0,
        checks_failed=0,
        total_checks=4,
        alerts_triggered=0,
        reports={},
    )

    with patch(
        "scripts.daily_automated_collection.DailyCollectionOrchestrator.run_validation"
    ) as mock_method:
        mock_method.return_value = mock_summary
        yield mock_method


# ============================================================================
# B-1: Daily Automated Collection Script Tests (NBA11-238)
# ============================================================================


@pytest.mark.integration
class TestCronSchedule:
    """Test suite for cron/schedule verification (B-1-1)."""

    def test_b_1_1_github_workflow_exists(self, github_workflow_path: Path):
        """[B-1-1] Verify GitHub Actions workflow file exists.

        Criteria: .github/workflows/daily-collection.yml exists.
        """
        assert github_workflow_path.exists(), (
            f"GitHub Actions workflow not found at {github_workflow_path}. "
            "Daily collection automation requires this workflow file."
        )

    def test_b_1_1_workflow_has_schedule_trigger(self, github_workflow_path: Path):
        """[B-1-1] Verify workflow has schedule trigger.

        Criteria: Workflow contains cron schedule for daily execution.
        """
        if not github_workflow_path.exists():
            pytest.skip("GitHub workflow file not found")

        content = github_workflow_path.read_text()

        # Check for schedule trigger
        assert "schedule:" in content, "Workflow missing 'schedule:' trigger"
        assert "cron:" in content, "Workflow missing 'cron:' specification"

    def test_b_1_1_workflow_runs_at_correct_time(self, github_workflow_path: Path):
        """[B-1-1] Verify cron schedule is set to 9 AM KST (0:00 UTC).

        Criteria: cron expression = "0 0 * * *" (daily at midnight UTC).
        """
        if not github_workflow_path.exists():
            pytest.skip("GitHub workflow file not found")

        content = github_workflow_path.read_text()

        # Look for cron pattern "0 0 * * *" (daily at midnight UTC)
        cron_pattern = re.search(r'cron:\s*["\']?(\d+\s+\d+\s+\*\s+\*\s+\*)["\']?', content)

        assert cron_pattern is not None, (
            "Could not find cron schedule in workflow. "
            "Expected pattern like 'cron: \"0 0 * * *\"'"
        )

        cron_expr = cron_pattern.group(1)
        assert cron_expr == "0 0 * * *", (
            f"Cron schedule is '{cron_expr}', expected '0 0 * * *' (9 AM KST / midnight UTC)"
        )

    def test_b_1_1_workflow_has_manual_trigger(self, github_workflow_path: Path):
        """[B-1-1] Verify workflow supports manual dispatch.

        Criteria: Workflow contains workflow_dispatch trigger.
        """
        if not github_workflow_path.exists():
            pytest.skip("GitHub workflow file not found")

        content = github_workflow_path.read_text()

        assert "workflow_dispatch:" in content, (
            "Workflow missing 'workflow_dispatch:' trigger. "
            "Manual trigger capability is required for testing and recovery."
        )

    def test_b_1_1_workflow_has_required_secrets(self, github_workflow_path: Path):
        """[B-1-1] Verify workflow references required secrets.

        Criteria: STATPAL_ACCESS_KEY and SLACK_WEBHOOK_URL are referenced.
        """
        if not github_workflow_path.exists():
            pytest.skip("GitHub workflow file not found")

        content = github_workflow_path.read_text()

        # Check for required secrets
        assert "STATPAL_ACCESS_KEY" in content, (
            "Workflow missing STATPAL_ACCESS_KEY secret reference"
        )
        assert "SLACK_WEBHOOK_URL" in content, (
            "Workflow missing SLACK_WEBHOOK_URL secret reference for failure notifications"
        )


@pytest.mark.integration
class TestExecutionLogs:
    """Test suite for execution log verification (B-1-2, B-1-3)."""

    def test_b_1_2_log_directory_exists(self, log_directory: Path):
        """[B-1-2] Verify log directory exists.

        Criteria: logs/ directory exists in project root.
        """
        # This may not exist in CI environment, so we check gracefully
        if not log_directory.exists():
            pytest.skip(
                f"Log directory not found at {log_directory}. "
                "This is expected in CI environment."
            )

        assert log_directory.is_dir(), f"{log_directory} exists but is not a directory"

    def test_b_1_2_log_file_pattern_correct(self, log_directory: Path):
        """[B-1-2] Verify log files follow naming convention.

        Criteria: Log files match pattern 'daily_collection_*.log'.
        """
        if not log_directory.exists():
            pytest.skip("Log directory not found")

        log_files = list(log_directory.glob("daily_collection_*.log"))

        if not log_files:
            pytest.skip(
                "No log files found. This is expected if collection hasn't run locally."
            )

        # Verify at least one file matches expected pattern
        for log_file in log_files:
            assert log_file.name.startswith("daily_collection_"), (
                f"Log file '{log_file.name}' doesn't match expected pattern"
            )
            assert log_file.suffix == ".log", f"Log file '{log_file.name}' has wrong extension"

    def test_b_1_2_recent_execution_within_24h(self, log_directory: Path):
        """[B-1-2] Verify recent execution log exists within 24 hours.

        Criteria: At least one log file modified within last 24 hours.

        Note: This test may be skipped in CI where local execution hasn't occurred.
        """
        if not log_directory.exists():
            pytest.skip("Log directory not found")

        log_files = list(log_directory.glob("daily_collection_*.log"))

        if not log_files:
            pytest.skip("No log files found for freshness check")

        # Find the most recent log file
        most_recent = max(log_files, key=lambda p: p.stat().st_mtime)
        mtime = datetime.fromtimestamp(most_recent.stat().st_mtime)
        age = datetime.now() - mtime

        # For CI environments, we don't enforce the 24-hour requirement
        if os.environ.get("CI") == "true":
            pytest.skip("Skipping freshness check in CI environment")

        assert age < timedelta(hours=24), (
            f"Most recent log file ({most_recent.name}) is {age.total_seconds() / 3600:.1f} hours old. "
            "Expected execution within last 24 hours."
        )

    def test_b_1_3_log_contains_execution_indicator(self, log_directory: Path):
        """[B-1-3] Verify log files contain execution status indicators.

        Criteria: Log content includes completion status or execution progress.
        Note: Logs may show in-progress execution, not just completion.
        """
        if not log_directory.exists():
            pytest.skip("Log directory not found")

        log_files = list(log_directory.glob("daily_collection_*.log"))

        if not log_files:
            pytest.skip("No log files found for content analysis")

        # Check the most recent log file
        most_recent = max(log_files, key=lambda p: p.stat().st_mtime)
        content = most_recent.read_text()

        # Look for completion indicators
        completion_indicators = [
            "Collection completed",
            "STATS_JSON:",
            "All phases succeeded",
            "completed successfully",
        ]
        has_completion = any(indicator in content for indicator in completion_indicators)

        # Look for status indicators
        has_status = "SUCCESS" in content or "FAILED" in content

        # Look for execution progress indicators (for in-progress or interrupted runs)
        progress_indicators = [
            "STARTING DAILY AUTOMATED COLLECTION",
            "PHASE:",
            "Started at:",
            "[INFO]",
            "Fetching games",
            "Making API request",
        ]
        has_progress = any(indicator in content for indicator in progress_indicators)

        assert has_completion or has_status or has_progress, (
            f"Log file {most_recent.name} doesn't contain recognizable execution indicators. "
            "Expected completion status, error status, or execution progress markers."
        )


# ============================================================================
# B-2: Manual Trigger Tests (NBA11-239)
# ============================================================================


@pytest.mark.integration
class TestManualExecution:
    """Test suite for manual execution verification (B-2-1)."""

    def test_b_2_1_script_module_exists(self):
        """[B-2-1] Verify daily collection script exists and is importable.

        Criteria: scripts/daily_automated_collection.py exists and can be imported.
        """
        script_path = PROJECT_ROOT / "scripts" / "daily_automated_collection.py"
        assert script_path.exists(), f"Collection script not found at {script_path}"

        # Verify importability
        try:
            from scripts.daily_automated_collection import DailyCollectionOrchestrator

            assert DailyCollectionOrchestrator is not None
        except ImportError as e:
            pytest.fail(f"Failed to import DailyCollectionOrchestrator: {e}")

    def test_b_2_1_dry_run_completes_without_error(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-1] Verify dry-run mode completes without error.

        Criteria: Script exits with code 0 in dry-run mode.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        # Verify completion
        assert summary.end_time is not None, "Collection did not complete"
        assert summary.all_phases_succeeded, (
            f"Not all phases succeeded. Failed: {summary.failed_phases}"
        )

    def test_b_2_1_main_returns_zero_on_success(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-1] Verify main() returns exit code 0 on success.

        Criteria: main() function returns 0 when all phases succeed.
        """
        from scripts.daily_automated_collection import main

        with patch("sys.argv", ["script", "--dry-run", "--mock", "--no-log-file"]):
            exit_code = main()

        assert exit_code == 0, f"Expected exit code 0, got {exit_code}"

    def test_b_2_1_collect_daily_script_exists(self):
        """[B-2-1] Verify collect_daily.py script exists.

        Criteria: scripts/collect_daily.py exists and is executable.
        """
        script_path = PROJECT_ROOT / "scripts" / "collect_daily.py"
        assert script_path.exists(), f"collect_daily.py not found at {script_path}"

        try:
            from scripts.collect_daily import DailyCollector, main

            assert DailyCollector is not None
            assert main is not None
        except ImportError as e:
            pytest.fail(f"Failed to import from collect_daily: {e}")


@pytest.mark.integration
class TestPhaseExecution:
    """Test suite for individual phase execution (B-2-2)."""

    def test_b_2_2_all_collectors_exist(self):
        """[B-2-2] Verify all collector modules exist and are importable.

        Criteria: Each collection phase has a corresponding collector class.
        """
        collectors = [
            ("scripts.collect_daily", "DailyCollector"),
            ("scripts.collect_standings", "StandingsCollector"),
            ("scripts.ingest.player_stats", "PlayerStatsIngester"),
            ("scripts.ingest.injuries", "InjuryIngester"),
            ("scripts.ingest.players", "PlayerRosterIngester"),
        ]

        for module_name, class_name in collectors:
            try:
                module = __import__(module_name, fromlist=[class_name])
                collector_class = getattr(module, class_name)
                assert collector_class is not None, f"{class_name} not found in {module_name}"
            except ImportError as e:
                pytest.fail(f"Failed to import {class_name} from {module_name}: {e}")

    def test_b_2_2_orchestrator_executes_all_phases(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-2] Verify orchestrator executes all 5 collection phases.

        Criteria: All phases (daily_games, standings, player_stats, injuries, rosters)
                  are executed in sequence.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        # Verify all 5 phases were executed
        assert len(summary.phase_results) == 5, (
            f"Expected 5 phases, got {len(summary.phase_results)}"
        )

        expected_phases = ["daily_games", "standings", "player_stats", "injuries", "rosters"]
        actual_phases = [r.phase_name for r in summary.phase_results]

        for phase in expected_phases:
            assert phase in actual_phases, f"Phase '{phase}' was not executed"

    def test_b_2_2_phases_execute_in_correct_order(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-2] Verify phases execute in the expected order.

        Criteria: Phases execute sequentially: daily_games → standings →
                  player_stats → injuries → rosters.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        phase_names = [r.phase_name for r in summary.phase_results]
        expected_order = ["daily_games", "standings", "player_stats", "injuries", "rosters"]

        assert phase_names == expected_order, (
            f"Phase order incorrect. Expected: {expected_order}, Got: {phase_names}"
        )

    def test_b_2_2_each_phase_records_timing(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-2] Verify each phase records start/end time.

        Criteria: All phase results have valid start_time, end_time, and duration.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        for result in summary.phase_results:
            assert result.start_time is not None, (
                f"Phase '{result.phase_name}' missing start_time"
            )
            assert result.end_time is not None, f"Phase '{result.phase_name}' missing end_time"
            assert result.start_time <= result.end_time, (
                f"Phase '{result.phase_name}' has invalid timing: "
                f"start={result.start_time}, end={result.end_time}"
            )
            assert result.duration_seconds >= 0, (
                f"Phase '{result.phase_name}' has negative duration"
            )


@pytest.mark.integration
class TestLoggingOutput:
    """Test suite for logging output verification (B-2-3)."""

    def test_b_2_3_setup_logging_returns_logger(self):
        """[B-2-3] Verify setup_logging creates a working logger.

        Criteria: setup_logging() returns a configured logger instance.
        """
        from scripts.daily_automated_collection import setup_logging

        with patch("scripts.daily_automated_collection.LOG_DIR", Path("/tmp")):
            logger = setup_logging(verbose=False, log_to_file=False)

        assert logger is not None
        assert logger.name == "daily_collection"
        assert isinstance(logger.level, int)

    def test_b_2_3_verbose_enables_debug_level(self):
        """[B-2-3] Verify verbose mode enables DEBUG logging.

        Criteria: --verbose flag sets logger level to DEBUG.
        """
        from scripts.daily_automated_collection import setup_logging

        with patch("scripts.daily_automated_collection.LOG_DIR", Path("/tmp")):
            logger = setup_logging(verbose=True, log_to_file=False)

        assert logger.level == logging.DEBUG, (
            f"Expected DEBUG level (10), got {logger.level}"
        )

    def test_b_2_3_log_includes_phase_context(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation, caplog
    ):
        """[B-2-3] Verify logs include phase context.

        Criteria: Log messages include which phase is currently executing.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        # Enable log propagation for capture
        original_propagate = orchestrator.logger.propagate
        orchestrator.logger.propagate = True

        try:
            with caplog.at_level(logging.INFO, logger="daily_collection"):
                orchestrator.run_all()

            # Check for phase-related log messages
            log_text = caplog.text
            phase_indicators = [
                "daily_games",
                "standings",
                "player_stats",
                "injuries",
                "rosters",
            ]

            found_phases = [p for p in phase_indicators if p in log_text.lower()]
            assert len(found_phases) >= 3, (
                f"Expected phase context in logs. Found phases: {found_phases}"
            )
        finally:
            orchestrator.logger.propagate = original_propagate

    def test_b_2_3_summary_includes_stats_json(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation, caplog
    ):
        """[B-2-3] Verify summary includes JSON statistics.

        Criteria: Log output includes STATS_JSON with structured data.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        # Enable log propagation for capture
        original_propagate = orchestrator.logger.propagate
        orchestrator.logger.propagate = True

        try:
            with caplog.at_level(logging.INFO, logger="daily_collection"):
                summary = orchestrator.run_all()
                summary.log_summary(orchestrator.logger)

            assert any("STATS_JSON:" in record.message for record in caplog.records), (
                "Log output missing STATS_JSON summary"
            )
        finally:
            orchestrator.logger.propagate = original_propagate


@pytest.mark.integration
class TestErrorHandling:
    """Test suite for error handling verification (B-2-4)."""

    def test_b_2_4_retry_on_connection_error(self, mock_sleep):
        """[B-2-4] Verify retry logic on connection errors.

        Criteria: ConnectionError triggers retry with exponential backoff.
        """
        from scripts.daily_automated_collection import retry_with_backoff

        call_count = [0]

        def flaky_function():
            call_count[0] += 1
            if call_count[0] < 3:
                raise ConnectionError("Temporary network failure")
            return "success"

        logger = logging.getLogger("test_retry")
        result = retry_with_backoff(
            flaky_function,
            max_retries=3,
            initial_delay=1.0,
            logger=logger,
        )

        assert result == "success"
        assert call_count[0] == 3, f"Expected 3 calls, got {call_count[0]}"
        assert mock_sleep.call_count == 2, "Expected 2 sleep calls between retries"

    def test_b_2_4_exponential_backoff_delays(self, mock_sleep):
        """[B-2-4] Verify exponential backoff delay progression.

        Criteria: Delays follow pattern: initial, initial*factor, initial*factor^2.
        """
        from scripts.daily_automated_collection import retry_with_backoff

        mock_func = MagicMock(
            side_effect=[
                ConnectionError("1"),
                ConnectionError("2"),
                ConnectionError("3"),
                "success",
            ]
        )

        logger = logging.getLogger("test_backoff")
        retry_with_backoff(
            mock_func,
            max_retries=3,
            initial_delay=1.0,
            backoff_factor=2.0,
            logger=logger,
        )

        # Verify delays: 1, 2, 4 seconds
        sleep_calls = [call[0][0] for call in mock_sleep.call_args_list]
        assert sleep_calls == [1.0, 2.0, 4.0], (
            f"Expected exponential delays [1, 2, 4], got {sleep_calls}"
        )

    def test_b_2_4_max_delay_is_capped(self, mock_sleep):
        """[B-2-4] Verify delay is capped at max_delay.

        Criteria: Delay never exceeds max_delay parameter.
        """
        from scripts.daily_automated_collection import retry_with_backoff

        mock_func = MagicMock(
            side_effect=[
                ConnectionError("1"),
                ConnectionError("2"),
                ConnectionError("3"),
                "success",
            ]
        )

        logger = logging.getLogger("test_max_delay")
        retry_with_backoff(
            mock_func,
            max_retries=3,
            initial_delay=10.0,
            backoff_factor=2.0,
            max_delay=15.0,
            logger=logger,
        )

        sleep_calls = [call[0][0] for call in mock_sleep.call_args_list]
        assert all(d <= 15.0 for d in sleep_calls), (
            f"Delay exceeded max_delay. Calls: {sleep_calls}"
        )

    def test_b_2_4_non_retryable_errors_fail_immediately(self, mock_sleep):
        """[B-2-4] Verify non-retryable errors fail without retry.

        Criteria: ValueError and other non-retryable errors don't trigger retry.
        """
        from scripts.daily_automated_collection import retry_with_backoff

        mock_func = MagicMock(side_effect=ValueError("non-retryable"))

        logger = logging.getLogger("test_non_retryable")
        with pytest.raises(ValueError, match="non-retryable"):
            retry_with_backoff(
                mock_func,
                max_retries=3,
                logger=logger,
            )

        assert mock_func.call_count == 1, "Non-retryable error should fail on first attempt"
        mock_sleep.assert_not_called()


@pytest.mark.integration
class TestPartialFailureRecovery:
    """Test suite for partial failure recovery (B-2-5)."""

    def test_b_2_5_continues_after_phase_failure(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-5] Verify collection continues after phase failure.

        Criteria: If one phase fails, subsequent phases still execute.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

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

        # All phases should be attempted
        assert len(summary.phase_results) == 5, "Not all phases were attempted"

        # Standings should have failed
        standings_result = next(
            r for r in summary.phase_results if r.phase_name == "standings"
        )
        assert standings_result.success is False

        # Phases after standings should still succeed
        subsequent_phases = ["player_stats", "injuries", "rosters"]
        for phase_name in subsequent_phases:
            phase_result = next(
                r for r in summary.phase_results if r.phase_name == phase_name
            )
            assert phase_result.success is True, (
                f"Phase '{phase_name}' should have succeeded despite earlier failure"
            )

    def test_b_2_5_records_all_failure_details(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-5] Verify failure details are recorded.

        Criteria: Failed phases include error_message in their results.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        error_msg = "Test error: API unavailable"
        mock_collectors["stats"].return_value.ingest_all.side_effect = Exception(error_msg)

        orchestrator = DailyCollectionOrchestrator(
            dry_run=True,
            use_mock=True,
            interval_seconds=0,
        )

        summary = orchestrator.run_all()

        # Find the failed phase
        stats_result = next(
            r for r in summary.phase_results if r.phase_name == "player_stats"
        )

        assert stats_result.success is False
        assert stats_result.error_message is not None
        assert error_msg in stats_result.error_message

    def test_b_2_5_summary_lists_all_failed_phases(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-5] Verify summary lists all failed phases.

        Criteria: CollectionSummary.failed_phases contains all phase names that failed.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        # Fail multiple phases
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

        assert summary.all_phases_succeeded is False
        assert "player_stats" in summary.failed_phases
        assert "injuries" in summary.failed_phases
        assert len(summary.failed_phases) == 2

    def test_b_2_5_exit_code_one_on_any_failure(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-5] Verify exit code is 1 if any phase fails.

        Criteria: main() returns 1 even if only one phase fails.
        """
        from scripts.daily_automated_collection import main

        mock_collectors["daily"].return_value.collect_all.side_effect = Exception(
            "Collection error"
        )

        with patch("sys.argv", ["script", "--dry-run", "--mock", "--no-log-file"]):
            exit_code = main()

        assert exit_code == 1, f"Expected exit code 1 on failure, got {exit_code}"

    def test_b_2_5_keyboard_interrupt_exits_gracefully(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """[B-2-5] Verify KeyboardInterrupt is handled gracefully.

        Criteria: SIGINT results in exit code 130 (standard for SIGINT).
        """
        from scripts.daily_automated_collection import main

        mock_collectors["daily"].return_value.collect_all.side_effect = KeyboardInterrupt()

        with patch("sys.argv", ["script", "--dry-run", "--mock", "--no-log-file"]):
            exit_code = main()

        assert exit_code == 130, f"Expected exit code 130 for SIGINT, got {exit_code}"


@pytest.mark.integration
class TestWebhookNotification:
    """Test suite for failure notification verification."""

    def test_webhook_triggered_on_failure(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """Verify webhook notification is sent on failure.

        Criteria: When a phase fails and webhook URL is configured,
                  notification is sent.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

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
            assert mock_post.called, "Webhook was not called on failure"

            call_kwargs = mock_post.call_args[1]
            assert "json" in call_kwargs
            assert "Daily Collection" in call_kwargs["json"]["text"]

    def test_no_webhook_when_no_url_configured(
        self, mock_db_repository, mock_rate_limiter, mock_collectors, mock_sleep, mock_validation
    ):
        """Verify no webhook call when URL not configured.

        Criteria: If notify_webhook is None, requests.post is not called.
        """
        from scripts.daily_automated_collection import DailyCollectionOrchestrator

        mock_collectors["daily"].return_value.collect_all.side_effect = Exception("Failure")

        with patch("requests.post") as mock_post:
            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
                interval_seconds=0,
                notify_webhook=None,
            )

            orchestrator.run_all()

            # Webhook should NOT have been called
            mock_post.assert_not_called()


# ============================================================================
# Rate Limiter Integration Tests
# ============================================================================


@pytest.mark.integration
class TestRateLimiterIntegration:
    """Test suite for rate limiter behavior."""

    def test_rate_limiter_shared_across_phases(
        self, mock_db_repository, mock_collectors, mock_sleep, mock_validation
    ):
        """Verify single rate limiter is shared across all phases.

        Criteria: Same rate limiter instance is passed to all collectors.
        """
        with patch("scripts.daily_automated_collection.RateLimiter") as mock_rl_class:
            mock_limiter = MagicMock()
            mock_limiter.wait.return_value = 0.0
            mock_limiter.call_count = 0
            mock_limiter.estimated_total_time.return_value = 0.0
            mock_rl_class.return_value = mock_limiter

            from scripts.daily_automated_collection import DailyCollectionOrchestrator

            orchestrator = DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
                interval_seconds=60.0,
            )

            orchestrator.run_all()

            # Rate limiter should be created once with correct interval
            mock_rl_class.assert_called_once_with(interval_seconds=60.0)

            # Same limiter should be passed to all collectors
            for collector_name in ["daily", "standings", "stats", "injuries", "rosters"]:
                collector_mock = mock_collectors[collector_name]
                assert collector_mock.call_args[1]["rate_limiter"] is mock_limiter, (
                    f"Rate limiter not passed to {collector_name} collector"
                )

    def test_default_interval_is_360_seconds(self, mock_db_repository, mock_collectors, mock_sleep):
        """Verify default rate limit interval is 360 seconds (6 minutes).

        Criteria: Without --interval-seconds flag, interval defaults to 360.
        """
        with patch("scripts.daily_automated_collection.RateLimiter") as mock_rl_class:
            mock_limiter = MagicMock()
            mock_limiter.wait.return_value = 0.0
            mock_limiter.call_count = 0
            mock_limiter.estimated_total_time.return_value = 0.0
            mock_rl_class.return_value = mock_limiter

            from scripts.daily_automated_collection import DailyCollectionOrchestrator

            DailyCollectionOrchestrator(
                dry_run=True,
                use_mock=True,
            )

            mock_rl_class.assert_called_once_with(interval_seconds=360.0)
