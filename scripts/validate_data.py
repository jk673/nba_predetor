#!/usr/bin/env python3
"""
Manual data validation script for NBA database.

Runs comprehensive validation checks on the NBA database to verify
data quality and integrity. Can be run independently of the collection
process for ad-hoc validation.

Usage:
    python -m scripts.validate_data [--days N] [--date YYYY-MM-DD] [--send-notification]

Examples:
    # Validate last 7 days (default)
    python -m scripts.validate_data

    # Validate specific date
    python -m scripts.validate_data --date 2025-11-15

    # Validate specific number of days
    python -m scripts.validate_data --days 14

    # Validate specific date range
    python -m scripts.validate_data --start-date 2025-11-01 --end-date 2025-11-15

    # Validate and send notification if issues found
    python -m scripts.validate_data --days 7 --send-notification

    # Fix duplicate records (removes newer duplicates)
    python -m scripts.validate_data --fix-duplicates
"""

import argparse
import json
import logging
import os
import sys
from datetime import date, datetime, timedelta

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.db.schema import GameRecord
from src.db.validation import DataValidator

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


def parse_date(date_str: str) -> date:
    """Parse date string in YYYY-MM-DD format."""
    return datetime.strptime(date_str, "%Y-%m-%d").date()


def send_notification(report, webhook_url: str | None = None) -> bool:
    """
    Send validation notification via webhook.

    Args:
        report: ValidationReport object with validation results
        webhook_url: Webhook URL for notifications (defaults to SLACK_WEBHOOK_URL env var)

    Returns:
        True if notification was sent, False otherwise
    """
    webhook_url = webhook_url or os.getenv("SLACK_WEBHOOK_URL")

    if not webhook_url:
        logger.warning("No webhook URL configured for notifications")
        return False

    try:
        # Determine notification level
        if report.has_critical_issues():
            icon = "🚨"
            level = "CRITICAL"
        elif report.has_warnings():
            icon = "⚠️"
            level = "WARNING"
        else:
            icon = "✅"
            level = "INFO"

        payload = {
            "text": (
                f"{icon} *NBA Data Validation - {level}*\n"
                f"Validation Date: {datetime.now().date()}\n"
                f"Date Range: {report.start_date} to {report.end_date}\n"
                f"\n"
                f"*Summary:*\n"
                f"• Checks run: {report.total_checks}\n"
                f"• Checks passed: {report.passed_checks}\n"
                f"• Duplicates found: {report.duplicate_count}\n"
                f"• Incomplete scores: {report.incomplete_score_count}\n"
                f"• Invalid FKs: {report.invalid_fk_count}\n"
                f"\n"
                f"*Details:*\n"
                f"```\n{report.to_detailed_string()}\n```"
            ),
        }

        response = requests.post(
            webhook_url,
            json=payload,
            timeout=10,
        )
        response.raise_for_status()

        logger.info("Validation notification sent successfully")
        return True

    except Exception as e:
        logger.error(f"Failed to send notification: {e}")
        return False


def fix_duplicates(repo: DatabaseRepository, dry_run: bool = True) -> int:
    """
    Fix duplicate game_ids by removing newer duplicate records.

    Args:
        repo: Database repository instance
        dry_run: If True, only report what would be deleted

    Returns:
        Number of duplicate records removed (or would be removed if dry_run)
    """
    duplicates = repo.find_duplicate_game_ids()
    if not duplicates:
        logger.info("No duplicates found to fix")
        return 0

    removed_count = 0
    with repo.get_session() as session:
        for game_id, _count in duplicates:
            # Find all records with this game_id
            records = (
                session.query(GameRecord)
                .filter_by(game_id=game_id)
                .order_by(GameRecord.created_at.asc())
                .all()
            )

            # Keep the oldest record, delete the rest
            records_to_delete = records[1:]  # Skip first (oldest)

            for record in records_to_delete:
                if dry_run:
                    logger.info(
                        f"[DRY-RUN] Would delete duplicate: game_id={game_id}, "
                        f"id={record.id}, created_at={record.created_at}"
                    )
                else:
                    logger.info(
                        f"Deleting duplicate: game_id={game_id}, "
                        f"id={record.id}, created_at={record.created_at}"
                    )
                    session.delete(record)
                removed_count += 1

        if not dry_run:
            session.commit()

    return removed_count


def main():
    """Main entry point for validation script."""
    parser = argparse.ArgumentParser(
        description="Validate NBA data quality in the database",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s                          # Validate last 7 days
  %(prog)s --date 2025-11-15        # Validate specific date
  %(prog)s --days 14                # Validate last 14 days
  %(prog)s --start-date 2025-11-01 --end-date 2025-11-15
  %(prog)s --send-notification      # Send webhook notification if issues found
  %(prog)s --fix-duplicates         # Remove duplicate records (dry-run)
  %(prog)s --fix-duplicates --no-dry-run  # Actually remove duplicates
        """,
    )
    parser.add_argument(
        "--date",
        type=str,
        help="Specific date to validate (YYYY-MM-DD format)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="Number of days to validate (default: 7). Ignored if --date or --start-date is specified.",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        help="Start date for validation (YYYY-MM-DD format)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        help="End date for validation (YYYY-MM-DD format, default: today)",
    )
    parser.add_argument(
        "--fix-duplicates",
        action="store_true",
        help="Attempt to fix duplicate records by removing newer duplicates",
    )
    parser.add_argument(
        "--no-dry-run",
        action="store_true",
        help="Actually perform fixes (without this flag, --fix-duplicates only reports)",
    )
    parser.add_argument(
        "--send-notification",
        action="store_true",
        help="Send webhook notification if issues found",
    )
    parser.add_argument(
        "--output-json",
        action="store_true",
        help="Output results as JSON to stdout",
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

    # Determine date range
    if args.date:
        # Single date specified
        start_date = parse_date(args.date)
        end_date = start_date
    elif args.start_date:
        start_date = parse_date(args.start_date)
        end_date = parse_date(args.end_date) if args.end_date else date.today()
    else:
        end_date = parse_date(args.end_date) if args.end_date else date.today()
        start_date = end_date - timedelta(days=args.days)

    logger.info("=" * 60)
    logger.info("NBA DATA VALIDATION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Date range: {start_date} to {end_date}")
    logger.info("=" * 60)

    try:
        # Initialize repository and validator
        repo = DatabaseRepository()
        validator = DataValidator(repo=repo)

        # Handle --fix-duplicates mode
        if args.fix_duplicates:
            dry_run = not args.no_dry_run
            mode_str = "[DRY-RUN] " if dry_run else ""
            logger.info(f"{mode_str}Checking for duplicate records...")

            removed_count = fix_duplicates(repo, dry_run=dry_run)

            if removed_count > 0:
                if dry_run:
                    logger.info(
                        f"Found {removed_count} duplicate records that would be removed. "
                        "Run with --no-dry-run to actually remove them."
                    )
                else:
                    logger.info(f"Successfully removed {removed_count} duplicate records.")
            else:
                logger.info("No duplicate records found.")

            sys.exit(0)

        # Run validation
        report = validator.validate_all(start_date=start_date, end_date=end_date)

        # Output JSON if requested
        if args.output_json:
            print(json.dumps(report.to_dict(), indent=2))

        # Send notification if configured and issues found
        if args.send_notification:
            if report.has_critical_issues() or report.has_warnings():
                send_notification(report)
            else:
                logger.info("No issues found, skipping notification")

        # Determine exit code
        if report.has_critical_issues():
            logger.error("Validation completed with CRITICAL issues")
            sys.exit(2)
        elif report.has_warnings():
            logger.warning("Validation completed with warnings")
            sys.exit(1)
        else:
            logger.info("Validation completed successfully - no issues found")
            sys.exit(0)

    except Exception as e:
        logger.error(f"Validation failed: {e}")
        if args.verbose:
            import traceback

            traceback.print_exc()
        sys.exit(3)


if __name__ == "__main__":
    main()
