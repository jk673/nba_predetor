"""
[NBA11-105/106/107] Main data validation module.

Provides the DailyValidator class that orchestrates:
- Validation query execution
- Report generation (JSON/CSV/HTML)
- Alert detection and notification

Usage:
    from src.validation.data_validator import DailyValidator, run_validation

    # Programmatic usage
    result = run_validation(
        target_date=date.today() - timedelta(days=1),
        expected_games=10,
        dry_run=False
    )

    # Or use DailyValidator directly
    validator = DailyValidator(config={}, target_date=target_date)
    result = validator.run()
"""

import logging
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional, Dict, Any

import yaml

from src.db.repository import DatabaseRepository
from .reporter import ValidationReporter, DailyReport
from .alerts import AlertManager, AlertConfig

logger = logging.getLogger(__name__)


def get_season_from_date(target_date: date) -> int:
    """
    Determine NBA season from date.

    NBA seasons run from October to June, so:
    - October onwards = current year's season
    - Before October = previous year's season

    Args:
        target_date: Date to determine season for

    Returns:
        Season year (e.g., 2025 for 2025-26 season)
    """
    if target_date.month >= 10:
        return target_date.year
    else:
        return target_date.year - 1


def load_config(config_path: Optional[Path] = None) -> Dict[str, Any]:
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
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    logger.warning(f"Config file not found: {config_path}, using defaults")
    return {}


class DailyValidator:
    """
    Orchestrates daily data validation process.

    Runs validation queries, generates reports, and sends alerts
    based on configured thresholds.

    Attributes:
        config: Configuration dictionary
        target_date: Date being validated
        expected_games: Expected number of games (optional)
        dry_run: If True, detect but don't send alerts
        session: Database session
        reporter: ValidationReporter instance
        alert_manager: AlertManager instance
    """

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        target_date: Optional[date] = None,
        expected_games: Optional[int] = None,
        dry_run: bool = False,
        database_url: Optional[str] = None,
    ):
        """
        Initialize validator.

        Args:
            config: Configuration dictionary (or loaded from default path)
            target_date: Date to validate (defaults to yesterday)
            expected_games: Expected number of games (optional)
            dry_run: If True, don't send alerts
            database_url: Database connection URL (optional)
        """
        self.config = config or load_config()
        self.target_date = target_date or (datetime.now().date() - timedelta(days=1))
        self.expected_games = expected_games
        self.dry_run = dry_run

        # Initialize database connection
        self.repo = DatabaseRepository(database_url=database_url)
        self.session = self.repo.get_session()

        # Initialize reporter with checks config
        report_dir = Path(self.config.get("report_dir", "reports/validation"))
        checks_config = self.config.get("checks", {})
        self.reporter = ValidationReporter(
            self.session, report_dir=report_dir, checks_config=checks_config
        )

        # Initialize alert manager with aligned freshness threshold
        alert_config = self.config.get("alerts", {})
        # Align stale_data_hours with freshness.max_age_hours from checks config
        freshness_max_age = checks_config.get("freshness", {}).get("max_age_hours", 24)
        if "stale_data_hours" not in alert_config:
            alert_config["stale_data_hours"] = freshness_max_age
        self.alert_manager = AlertManager(AlertConfig.from_dict(alert_config))

    def run(self) -> Dict[str, Any]:
        """
        Run complete validation process.

        Steps:
        1. Run all validation queries
        2. Generate and save reports (JSON, CSV, HTML)
        3. Detect anomalies
        4. Send alerts (unless dry_run)

        Returns:
            Dict with validation results summary:
            {
                "success": bool,
                "target_date": str,
                "overall_status": "pass" | "warn" | "fail",
                "checks": {"total": int, "passed": int, "warned": int, "failed": int},
                "alerts": int,
                "reports": {"json": str, "csv": str, "html": str}
            }
        """
        logger.info("=" * 60)
        logger.info("NBA DAILY DATA VALIDATION")
        logger.info(f"Target date: {self.target_date}")
        logger.info(f"Timestamp: {datetime.now().isoformat()}")
        logger.info("=" * 60)

        try:
            # Determine season
            season = get_season_from_date(self.target_date)
            logger.info(f"Season: {season}-{season + 1}")

            # Run validation checks
            logger.info("Running validation checks...")
            report = self.reporter.run_daily_validation(
                target_date=self.target_date,
                expected_game_count=self.expected_games,
                season=season,
            )

            # Save reports
            logger.info("Saving reports...")
            json_path = self.reporter.save_json_report(report)
            csv_path = self.reporter.save_csv_report(report)
            html_path = self.reporter.save_html_report(report)

            logger.info(f"  JSON report: {json_path}")
            logger.info(f"  CSV report:  {csv_path}")
            logger.info(f"  HTML report: {html_path}")

            # Process alerts
            alert_result = self._process_alerts(report)

            # Log summary
            self._log_summary(report, alert_result)

            return {
                "success": True,
                "target_date": self.target_date.isoformat(),
                "overall_status": report.summary["overall_status"],
                "checks": {
                    "total": report.summary["total"],
                    "passed": report.summary["passed"],
                    "warned": report.summary["warned"],
                    "failed": report.summary["failed"],
                },
                "alerts": alert_result["alerts_detected"],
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

    def _process_alerts(self, report: DailyReport) -> Dict[str, Any]:
        """
        Process alerts based on validation report.

        Args:
            report: DailyReport to analyze

        Returns:
            Alert processing result dict
        """
        alert_result = {"alerts_detected": 0, "alerts": [], "send_results": {}}

        if not self.dry_run:
            logger.info("Processing alerts...")
            alert_result = self.alert_manager.process_report(
                report, always_send=self.config.get("always_send_summary", False)
            )
            if alert_result["alerts_detected"] > 0:
                logger.warning(f"Detected {alert_result['alerts_detected']} anomalies")
        else:
            logger.info("[DRY-RUN] Skipping alert sending")
            alerts = self.alert_manager.detect_anomalies(report)
            alert_result["alerts_detected"] = len(alerts)
            alert_result["alerts"] = [a.to_dict() for a in alerts]

        return alert_result

    def _log_summary(self, report: DailyReport, alert_result: Dict[str, Any]) -> None:
        """Log validation summary."""
        summary = report.summary

        logger.info("=" * 60)
        logger.info("VALIDATION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Overall status: {summary['overall_status'].upper()}")
        logger.info(f"Checks passed: {summary['passed']}/{summary['total']}")
        logger.info(f"Warnings: {summary['warned']}")
        logger.info(f"Failures: {summary['failed']}")
        logger.info(f"Alerts detected: {alert_result['alerts_detected']}")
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
    target_date: Optional[date] = None,
    expected_games: Optional[int] = None,
    config_path: Optional[Path] = None,
    dry_run: bool = False,
    database_url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Convenience function to run validation.

    Args:
        target_date: Date to validate (defaults to yesterday)
        expected_games: Expected number of games
        config_path: Path to config file
        dry_run: If True, don't send alerts
        database_url: Database connection URL

    Returns:
        Validation result dictionary
    """
    config = load_config(config_path)

    with DailyValidator(
        config=config,
        target_date=target_date,
        expected_games=expected_games,
        dry_run=dry_run,
        database_url=database_url,
    ) as validator:
        return validator.run()
