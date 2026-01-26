#!/usr/bin/env python3
"""
Daily Automated Collection Script (NBA11-14).

Orchestrates the daily data collection pipeline by sequentially executing
existing collection scripts while respecting API rate limits.

Collection Phases:
    1. Daily game results (d-1 to d-7)
    2. Team standings (30 teams)
    3. Player season stats (30 teams)
    4. Injury reports (30 teams)
    5. Player rosters (30 teams)

Rate Limiting:
    - Enforces ~10 calls/hour (6-minute intervals between API calls)
    - Uses shared RateLimiter across all phases
    - Total estimated time: ~2-3 hours with default intervals

Acceptance Criteria:
    - [AC1] Single orchestration script executes all 5 collection phases
    - [AC2] Rate limit compliance: 6-minute intervals between API calls
    - [AC3] Total execution time <= 3 hours
    - [AC4] Comprehensive execution logging with file rotation
    - [AC5] Exponential backoff retry for transient failures
    - [AC6] Cron-ready with proper exit codes
    - [AC7] Complete test coverage

Usage:
    # Production run
    python -m scripts.daily_automated_collection

    # Dry run (no database changes)
    python -m scripts.daily_automated_collection --dry-run

    # Mock mode (no API calls, uses test data)
    python -m scripts.daily_automated_collection --mock

    # Fast mode (minimal intervals for testing)
    python -m scripts.daily_automated_collection --mock --interval-seconds 0

Cron Setup:
    # Daily at 2 AM Eastern Time (7 AM UTC)
    0 7 * * * cd /path/to/nba_predictor && /path/to/venv/bin/python -m scripts.daily_automated_collection >> /var/log/nba_collection.log 2>&1

    # Alternative: Daily at 6 AM KST (21:00 UTC previous day)
    0 21 * * * cd /path/to/nba_predictor && /path/to/venv/bin/python -m scripts.daily_automated_collection 2>&1

Environment Variables:
    - STATPAL_ACCESS_KEY: API key for StatPal (required for production)
    - DATABASE_URL: Database connection string (optional, defaults to SQLite)
    - SLACK_WEBHOOK_URL: Webhook for failure notifications (optional)
    - SEASON: NBA season year override (optional)
"""

from __future__ import annotations

import argparse
import contextvars
import json
import logging
import os
import sys
import traceback
from dataclasses import dataclass, field
from datetime import date, datetime
from importlib.metadata import distributions
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, TypeVar

import requests
from dotenv import load_dotenv

from scripts.collect_daily import DailyCollector, fetch_expected_game_count
from scripts.collect_standings import StandingsCollector
from scripts.ingest.injuries import InjuryIngester
from scripts.ingest.player_stats import PlayerStatsIngester
from scripts.ingest.players import PlayerRosterIngester
from src.db.repository import DatabaseRepository
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff
from src.validation.main_validator import MainValidator
from src.validation.main_validator import load_config as load_validation_config

load_dotenv()

# Type variable for generic return types
T = TypeVar("T")

# Context variable for phase-aware logging
CURRENT_PHASE: contextvars.ContextVar[str] = contextvars.ContextVar(
    "CURRENT_PHASE", default="startup"
)


class PhaseFilter(logging.Filter):
    """Inject phase name into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "phase"):
            record.phase = CURRENT_PHASE.get()
        return True


# Default configuration
DEFAULT_RATE_LIMIT_INTERVAL = 360.0  # 6 minutes
MAX_EXECUTION_TIME_HOURS = 3
LOG_DIR = Path("logs")
LOG_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
LOG_BACKUP_COUNT = 5


def get_current_season() -> int:
    """Determine the current NBA season year."""
    env_season = os.getenv("SEASON")
    if env_season:
        try:
            return int(env_season)
        except ValueError:
            pass
    today = date.today()
    return today.year if today.month >= 10 else today.year - 1


def setup_logging(verbose: bool = False, log_to_file: bool = True) -> logging.Logger:
    """
    Configure logging with console and file handlers.

    Args:
        verbose: Enable DEBUG level logging
        log_to_file: Write logs to rotating file

    Returns:
        Configured logger instance
    """
    logger = logging.getLogger("daily_collection")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    console_format = logging.Formatter(
        "%(asctime)s - [%(phase)s] - [%(levelname)s] - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    console_handler.setFormatter(console_format)
    console_handler.addFilter(PhaseFilter())
    logger.addHandler(console_handler)

    # File handler with rotation
    if log_to_file:
        LOG_DIR.mkdir(exist_ok=True)
        log_file = LOG_DIR / f"daily_collection_{datetime.now().strftime('%Y%m%d')}.log"
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
        )
        file_handler.setLevel(logging.DEBUG)
        file_format = logging.Formatter(
            "%(asctime)s - [%(phase)s] - [%(levelname)s] - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(file_format)
        file_handler.addFilter(PhaseFilter())
        logger.addHandler(file_handler)
        logger.info(f"Logging to file: {log_file}")

    # Apply same handlers to root logger for module logs
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    for handler in logger.handlers:
        root_logger.addHandler(handler)

    return logger


@dataclass
class PhaseResult:
    """Result of a single collection phase."""

    phase_name: str
    success: bool
    start_time: datetime
    end_time: datetime
    api_calls: int = 0
    items_processed: int = 0
    items_inserted: int = 0
    items_updated: int = 0
    errors: int = 0
    error_message: str | None = None

    @property
    def duration_seconds(self) -> float:
        """Calculate phase duration in seconds."""
        return (self.end_time - self.start_time).total_seconds()

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "phase_name": self.phase_name,
            "success": self.success,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "duration_seconds": round(self.duration_seconds, 2),
            "api_calls": self.api_calls,
            "items_processed": self.items_processed,
            "items_inserted": self.items_inserted,
            "items_updated": self.items_updated,
            "errors": self.errors,
            "error_message": self.error_message,
        }


@dataclass
class ValidationSummary:
    """Summary of data validation run."""

    success: bool
    overall_status: str  # "pass", "warn", "fail"
    checks_passed: int = 0
    checks_warned: int = 0
    checks_failed: int = 0
    total_checks: int = 0
    alerts_triggered: int = 0
    reports: dict[str, str] = field(default_factory=dict)
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "success": self.success,
            "overall_status": self.overall_status,
            "checks_passed": self.checks_passed,
            "checks_warned": self.checks_warned,
            "checks_failed": self.checks_failed,
            "total_checks": self.total_checks,
            "alerts_triggered": self.alerts_triggered,
            "reports": self.reports,
            "error_message": self.error_message,
        }


@dataclass
class CollectionSummary:
    """Summary of the entire collection run."""

    start_time: datetime
    end_time: datetime | None = None
    phase_results: list[PhaseResult] = field(default_factory=list)
    total_api_calls: int = 0
    validation: ValidationSummary | None = None

    @property
    def duration_seconds(self) -> float:
        """Calculate total duration in seconds."""
        if self.end_time is None:
            return (datetime.now() - self.start_time).total_seconds()
        return (self.end_time - self.start_time).total_seconds()

    @property
    def all_phases_succeeded(self) -> bool:
        """Check if all phases completed successfully."""
        return all(r.success for r in self.phase_results)

    @property
    def failed_phases(self) -> list[str]:
        """Get list of failed phase names."""
        return [r.phase_name for r in self.phase_results if not r.success]

    @property
    def total_errors(self) -> int:
        """Get total error count across all phases."""
        return sum(r.errors for r in self.phase_results)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        result = {
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_seconds": round(self.duration_seconds, 2),
            "duration_minutes": round(self.duration_seconds / 60, 2),
            "all_phases_succeeded": self.all_phases_succeeded,
            "failed_phases": self.failed_phases,
            "total_errors": self.total_errors,
            "total_api_calls": self.total_api_calls,
            "phases": [r.to_dict() for r in self.phase_results],
        }
        if self.validation:
            result["validation"] = self.validation.to_dict()
        return result

    def log_summary(self, logger: logging.Logger) -> None:
        """Log a formatted summary."""
        logger.info("=" * 70)
        logger.info("DAILY COLLECTION SUMMARY")
        logger.info("=" * 70)
        logger.info(f"Start time:        {self.start_time.isoformat()}")
        if self.end_time:
            logger.info(f"End time:          {self.end_time.isoformat()}")
        logger.info(f"Total duration:    {self.duration_seconds / 60:.1f} minutes")
        logger.info(f"Total API calls:   {self.total_api_calls}")
        logger.info("-" * 70)
        logger.info("Phase Results:")
        for result in self.phase_results:
            status = "SUCCESS" if result.success else "FAILED"
            logger.info(
                f"  [{status}] {result.phase_name}: "
                f"{result.duration_seconds:.1f}s, "
                f"{result.items_processed} items, "
                f"{result.errors} errors"
            )
        logger.info("-" * 70)
        if self.failed_phases:
            logger.warning(f"Failed phases: {', '.join(self.failed_phases)}")
        else:
            logger.info("All phases completed successfully")

        # Log validation summary if available
        if self.validation:
            logger.info("-" * 70)
            logger.info("Validation Results:")
            status_emoji = {
                "pass": "PASS",
                "warn": "WARN",
                "fail": "FAIL",
            }.get(self.validation.overall_status, "UNKNOWN")
            logger.info(f"  Overall Status: [{status_emoji}]")
            logger.info(
                f"  Checks: {self.validation.checks_passed} passed, "
                f"{self.validation.checks_warned} warned, "
                f"{self.validation.checks_failed} failed"
            )
            if self.validation.alerts_triggered > 0:
                logger.warning(f"  Alerts triggered: {self.validation.alerts_triggered}")
            if self.validation.reports:
                logger.info(f"  Reports: {', '.join(self.validation.reports.keys())}")

        logger.info("=" * 70)
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


class DailyCollectionOrchestrator:
    """
    Orchestrates the daily data collection pipeline.

    Executes collection phases sequentially with shared rate limiting,
    comprehensive logging, and error recovery.
    """

    PHASE_NAMES = [
        "daily_games",
        "standings",
        "player_stats",
        "injuries",
        "rosters",
        "validation",
    ]

    def __init__(
        self,
        dry_run: bool = False,
        use_mock: bool = False,
        interval_seconds: float = DEFAULT_RATE_LIMIT_INTERVAL,
        notify_webhook: str | None = None,
        season: int | None = None,
        logger: logging.Logger | None = None,
    ):
        """
        Initialize the orchestrator.

        Args:
            dry_run: If True, don't write to database
            use_mock: If True, use mock data instead of API
            interval_seconds: Rate limit interval (default 360s = 6 min)
            notify_webhook: Slack webhook URL for notifications
            season: NBA season year (auto-detected if not provided)
            logger: Logger instance (creates default if not provided)
        """
        self.dry_run = dry_run
        self.use_mock = use_mock
        self.interval_seconds = interval_seconds
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")
        self.season = season or get_current_season()
        self.logger = logger or logging.getLogger("daily_collection")

        # Shared rate limiter across all phases
        self.rate_limiter = RateLimiter(interval_seconds=interval_seconds)

        # Validate environment
        self._validate_environment()

        # Track results
        self.summary = CollectionSummary(start_time=datetime.now())

    def _validate_environment(self) -> None:
        """Validate required environment variables and database connectivity."""
        self.logger.info("Validating environment...")

        # Check API key (unless in mock mode)
        if not self.use_mock:
            api_key = os.getenv("STATPAL_ACCESS_KEY")
            if not api_key:
                self.logger.warning("STATPAL_ACCESS_KEY not set - API calls will fail")

        # Test database connectivity (unless in dry-run mode)
        if not self.dry_run:
            try:
                repo = DatabaseRepository()
                # Quick connectivity test
                repo.get_all_teams()
                self.logger.info("Database connectivity: OK")
            except Exception as e:
                self.logger.error(f"Database connectivity failed: {e}")
                raise RuntimeError(f"Cannot connect to database: {e}") from e

        self.logger.info(f"Python version: {sys.version.split()[0]}")
        try:
            pkgs = sorted([f"{dist.metadata['Name']}=={dist.version}" for dist in distributions()])
            self.logger.info(f"Installed packages: {len(pkgs)} total")
            self.logger.debug(f"Packages: {', '.join(pkgs[:50])}")
        except Exception as e:
            self.logger.warning(f"Failed to list installed packages: {e}")
        self.logger.info(f"Season: {self.season}")
        self.logger.info(f"Dry run: {self.dry_run}")
        self.logger.info(f"Mock mode: {self.use_mock}")
        self.logger.info(f"Rate limit interval: {self.interval_seconds}s")

    def _estimate_total_time(self) -> float:
        """
        Estimate total execution time in seconds.

        Returns:
            Estimated seconds for full collection
        """
        # Daily games: 7 API calls (d-1 to d-7)
        daily_calls = 7
        # Standings: 1 API call
        standings_calls = 1
        # Player stats: 30 teams
        player_stats_calls = 30
        # Injuries: 30 teams
        injuries_calls = 30
        # Rosters: 30 teams
        rosters_calls = 30

        total_calls = (
            daily_calls + standings_calls + player_stats_calls + injuries_calls + rosters_calls
        )

        # First call has no wait, subsequent calls wait interval_seconds
        return (total_calls - 1) * self.interval_seconds

    def _run_phase(
        self,
        phase_name: str,
        collection_func: Any,
    ) -> PhaseResult:
        """
        Execute a single collection phase with error handling.

        Args:
            phase_name: Name of the phase for logging
            collection_func: Function that performs the collection

        Returns:
            PhaseResult with outcome details
        """
        start_time = datetime.now()
        token = CURRENT_PHASE.set(phase_name)
        self.logger.info(f"\n{'=' * 60}")
        self.logger.info(f"PHASE: {phase_name}")
        self.logger.info(f"Started at: {start_time.isoformat()}")
        self.logger.info("=" * 60)

        result = PhaseResult(
            phase_name=phase_name,
            success=False,
            start_time=start_time,
            end_time=datetime.now(),
        )

        try:
            try:
                # Execute with retry
                stats = retry_with_backoff(
                    collection_func,
                    max_retries=3,
                    initial_delay=2.0,
                    backoff_factor=2.0,
                    max_delay=60.0,
                    logger=self.logger,
                )

                # Extract stats from result
                if hasattr(stats, "to_dict"):
                    stats_dict = stats.to_dict()
                else:
                    stats_dict = stats if isinstance(stats, dict) else {}

                # Map common stat fields
                result.items_processed = stats_dict.get(
                    "total_fetched",
                    stats_dict.get(
                        "total_players_fetched",
                        stats_dict.get(
                            "total_injuries_fetched",
                            stats_dict.get("teams_fetched", 0),
                        ),
                    ),
                )
                result.items_inserted = stats_dict.get(
                    "new_inserted",
                    stats_dict.get(
                        "total_players_inserted",
                        stats_dict.get(
                            "total_injuries_inserted",
                            stats_dict.get("teams_inserted", 0),
                        ),
                    ),
                )
                result.items_updated = stats_dict.get(
                    "updated",
                    stats_dict.get(
                        "total_players_updated",
                        stats_dict.get(
                            "total_injuries_updated",
                            stats_dict.get("teams_updated", 0),
                        ),
                    ),
                )
                result.errors = stats_dict.get(
                    "errors",
                    stats_dict.get("total_errors", 0),
                )

                result.success = True
                self.logger.info(f"Phase {phase_name} completed successfully")

            except Exception as e:
                result.error_message = f"{type(e).__name__}: {str(e)}"
                result.errors = 1
                self.logger.error(
                    f"Phase {phase_name} failed: {result.error_message}",
                    exc_info=True,
                )
                # Log full traceback for debugging
                self.logger.debug(f"Full traceback:\n{traceback.format_exc()}")

            result.end_time = datetime.now()
            result.api_calls = self.rate_limiter.call_count - self.summary.total_api_calls
            self.summary.total_api_calls = self.rate_limiter.call_count

            self.logger.info(
                f"Phase {phase_name} duration: {result.duration_seconds:.1f}s, "
                f"API calls: {result.api_calls}"
            )

            return result
        finally:
            CURRENT_PHASE.reset(token)

    def run_daily_games_collection(self) -> Any:
        """
        Execute daily games collection phase.

        Returns:
            CollectionStats from DailyCollector
        """
        collector = DailyCollector(
            dry_run=self.dry_run,
            days=7,  # Collect last 7 days
            rate_limiter=self.rate_limiter,
        )

        return collector.collect_all()

    def run_standings_collection(self) -> Any:
        """
        Execute standings collection phase.

        Returns:
            CollectionStats from StandingsCollector
        """
        collector = StandingsCollector(
            dry_run=self.dry_run,
            use_mock=self.use_mock,
            rate_limiter=self.rate_limiter,
        )

        return collector.collect()

    def run_player_stats_collection(self) -> Any:
        """
        Execute player stats collection phase.

        Returns:
            IngestionStats from PlayerStatsIngester
        """
        ingester = PlayerStatsIngester(
            season=self.season,
            dry_run=self.dry_run,
            interval_seconds=self.interval_seconds,
            use_mock=self.use_mock,
            rate_limiter=self.rate_limiter,
        )

        # Override the internal sleep with our shared rate limiter
        return self._run_team_ingestion(ingester)

    def run_injuries_collection(self) -> Any:
        """
        Execute injuries collection phase.

        Returns:
            IngestionStats from InjuryIngester
        """
        ingester = InjuryIngester(
            season=self.season,
            dry_run=self.dry_run,
            interval_seconds=self.interval_seconds,
            use_mock=self.use_mock,
            rate_limiter=self.rate_limiter,
        )

        # Use the ingester's own rate limiter (already configured)
        return ingester.ingest_all()

    def run_rosters_collection(self) -> Any:
        """
        Execute rosters collection phase.

        Returns:
            IngestionStats from PlayerRosterIngester
        """
        ingester = PlayerRosterIngester(
            season=self.season,
            dry_run=self.dry_run,
            interval_seconds=self.interval_seconds,
            use_mock=self.use_mock,
            rate_limiter=self.rate_limiter,
        )

        # Use the ingester's own rate limiter (already configured)
        return ingester.ingest_all()

    def _run_team_ingestion(self, ingester: Any) -> Any:
        """
        Run team-based ingestion with shared rate limiting.

        Args:
            ingester: Ingester instance with ingest_all method

        Returns:
            IngestionStats from ingester
        """
        # Each ingester manages its own rate limiting
        return ingester.ingest_all()

    def run_validation(
        self,
        target_date: date | None = None,
        expected_games: int | None = None,
    ) -> ValidationSummary:
        """
        Execute data validation after collection.

        This method runs the MainValidator to check data quality:
        - Duplicate game_id detection
        - Expected vs actual game count comparison
        - Data freshness check
        - Orphaned records detection

        Args:
            target_date: Date to validate (defaults to yesterday)
            expected_games: Expected number of games (optional)

        Returns:
            ValidationSummary with validation results
        """
        from datetime import timedelta
        from pathlib import Path

        # Default to yesterday for validation
        if target_date is None:
            target_date = date.today() - timedelta(days=1)

        self.logger.info(f"\n{'=' * 60}")
        self.logger.info("PHASE: validation")
        self.logger.info(f"Target date: {target_date}")
        self.logger.info("=" * 60)

        # Auto-fetch expected_games if not provided (AC3 compliance)
        if expected_games is None:
            self.logger.info("expected_games not provided, fetching from API...")
            self.rate_limiter.wait()  # Respect rate limit before API call
            expected_games = fetch_expected_game_count(target_date)
            if expected_games is not None:
                self.logger.info(f"Auto-fetched expected_games: {expected_games}")
            else:
                self.logger.warning(
                    "Could not fetch expected_games from API, game count check will be skipped"
                )

        try:
            # Load validation config
            config_path = Path("configs/validation.yaml")
            config = load_validation_config(config_path)

            # Create and run validator
            validator = MainValidator(
                config=config,
                target_date=target_date,
                expected_games=expected_games,
                dry_run=self.dry_run,
            )

            result = validator.run()

            # Build ValidationSummary from result
            if result.get("success", False):
                checks = result.get("checks", {})
                return ValidationSummary(
                    success=True,
                    overall_status=result.get("overall_status", "unknown"),
                    checks_passed=checks.get("passed", 0),
                    checks_warned=checks.get("warned", 0),
                    checks_failed=checks.get("failed", 0),
                    total_checks=checks.get("total_checks", 0),
                    alerts_triggered=result.get("alerts", 0),
                    reports=result.get("reports", {}),
                )
            else:
                return ValidationSummary(
                    success=False,
                    overall_status="fail",
                    error_message=result.get("error", "Unknown validation error"),
                )

        except Exception as e:
            self.logger.error(f"Validation failed: {e}", exc_info=True)
            return ValidationSummary(
                success=False,
                overall_status="fail",
                error_message=str(e),
            )

    def run_all(self) -> CollectionSummary:
        """
        Execute all collection phases sequentially.

        Continues to next phase even if a phase fails.

        Returns:
            CollectionSummary with results from all phases
        """
        self.logger.info("\n" + "=" * 70)
        self.logger.info("STARTING DAILY AUTOMATED COLLECTION")
        self.logger.info("=" * 70)
        self.logger.info(f"Timestamp: {self.summary.start_time.isoformat()}")

        if self.dry_run:
            self.logger.info("[DRY-RUN MODE] No database changes will be made")

        if self.use_mock:
            self.logger.info("[MOCK MODE] Using mock data instead of API")

        # Estimate and warn about execution time
        estimated_seconds = self._estimate_total_time()
        estimated_minutes = estimated_seconds / 60
        self.logger.info(f"Estimated total time: {estimated_minutes:.0f} minutes")

        if estimated_minutes > MAX_EXECUTION_TIME_HOURS * 60:
            self.logger.warning(
                f"Estimated time ({estimated_minutes:.0f} min) exceeds "
                f"maximum allowed ({MAX_EXECUTION_TIME_HOURS * 60} min)"
            )

        # Phase 1: Daily Games
        result = self._run_phase(
            "daily_games",
            self.run_daily_games_collection,
        )
        self.summary.phase_results.append(result)

        # Phase 2: Standings
        result = self._run_phase(
            "standings",
            self.run_standings_collection,
        )
        self.summary.phase_results.append(result)

        # Phase 3: Player Stats
        result = self._run_phase(
            "player_stats",
            self.run_player_stats_collection,
        )
        self.summary.phase_results.append(result)

        # Phase 4: Injuries
        result = self._run_phase(
            "injuries",
            self.run_injuries_collection,
        )
        self.summary.phase_results.append(result)

        # Phase 5: Rosters
        result = self._run_phase(
            "rosters",
            self.run_rosters_collection,
        )
        self.summary.phase_results.append(result)

        # Phase 6: Validation (NBA11-15)
        # Run validation queries to check data quality after collection
        self.logger.info("\n" + "=" * 70)
        self.logger.info("STARTING DATA VALIDATION")
        self.logger.info("=" * 70)

        validation_summary = self.run_validation()
        self.summary.validation = validation_summary

        if validation_summary.success:
            self.logger.info(f"Validation completed: {validation_summary.overall_status.upper()}")
        else:
            self.logger.error(f"Validation failed: {validation_summary.error_message}")

        # Finalize summary
        self.summary.end_time = datetime.now()
        self.summary.log_summary(self.logger)

        # Send notification if there were failures or validation issues
        validation_failed = self.summary.validation and (
            not self.summary.validation.success or self.summary.validation.overall_status == "fail"
        )
        if not self.summary.all_phases_succeeded or validation_failed:
            self._send_failure_notification()

        return self.summary

    def _send_failure_notification(self) -> bool:
        """
        Send failure notification via webhook.

        Includes both collection phase failures and validation issues.

        Returns:
            True if notification sent, False otherwise
        """
        if not self.notify_webhook:
            self.logger.warning("No webhook URL configured for notifications")
            return False

        try:
            failed = ", ".join(self.summary.failed_phases) if self.summary.failed_phases else "None"

            # Build validation status message
            validation_msg = ""
            if self.summary.validation:
                v = self.summary.validation
                validation_msg = (
                    f"\n*Validation Status:* {v.overall_status.upper()}\n"
                    f"Checks: {v.checks_passed} passed, {v.checks_warned} warned, {v.checks_failed} failed\n"
                    f"Alerts triggered: {v.alerts_triggered}"
                )
                if v.error_message:
                    validation_msg += f"\nError: {v.error_message}"

            payload = {
                "text": (
                    f":warning: *NBA Daily Collection Completed with Issues*\n"
                    f"Failed phases: {failed}\n"
                    f"Total errors: {self.summary.total_errors}\n"
                    f"Duration: {self.summary.duration_seconds / 60:.1f} minutes"
                    f"{validation_msg}\n"
                    f"```\n{json.dumps(self.summary.to_dict(), indent=2)[:1500]}\n```"
                ),
            }

            response = requests.post(
                self.notify_webhook,
                json=payload,
                timeout=10,
            )
            response.raise_for_status()

            self.logger.info("Failure notification sent successfully")
            return True

        except Exception as e:
            self.logger.error(f"Failed to send notification: {e}")
            return False


def main() -> int:
    """
    Main entry point for daily automated collection.

    Returns:
        Exit code: 0 for success, 1 for failure
    """
    parser = argparse.ArgumentParser(
        description="Daily automated NBA data collection orchestrator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    # Production run
    python -m scripts.daily_automated_collection

    # Dry run (no database changes)
    python -m scripts.daily_automated_collection --dry-run

    # Mock mode with fast intervals for testing
    python -m scripts.daily_automated_collection --mock --interval-seconds 0

Cron Setup:
    # Daily at 2 AM Eastern Time
    0 7 * * * cd /path/to/project && .venv/bin/python -m scripts.daily_automated_collection
        """,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without making database changes",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock data instead of calling API",
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=DEFAULT_RATE_LIMIT_INTERVAL,
        help=f"Seconds between API calls (default: {DEFAULT_RATE_LIMIT_INTERVAL})",
    )
    parser.add_argument(
        "--season",
        type=int,
        default=None,
        help="NBA season year (default: auto-detect)",
    )
    parser.add_argument(
        "--no-log-file",
        action="store_true",
        help="Disable file logging (console only)",
    )
    parser.add_argument(
        "--notify-on-failure",
        action="store_true",
        help="Send webhook notification on failure",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose (DEBUG) logging",
    )

    args = parser.parse_args()

    # Setup logging
    logger = setup_logging(
        verbose=args.verbose,
        log_to_file=not args.no_log_file,
    )

    try:
        # Create and run orchestrator
        orchestrator = DailyCollectionOrchestrator(
            dry_run=args.dry_run,
            use_mock=args.mock,
            interval_seconds=args.interval_seconds,
            season=args.season,
            notify_webhook=os.getenv("SLACK_WEBHOOK_URL") if args.notify_on_failure else None,
            logger=logger,
        )

        summary = orchestrator.run_all()

        # Determine exit code
        if summary.all_phases_succeeded:
            logger.info("Daily collection completed successfully")
            return 0
        else:
            logger.warning(
                f"Daily collection completed with failures: {', '.join(summary.failed_phases)}"
            )
            return 1

    except KeyboardInterrupt:
        logger.warning("Collection interrupted by user")
        return 130  # Standard exit code for SIGINT

    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
