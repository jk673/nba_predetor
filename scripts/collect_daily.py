#!/usr/bin/env python3
"""
Incremental daily match results collection from StatPal API.

This script collects match results from the past 7 days (d-1 to d-7)
and upserts them into the database. Only newly finished games are
inserted or updated.

Usage:
    python -m scripts.collect_daily [--days N] [--dry-run] [--notify-on-failure]

Schedule:
    Designed to run daily at 9 AM KST via GitHub Actions cron job.
"""

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.statpal.client import StatPalClient
from src.utils.hashing import generate_deterministic_id, generate_game_id
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


# Status values that indicate a completed game
COMPLETED_STATUSES = frozenset(
    {
        "Finished",
        "FT",
        "Final",
        "Ended",
        "After Over Time",
        "AOT",
        "After OT",
        "OT",
    }
)


@dataclass
class CollectionStats:
    """Statistics for a collection run."""

    total_fetched: int = 0
    new_inserted: int = 0
    updated: int = 0
    skipped_existing: int = 0
    skipped_not_finished: int = 0
    errors: int = 0
    day_stats: dict[str, dict[str, int]] = field(default_factory=dict)
    validation_report: Any = None  # Optional ValidationReport from post-collection validation

    def to_dict(self) -> dict[str, Any]:
        """Convert stats to dictionary for logging."""
        result = {
            "total_fetched": self.total_fetched,
            "new_inserted": self.new_inserted,
            "updated": self.updated,
            "skipped_existing": self.skipped_existing,
            "skipped_not_finished": self.skipped_not_finished,
            "errors": self.errors,
            "day_stats": self.day_stats,
        }
        if self.validation_report is not None:
            result["validation"] = self.validation_report.to_dict()
        return result

    def log_summary(self) -> None:
        """Log a structured summary of collection stats."""
        logger.info("=" * 60)
        logger.info("COLLECTION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Total games fetched:     {self.total_fetched}")
        logger.info(f"New games inserted:      {self.new_inserted}")
        logger.info(f"Games updated:           {self.updated}")
        logger.info(f"Skipped (existing):      {self.skipped_existing}")
        logger.info(f"Skipped (not finished):  {self.skipped_not_finished}")
        logger.info(f"Errors:                  {self.errors}")
        logger.info("-" * 60)
        logger.info("Per-day breakdown:")
        for day, stats in sorted(self.day_stats.items()):
            logger.info(
                f"  {day}: fetched={stats.get('fetched', 0)}, "
                f"inserted={stats.get('inserted', 0)}, "
                f"updated={stats.get('updated', 0)}"
            )
        logger.info("=" * 60)

        # Structured JSON log for machine parsing
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


def normalize_status(raw_status: str | None) -> str:
    """Normalize game status to standard values."""
    if not raw_status:
        return "Unknown"

    # Direct match
    if raw_status in COMPLETED_STATUSES:
        return (
            "Finished"
            if raw_status not in {"After Over Time", "AOT", "After OT", "OT"}
            else "After Over Time"
        )

    # Case-insensitive check
    raw_lower = raw_status.lower()
    if "overtime" in raw_lower or raw_lower == "ot":
        return "After Over Time"
    if any(x in raw_lower for x in ["finish", "final", "ended", "ft"]):
        return "Finished"

    return raw_status


def is_game_finished(status: str) -> bool:
    """Check if a game status indicates completion."""
    normalized = normalize_status(status)
    return normalized in ("Finished", "After Over Time")


def parse_score(score_value: str | None) -> int | None:
    """Parse score from API response."""
    if score_value is None or score_value == "" or score_value == "-":
        return None
    try:
        return int(score_value)
    except (ValueError, TypeError):
        return None


def get_season_from_date(game_date: datetime) -> int:
    """Determine NBA season from game date."""
    if game_date.month >= 10:
        return game_date.year
    else:
        return game_date.year - 1


class DailyCollector:
    """Handles incremental daily collection of match results."""

    # Day offset range for collection
    DAY_OFFSETS = ["d-1", "d-2", "d-3", "d-4", "d-5", "d-6", "d-7"]

    def __init__(
        self,
        dry_run: bool = False,
        notify_webhook: str | None = None,
        days: int = 7,
        rate_limiter: RateLimiter | None = None,
    ):
        """
        Initialize the daily collector.

        Args:
            dry_run: If True, don't write to database
            notify_webhook: Webhook URL for failure notifications
            days: Number of days to look back (1-7, default 7)
        """
        self.client = StatPalClient()
        self.repo = DatabaseRepository() if not dry_run else None
        self.dry_run = dry_run
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")
        self.days = min(max(days, 1), 7)  # Clamp to 1-7
        self.rate_limiter = rate_limiter

        self.stats = CollectionStats()
        self._notification_sent = False  # Prevent duplicate notifications

    def _get_day_offsets(self) -> list[str]:
        """Get the list of day offsets to process based on configured days."""
        return [f"d-{i}" for i in range(1, self.days + 1)]

    def _parse_match(self, match: dict, day_offset: str) -> dict | None:
        """
        Parse a match from API response into game record format.

        Args:
            match: Raw match data from API
            day_offset: The day offset this match was fetched from

        Returns:
            Parsed game data dict or None if invalid
        """
        try:
            home = match.get("home", {})
            away = match.get("away", {})

            home_name = home.get("name")
            away_name = away.get("name")

            if not home_name or not away_name:
                logger.warning(f"Missing team names in match: {match.get('match_id', 'unknown')}")
                return None

            # Parse date
            date_str = match.get("date", "")
            time_str = match.get("time", "00:00")

            try:
                for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"]:
                    try:
                        game_date = datetime.strptime(f"{date_str} {time_str}", f"{fmt} %H:%M")
                        break
                    except ValueError:
                        continue
                else:
                    game_date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError as e:
                logger.warning(f"Failed to parse date {date_str}: {e}")
                return None

            # Generate deterministic game_id from match_id or create from date+teams
            match_id = match.get("match_id") or match.get("id")
            game_id = generate_game_id(
                date_str=date_str,
                home_team=home_name,
                away_team=away_name,
                match_id=match_id,
            )

            # Parse status
            raw_status = match.get("status", "")
            status = normalize_status(raw_status)

            # Parse scores
            home_score = parse_score(home.get("totalscore"))
            away_score = parse_score(away.get("totalscore"))

            # Get team IDs
            home_team_id = self._ensure_team_exists(home_name, home.get("id"))
            away_team_id = self._ensure_team_exists(away_name, away.get("id"))

            return {
                "game_id": game_id,
                "home_team_id": home_team_id,
                "away_team_id": away_team_id,
                "game_date": game_date.date(),
                "season": get_season_from_date(game_date),
                "home_team_score": home_score,
                "away_team_score": away_score,
                "status": status,
                "is_completed": is_game_finished(status),
                "venue": match.get("venue") or match.get("stadium"),
            }

        except Exception as e:
            logger.error(f"Error parsing match: {e}")
            self.stats.errors += 1
            return None

    def _ensure_team_exists(self, team_name: str, team_api_id: str | None = None) -> int:
        """Ensure team exists in database and return its ID."""
        if self.repo:
            return self.repo.get_or_create_team(name=team_name, api_id=team_api_id).id

        # Fallback for dry-run mode: use deterministic hash
        return generate_deterministic_id(team_name, max_value=1_000_000)

    def _should_upsert(self, game_data: dict) -> tuple[bool, str]:
        """
        Determine if a game should be upserted.

        Returns:
            Tuple of (should_upsert, action) where action is "insert", "update", or "skip"
        """
        if not is_game_finished(game_data["status"]):
            return False, "skip_not_finished"

        if self.dry_run or not self.repo:
            return True, "insert"  # Assume insert in dry-run

        existing = self.repo.get_game(game_data["game_id"])

        if existing is None:
            return True, "insert"

        # Check if we need to update (scores changed or status changed)
        # Use legacy field names from parsed data, compare with ORM hybrid properties
        home_score = game_data.get("home_team_score") or game_data.get("home_score")
        away_score = game_data.get("away_team_score") or game_data.get("away_score")
        if (
            existing.home_score != home_score
            or existing.away_score != away_score
            or existing.status != game_data["status"]
        ):
            return True, "update"

        return False, "skip_existing"

    def collect_day(self, day_offset: str) -> dict[str, int]:
        """
        Collect games for a specific day offset.

        Args:
            day_offset: Day offset token (e.g., "d-1")

        Returns:
            Stats dict with fetched, inserted, updated counts
        """
        day_stats = {"fetched": 0, "inserted": 0, "updated": 0, "skipped": 0}

        try:
            logger.info(f"Fetching games for {day_offset}...")
            if self.rate_limiter:
                wait_time = self.rate_limiter.wait()
                if wait_time > 0:
                    logger.info(f"Rate limiter waited {wait_time:.1f}s")

            response = retry_with_backoff(
                self.client.get_daily_games,
                args=(day_offset,),
                kwargs={"use_cache": False},
                logger=logger,
            )

            # Extract matches
            matches = response.get("scores", {}).get("tournament", {}).get("match", [])
            if not matches:
                matches = response.get("matches", [])

            day_stats["fetched"] = len(matches)
            self.stats.total_fetched += len(matches)

            logger.info(f"  Found {len(matches)} matches for {day_offset}")

            for match in matches:
                game_data = self._parse_match(match, day_offset)
                if not game_data:
                    continue

                should_upsert, action = self._should_upsert(game_data)

                if action == "skip_not_finished":
                    self.stats.skipped_not_finished += 1
                    day_stats["skipped"] += 1
                    continue

                if action == "skip_existing":
                    self.stats.skipped_existing += 1
                    day_stats["skipped"] += 1
                    continue

                if not self.dry_run and self.repo:
                    try:
                        retry_with_backoff(
                            self.repo.upsert_game,
                            args=(game_data,),
                            logger=logger,
                        )
                    except Exception as e:
                        logger.error(f"Failed to upsert game {game_data['game_id']}: {e}")
                        self.stats.errors += 1
                        continue

                if action == "insert":
                    self.stats.new_inserted += 1
                    day_stats["inserted"] += 1
                    logger.debug(f"  INSERT: game_id={game_data['game_id']}")
                elif action == "update":
                    self.stats.updated += 1
                    day_stats["updated"] += 1
                    logger.debug(f"  UPDATE: game_id={game_data['game_id']}")

        except Exception as e:
            logger.error(f"Error collecting {day_offset}: {e}")
            self.stats.errors += 1
            raise

        return day_stats

    def collect_all(self, run_validation: bool = True) -> CollectionStats:
        """
        Collect games for all configured day offsets (d-1 to d-N).

        Args:
            run_validation: If True, run post-collection validation (default: True)

        Returns:
            CollectionStats with summary of the run
        """
        day_offsets = self._get_day_offsets()
        logger.info(f"Starting daily collection for {len(day_offsets)} days: {day_offsets}")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        for day_offset in day_offsets:
            try:
                day_stats = self.collect_day(day_offset)
                self.stats.day_stats[day_offset] = day_stats
            except Exception as e:
                logger.error(f"Failed to collect {day_offset}: {e}")
                self.stats.day_stats[day_offset] = {"error": str(e)}
                # Continue with other days even if one fails

        self.stats.log_summary()

        # Run post-collection validation
        if run_validation and not self.dry_run:
            validation_report = self._run_validation()
            self.stats.validation_report = validation_report

            if validation_report.has_critical_issues():
                logger.error("Critical data validation issues found!")
                # Automatically send notification on critical issues
                if self.notify_webhook:
                    self.send_validation_notification(validation_report)
            elif validation_report.has_warnings():
                logger.warning("Data validation warnings found")
                # Automatically send notification on warnings
                if self.notify_webhook:
                    self.send_validation_notification(validation_report)
            else:
                logger.info("✅ All validation checks passed")

        return self.stats

    def _run_validation(self):
        """
        Run post-collection validation checks.

        Uses validate_post_collection to calculate expected game counts
        based on collection stats for more accurate completeness validation.

        Returns:
            ValidationReport with validation results
        """
        from src.db.validation import DataValidator

        logger.info("Running post-collection validation...")

        validator = DataValidator(repo=self.repo)

        # Use validate_post_collection which calculates expected game counts
        # based on collection stats
        return validator.validate_post_collection(collection_stats=self.stats)

    def send_failure_notification(self, error_message: str) -> bool:
        """
        Send failure notification via webhook (once only).

        Args:
            error_message: Error message to include

        Returns:
            True if notification was sent, False otherwise
        """
        # Prevent duplicate notifications
        if self._notification_sent:
            logger.info("Notification already sent, skipping duplicate")
            return False

        if not self.notify_webhook:
            logger.warning("No webhook URL configured for notifications")
            return False

        try:
            payload = {
                "text": f":warning: *NBA Daily Collection Failed*\n"
                f"```\n{error_message}\n```\n"
                f"Stats: {json.dumps(self.stats.to_dict(), indent=2)}",
            }

            response = requests.post(
                self.notify_webhook,
                json=payload,
                timeout=10,
            )
            response.raise_for_status()

            self._notification_sent = True
            logger.info("Failure notification sent successfully")
            return True

        except Exception as e:
            logger.error(f"Failed to send notification: {e}")
            return False

    def send_validation_notification(self, report) -> bool:
        """
        Send validation notification via webhook.

        Args:
            report: ValidationReport object with validation results

        Returns:
            True if notification was sent, False otherwise
        """
        if self._notification_sent:
            logger.info("Notification already sent, skipping duplicate")
            return False

        if not self.notify_webhook:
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
                    f"Collection Date: {datetime.now().date()}\n"
                    f"\n"
                    f"*Summary:*\n"
                    f"• Total games collected: {self.stats.new_inserted + self.stats.updated}\n"
                    f"• Duplicates found: {report.duplicate_count}\n"
                    f"• Missing games: {report.missing_count}\n"
                    f"• Data issues: {report.issue_count}\n"
                    f"\n"
                    f"*Details:*\n"
                    f"```\n{report.to_detailed_string()}\n```"
                ),
            }

            response = requests.post(
                self.notify_webhook,
                json=payload,
                timeout=10,
            )
            response.raise_for_status()

            self._notification_sent = True
            logger.info("Validation notification sent successfully")
            return True

        except Exception as e:
            logger.error(f"Failed to send validation notification: {e}")
            return False


def main():
    """Main entry point for daily collection script."""
    parser = argparse.ArgumentParser(description="Collect daily NBA match results from StatPal API")
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="Number of days to look back (1-7, default: 7)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without making database changes",
    )
    parser.add_argument(
        "--notify-on-failure",
        action="store_true",
        help="Send notification on failure",
    )
    parser.add_argument(
        "--skip-validation",
        action="store_true",
        help="Skip post-collection validation",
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

    logger.info("=" * 60)
    logger.info("NBA DAILY MATCH COLLECTION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Days to collect: d-1 to d-{args.days}")
    logger.info("=" * 60)

    collector = DailyCollector(
        dry_run=args.dry_run,
        days=args.days,
    )

    try:
        stats = collector.collect_all(run_validation=not args.skip_validation)

        # Check for collection errors
        if stats.errors > 0:
            logger.warning(f"Collection completed with {stats.errors} errors")
            if args.notify_on_failure:
                collector.send_failure_notification(
                    f"Collection completed with {stats.errors} errors"
                )
            sys.exit(1)

        # Check for validation issues
        if stats.validation_report is not None:
            if stats.validation_report.has_critical_issues():
                logger.error("Validation found critical issues")
                if args.notify_on_failure:
                    collector.send_validation_notification(stats.validation_report)
                sys.exit(1)
            elif stats.validation_report.has_warnings() and args.notify_on_failure:
                # Send warning notifications but don't fail
                collector.send_validation_notification(stats.validation_report)

        logger.info("Collection completed successfully")
        sys.exit(0)

    except Exception as e:
        logger.error(f"Collection failed: {e}")
        if args.notify_on_failure:
            collector.send_failure_notification(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
