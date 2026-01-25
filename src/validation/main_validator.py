#!/usr/bin/env python
"""
[NBA11-105/106/107] Main validator CLI entry point.

Integrates QueryValidator, ReportGenerator, and NotificationService
into a unified command-line tool for NBA data validation.

Usage:
    python -m src.validation.main_validator
    python -m src.validation.main_validator --date 2025-01-15 --expected-games 10
    python -m src.validation.main_validator --dry-run
    python -m src.validation.main_validator --config configs/validation.yaml

Environment Variables:
    DATABASE_URL: Database connection URL (default: sqlite:///./nba_predictor.db)
    STATPAL_API_KEY: API key for StatPal (for expected game count lookup)
"""

import argparse
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from src.db.repository import DatabaseRepository

from .alerts import AlertConfig
from .notification_service import NotificationService, NotificationThresholds
from .query_validator import QueryValidator
from .reporter import DailyReport, ValidationReporter

logger = logging.getLogger(__name__)


def setup_logging(level: str = "INFO", log_format: str | None = None) -> None:
    """
    Configure logging for the validator.

    Args:
        level: Logging level (DEBUG, INFO, WARNING, ERROR)
        log_format: Optional custom log format
    """
    if log_format is None:
        log_format = "%(asctime)s - %(levelname)s - %(name)s - %(message)s"

    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format=log_format,
        handlers=[logging.StreamHandler(sys.stdout)],
    )


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """
    Load configuration from YAML file.

    Args:
        config_path: Path to config file (defaults to configs/validation.yaml)

    Returns:
        Configuration dictionary
    """
    if config_path is None:
        config_path = Path("configs/validation.yaml")

    if config_path.exists():
        with open(config_path, encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
            logger.info(f"Loaded configuration from {config_path}")
            return config

    logger.warning(f"Config file not found: {config_path}, using defaults")
    return get_default_config()


def get_default_config() -> dict[str, Any]:
    """
    Get default configuration.

    Returns:
        Default configuration dictionary
    """
    return {
        "report_dir": "reports/validation",
        "always_send_summary": False,
        "alerts": {
            "duplicate_threshold": 0,
            "game_count_diff_threshold": 2,
            "stale_data_hours": 24,
            "enable_email": False,
            "enable_slack": False,
            "email_recipients": [],
            "smtp_host": "",
            "smtp_port": 587,
            "smtp_user": "",
            "smtp_password": "",
            "from_email": "",
            "slack_webhook_url": "",
        },
        "thresholds": {
            "duplicate_count_threshold": 0,
            "game_count_diff_threshold": 20.0,
            "stale_data_hours": 24,
        },
        "checks": {
            "duplicate_games": {"enabled": True},
            "game_count": {"enabled": True},
            "freshness": {"enabled": True, "max_age_hours": 24},
            "orphaned_records": {"enabled": True},
        },
        "logging": {
            "level": "INFO",
            "format": "%(asctime)s - %(levelname)s - %(name)s - %(message)s",
        },
    }


def get_season_from_date(target_date: date) -> int:
    """
    Determine NBA season from date.

    NBA seasons run from October to June.

    Args:
        target_date: Date to determine season for

    Returns:
        Season year (e.g., 2025 for 2025-26 season)
    """
    if target_date.month >= 10:
        return target_date.year
    else:
        return target_date.year - 1


class MainValidator:
    """
    Main validator class that orchestrates the complete validation process.

    Integrates:
    - QueryValidator for running database checks
    - ValidationReporter for generating reports
    - NotificationService for sending alerts

    Attributes:
        config: Configuration dictionary
        target_date: Date to validate
        expected_games: Expected number of games (optional)
        dry_run: If True, don't send notifications
        repo: DatabaseRepository instance
        session: Database session
        query_validator: QueryValidator instance
        reporter: ValidationReporter instance
        notification_service: NotificationService instance
    """

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        target_date: date | None = None,
        expected_games: int | None = None,
        dry_run: bool = False,
        database_url: str | None = None,
    ):
        """
        Initialize main validator.

        Args:
            config: Configuration dictionary (or loaded from default path)
            target_date: Date to validate (defaults to yesterday)
            expected_games: Expected number of games (optional)
            dry_run: If True, don't send notifications
            database_url: Database connection URL (optional)
        """
        self.config = config or load_config()
        self.target_date = target_date or (datetime.now().date() - timedelta(days=1))
        self.expected_games = expected_games
        self.dry_run = dry_run

        # Setup logging
        log_config = self.config.get("logging", {})
        setup_logging(
            level=log_config.get("level", "INFO"),
            log_format=log_config.get("format"),
        )

        # Initialize database connection
        self.repo = DatabaseRepository(database_url=database_url)
        self.session = self.repo.get_session()

        # Initialize components
        report_dir = Path(self.config.get("report_dir", "reports/validation"))
        checks_config = self.config.get("checks", {})

        self.query_validator = QueryValidator(self.session)
        self.reporter = ValidationReporter(
            self.session, report_dir=report_dir, checks_config=checks_config
        )

        # Initialize notification service
        alert_config = AlertConfig.from_dict(self.config.get("alerts", {}))
        # AC5: Support both 'thresholds' section and fallback to 'alerts' section
        # for backward compatibility with existing configs
        thresholds_config = self.config.get("thresholds")
        if thresholds_config is None:
            # Fallback: read thresholds from 'alerts' section (backward compatibility)
            thresholds_config = self.config.get("alerts", {})
        thresholds = NotificationThresholds.from_dict(thresholds_config)
        self.notification_service = NotificationService(alert_config, thresholds)

    def run(self) -> dict[str, Any]:
        """
        Run complete validation process.

        Steps:
        1. Run all validation queries via QueryValidator
        2. Generate and save reports (JSON, CSV, HTML)
        3. Check thresholds and send notifications (unless dry_run)

        Returns:
            Dict with validation results summary
        """
        logger.info("=" * 60)
        logger.info("NBA DATA VALIDATION - MAIN VALIDATOR")
        logger.info(f"Target date: {self.target_date}")
        logger.info(f"Timestamp: {datetime.now().isoformat()}")
        logger.info(f"Dry run: {self.dry_run}")
        logger.info("=" * 60)

        try:
            # Determine season
            season = get_season_from_date(self.target_date)
            logger.info(f"Season: {season}-{season + 1}")

            # Step 1: Run validation queries
            logger.info("Step 1: Running validation queries...")
            checks_config = self.config.get("checks", {})
            max_age_hours = checks_config.get("freshness", {}).get("max_age_hours", 24)
            query_results = self.query_validator.run_all_checks(
                target_date=self.target_date,
                expected_games=self.expected_games,
                season=season,
                max_age_hours=max_age_hours,
                checks_config=checks_config,
            )
            logger.info(f"Query results: {query_results['summary']}")

            # Step 2: Generate reports
            logger.info("Step 2: Generating reports...")
            report = self._run_reporter_validation(season)

            json_path = self.reporter.save_json_report(report)
            csv_path = self.reporter.save_csv_report(report)
            html_path = self.reporter.save_html_report(report)

            logger.info(f"  JSON report: {json_path}")
            logger.info(f"  CSV report:  {csv_path}")
            logger.info(f"  HTML report: {html_path}")

            # Step 3: Process notifications
            logger.info("Step 3: Processing notifications...")
            notification_result = self._process_notifications(query_results)

            # Log summary
            self._log_summary(query_results, notification_result)

            return {
                "success": True,
                "target_date": self.target_date.isoformat(),
                "overall_status": query_results["summary"]["overall_status"],
                "checks": query_results["summary"],
                "daily_stats": query_results["daily_stats"],
                "alerts": notification_result["alerts_triggered"],
                "reports": {
                    "json": str(json_path),
                    "csv": str(csv_path),
                    "html": str(html_path),
                },
            }

        except Exception as e:
            logger.error(f"Validation failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "target_date": self.target_date.isoformat(),
            }

        finally:
            self.close()

    def _run_reporter_validation(self, season: int) -> DailyReport:
        """
        Run validation through reporter for report generation.

        Args:
            season: NBA season year

        Returns:
            DailyReport instance
        """
        return self.reporter.run_daily_validation(
            target_date=self.target_date,
            expected_game_count=self.expected_games,
            season=season,
        )

    def _process_notifications(self, query_results: dict[str, Any]) -> dict[str, Any]:
        """
        Process notifications based on query results.

        Args:
            query_results: Results from QueryValidator.run_all_checks()

        Returns:
            Notification processing result dict
        """
        # Get checks config for filtering enabled checks only
        checks_config = self.config.get("checks", {})

        if self.dry_run:
            logger.info("[DRY-RUN] Skipping notification sending")
            # Only detect alerts without sending - do NOT call check_and_notify
            # which would trigger actual send via senders
            alerts = self._detect_alerts_only(query_results, checks_config)
            return {
                "alerts_triggered": len(alerts),
                "alerts": [a.to_dict() for a in alerts],
                "send_results": {},
                "dry_run": True,
            }

        # For non-dry-run, use check_and_notify but pass checks config
        return self.notification_service.check_and_notify(
            query_results, checks_config=checks_config
        )

    def _detect_alerts_only(
        self, query_results: dict[str, Any], checks_config: dict[str, Any]
    ) -> list:
        """
        Detect alerts without sending notifications (for dry-run mode).

        Args:
            query_results: Results from QueryValidator.run_all_checks()
            checks_config: Configuration for which checks are enabled

        Returns:
            List of Alert objects that would be triggered
        """
        from .alerts import Alert

        alerts: list = []
        checks = query_results.get("checks", {})
        thresholds = self.notification_service.thresholds

        # Check duplicate threshold (only if enabled in config)
        if checks_config.get("duplicate_games", {}).get("enabled", True):
            dup_check = checks.get("duplicate_games", {})
            dup_count = dup_check.get("duplicate_count", 0)
            if dup_count > thresholds.duplicate_count_threshold:
                alerts.append(
                    Alert(
                        severity="critical",
                        title="Duplicate Games Detected",
                        message=(
                            f"Found {dup_count} duplicate game_id entries. "
                            f"Threshold: {thresholds.duplicate_count_threshold}"
                        ),
                        details=dup_check,
                    )
                )

        # Check game count threshold (only if enabled in config)
        if checks_config.get("game_count", {}).get("enabled", True):
            count_check = checks.get("game_count", {})
            diff_rate = count_check.get("difference_rate", 0.0)
            if diff_rate > thresholds.game_count_diff_threshold:
                severity = "critical" if count_check.get("status") == "fail" else "warning"
                alerts.append(
                    Alert(
                        severity=severity,
                        title="Game Count Mismatch",
                        message=(
                            f"Expected {count_check.get('expected', 'N/A')} games, "
                            f"got {count_check.get('actual', 'N/A')}. "
                            f"Difference: {diff_rate:.1f}%, "
                            f"threshold: {thresholds.game_count_diff_threshold}%"
                        ),
                        details=count_check,
                    )
                )

        # Check freshness threshold (only if enabled in config)
        if checks_config.get("freshness", {}).get("enabled", True):
            fresh_check = checks.get("data_freshness", {})
            if fresh_check.get("is_stale", False):
                age = fresh_check.get("age_hours", 0)
                alerts.append(
                    Alert(
                        severity="warning",
                        title="Stale Data",
                        message=(
                            f"Data is {age:.1f} hours old. "
                            f"Threshold: {thresholds.stale_data_hours} hours"
                        ),
                        details=fresh_check,
                    )
                )

        # Check orphaned records (only if enabled in config)
        if checks_config.get("orphaned_records", {}).get("enabled", True):
            orphan_check = checks.get("orphaned_records", {})
            orphan_count = orphan_check.get("orphan_count", 0)
            if orphan_count > 0:
                alerts.append(
                    Alert(
                        severity="critical",
                        title="Orphaned Records Found",
                        message=f"Found {orphan_count} games with invalid team references",
                        details=orphan_check,
                    )
                )

        # Check data completeness (only if enabled in config)
        if checks_config.get("data_completeness", {}).get("enabled", True):
            completeness_check = checks.get("data_completeness", {})
            incomplete_count = completeness_check.get("incomplete_count", 0)
            if incomplete_count > 0:
                alerts.append(
                    Alert(
                        severity="warning",
                        title="Incomplete Game Data Found",
                        message=f"Found {incomplete_count} completed games with missing scores",
                        details=completeness_check,
                    )
                )

        return alerts

    def _log_summary(
        self, query_results: dict[str, Any], notification_result: dict[str, Any]
    ) -> None:
        """Log validation summary."""
        summary = query_results["summary"]

        logger.info("=" * 60)
        logger.info("VALIDATION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Overall status: {summary['overall_status'].upper()}")
        logger.info(f"Checks passed: {summary['passed']}/{summary['total_checks']}")
        logger.info(f"Warnings: {summary['warned']}")
        logger.info(f"Failures: {summary['failed']}")
        logger.info(f"Alerts triggered: {notification_result['alerts_triggered']}")
        logger.info("=" * 60)

    def close(self) -> None:
        """Close database session."""
        if hasattr(self, "session") and self.session:
            self.session.close()

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()
        return False


def run_validation(
    target_date: date | None = None,
    expected_games: int | None = None,
    config_path: Path | None = None,
    dry_run: bool = False,
    database_url: str | None = None,
) -> dict[str, Any]:
    """
    Convenience function to run validation.

    Args:
        target_date: Date to validate (defaults to yesterday)
        expected_games: Expected number of games
        config_path: Path to config file
        dry_run: If True, don't send notifications
        database_url: Database connection URL

    Returns:
        Validation result dictionary
    """
    config = load_config(config_path)

    with MainValidator(
        config=config,
        target_date=target_date,
        expected_games=expected_games,
        dry_run=dry_run,
        database_url=database_url,
    ) as validator:
        return validator.run()


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="NBA Data Validation System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m src.validation.main_validator
  python -m src.validation.main_validator --date 2025-01-15 --expected-games 10
  python -m src.validation.main_validator --dry-run
  python -m src.validation.main_validator --config configs/validation.yaml
        """,
    )

    parser.add_argument(
        "--date",
        "-d",
        type=str,
        help="Target date to validate (YYYY-MM-DD format, defaults to yesterday)",
    )

    parser.add_argument(
        "--expected-games",
        "-e",
        type=int,
        help="Expected number of games for the target date",
    )

    parser.add_argument(
        "--config",
        "-c",
        type=str,
        default="configs/validation.yaml",
        help="Path to configuration file (default: configs/validation.yaml)",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run validation without sending notifications",
    )

    parser.add_argument(
        "--database-url",
        type=str,
        help="Database connection URL (overrides config/env)",
    )

    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose (DEBUG) logging",
    )

    parser.add_argument(
        "--json-output",
        action="store_true",
        help="Output results as JSON to stdout",
    )

    return parser.parse_args()


def main() -> int:
    """
    Main entry point for CLI.

    Returns:
        Exit code (0 for success, 1 for validation failures, 2 for errors)
    """
    args = parse_args()

    # Setup logging
    log_level = "DEBUG" if args.verbose else "INFO"
    setup_logging(level=log_level)

    # Parse target date
    target_date = None
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            logger.error(f"Invalid date format: {args.date}. Use YYYY-MM-DD.")
            return 2

    # Load config
    config_path = Path(args.config) if args.config else None

    try:
        result = run_validation(
            target_date=target_date,
            expected_games=args.expected_games,
            config_path=config_path,
            dry_run=args.dry_run,
            database_url=args.database_url,
        )

        # Output JSON if requested
        if args.json_output:
            import json

            print(json.dumps(result, indent=2, default=str))

        # Return appropriate exit code
        if not result.get("success", False):
            return 2

        overall_status = result.get("overall_status", "unknown")
        if overall_status == "fail":
            return 1

        return 0

    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
