#!/usr/bin/env python3
"""
Daily data validation and quality check script.

Runs validation checks on collected NBA data and generates reports.
Can send alerts when anomalies are detected.

Usage:
    python -m scripts.validate_daily [--date YYYY-MM-DD] [--expected-games N]
    python -m scripts.validate_daily --config configs/validation.yaml

Schedule:
    Designed to run daily after data collection via cron job.
"""

import argparse
import logging
import sys
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.validation.reporter import ValidationReporter
from src.validation.alerts import AlertManager, AlertConfig

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


def load_config(config_path: Optional[Path]) -> dict:
    """Load configuration from YAML file or return defaults."""
    if config_path and config_path.exists():
        with open(config_path, "r") as f:
            return yaml.safe_load(f) or {}
    return {}


def get_season_from_date(target_date: date) -> int:
    """Determine NBA season from date."""
    if target_date.month >= 10:
        return target_date.year
    else:
        return target_date.year - 1


class DailyValidator:
    """
    Orchestrates daily data validation process.

    Runs validation queries, generates reports, and sends alerts.
    """

    def __init__(
        self,
        config: dict,
        target_date: Optional[date] = None,
        expected_games: Optional[int] = None,
        dry_run: bool = False,
    ):
        """
        Initialize validator.

        Args:
            config: Configuration dictionary
            target_date: Date to validate (defaults to yesterday)
            expected_games: Expected number of games (optional)
            dry_run: If True, don't send alerts
        """
        self.config = config
        self.target_date = target_date or (datetime.now().date() - timedelta(days=1))
        self.expected_games = expected_games
        self.dry_run = dry_run

        # Initialize components
        self.repo = DatabaseRepository()
        self.session = self.repo.get_session()

        # Initialize reporter with checks config
        checks_config = config.get("checks", {})
        self.reporter = ValidationReporter(
            self.session,
            report_dir=Path(config.get("report_dir", "reports/validation")),
            checks_config=checks_config,
        )

        # Alert configuration with aligned freshness threshold
        alert_config = config.get("alerts", {})
        # Align stale_data_hours with freshness.max_age_hours from checks config
        freshness_max_age = checks_config.get("freshness", {}).get("max_age_hours", 24)
        if "stale_data_hours" not in alert_config:
            alert_config["stale_data_hours"] = freshness_max_age
        self.alert_manager = AlertManager(AlertConfig.from_dict(alert_config))

    def run(self) -> dict:
        """
        Run complete validation process.

        Returns:
            Dict with validation results summary
        """
        logger.info("=" * 60)
        logger.info("NBA DAILY DATA VALIDATION")
        logger.info(f"Target date: {self.target_date}")
        logger.info(f"Timestamp: {datetime.now().isoformat()}")
        logger.info("=" * 60)

        try:
            # Determine season
            season = get_season_from_date(self.target_date)

            # Run validation
            logger.info("Running validation checks...")
            report = self.reporter.run_daily_validation(
                target_date=self.target_date, expected_game_count=self.expected_games, season=season
            )

            # Save reports
            logger.info("Saving reports...")
            json_path = self.reporter.save_json_report(report)
            html_path = self.reporter.save_html_report(report)
            logger.info(f"  JSON report: {json_path}")
            logger.info(f"  HTML report: {html_path}")

            # Process alerts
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

            # Log summary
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

            return {
                "success": True,
                "target_date": self.target_date.isoformat(),
                "overall_status": summary["overall_status"],
                "checks": {
                    "total": summary["total"],
                    "passed": summary["passed"],
                    "warned": summary["warned"],
                    "failed": summary["failed"],
                },
                "alerts": alert_result["alerts_detected"],
                "reports": {"json": str(json_path), "html": str(html_path)},
            }

        except Exception as e:
            logger.error(f"Validation failed: {e}")
            return {"success": False, "error": str(e), "target_date": self.target_date.isoformat()}

        finally:
            self.session.close()


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Run daily data validation checks")
    parser.add_argument(
        "--date",
        type=str,
        help="Target date to validate (YYYY-MM-DD, defaults to yesterday)",
    )
    parser.add_argument(
        "--expected-games",
        type=int,
        help="Expected number of games for the date",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("configs/validation.yaml"),
        help="Path to configuration file",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without sending alerts",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Parse target date
    target_date = None
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            logger.error(f"Invalid date format: {args.date}. Use YYYY-MM-DD")
            sys.exit(1)

    # Load config
    config = load_config(args.config)

    # Run validation
    validator = DailyValidator(
        config=config,
        target_date=target_date,
        expected_games=args.expected_games,
        dry_run=args.dry_run,
    )

    result = validator.run()

    if result["success"]:
        if result["overall_status"] == "fail":
            logger.warning("Validation completed with failures")
            sys.exit(1)
        elif result["overall_status"] == "warn":
            logger.info("Validation completed with warnings")
            sys.exit(0)
        else:
            logger.info("Validation completed successfully")
            sys.exit(0)
    else:
        logger.error("Validation failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
