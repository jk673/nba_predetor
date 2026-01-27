#!/usr/bin/env python3
"""
Incremental daily match results collection from nba_api.

This script collects match results from the past 7 days
and upserts them into the database. Only newly finished games are
inserted or updated.

Usage:
    python -m scripts.collect_daily [--days N] [--dry-run] [--notify-on-failure]
    python -m scripts.collect_daily --skip-validation  # Skip validation after collection

Note:
    Validation runs automatically by default after collection (AC5).
    Use --skip-validation to disable this behavior.

Schedule:
    Designed to run daily at 9 AM KST via GitHub Actions cron job.
"""

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.nba_api_client import NbaApiClient
from src.nba_api_client.team_mapper import get_team_mapper
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff
from src.validation.data_validator import run_validation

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
    day_stats: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert stats to dictionary for logging."""
        return {
            "total_fetched": self.total_fetched,
            "new_inserted": self.new_inserted,
            "updated": self.updated,
            "skipped_existing": self.skipped_existing,
            "skipped_not_finished": self.skipped_not_finished,
            "errors": self.errors,
            "day_stats": self.day_stats,
        }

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


def get_season_from_date(game_date: datetime) -> int:
    """Determine NBA season from game date."""
    if game_date.month >= 10:
        return game_date.year
    else:
        return game_date.year - 1


class DailyCollector:
    """Handles incremental daily collection of match results."""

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
            rate_limiter: Optional rate limiter for API calls
        """
        self.client = NbaApiClient()
        self.repo = DatabaseRepository() if not dry_run else None
        self.dry_run = dry_run
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")
        self.days = min(max(days, 1), 7)  # Clamp to 1-7
        self.rate_limiter = rate_limiter

        self.stats = CollectionStats()
        self._notification_sent = False  # Prevent duplicate notifications

        # Team ID mapping: NBA API ID -> internal DB ID
        self._team_mapper = get_team_mapper()
        self._nba_id_to_internal_id: dict[int, int] = {}

    def _resolve_internal_team_id(self, nba_team_id: int) -> int | None:
        """
        Map NBA API team ID to internal database team ID.

        Args:
            nba_team_id: NBA API team ID (e.g., 1610612738 for Boston)

        Returns:
            Internal database team ID (teams.id), or None if not found
        """
        # Check cache first
        if nba_team_id in self._nba_id_to_internal_id:
            return self._nba_id_to_internal_id[nba_team_id]

        try:
            # Convert NBA API ID to abbreviation
            abbr = self._team_mapper.nba_id_to_abbr(nba_team_id)

            # Look up internal team by abbreviation
            if self.repo:
                team = self.repo.get_team_by_abbreviation(abbr)
                if team:
                    self._nba_id_to_internal_id[nba_team_id] = team.id
                    return team.id

            logger.warning(f"Could not find internal team for NBA ID {nba_team_id} (abbr={abbr})")
            return None

        except ValueError as e:
            logger.warning(f"Unknown NBA team ID {nba_team_id}: {e}")
            return None

    def _get_dates_to_collect(self) -> list[date]:
        """Get the list of dates to process based on configured days."""
        today = date.today()
        return [today - timedelta(days=i) for i in range(1, self.days + 1)]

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
        if (
            existing.home_team_score != game_data["home_team_score"]
            or existing.away_team_score != game_data["away_team_score"]
            or existing.status != game_data["status"]
            or existing.is_completed is False
        ):
            return True, "update"

        return False, "skip_existing"

    def collect_day(self, target_date: date) -> dict[str, int]:
        """
        Collect games for a specific date.

        Args:
            target_date: Date to collect games for

        Returns:
            Stats dict with fetched, inserted, updated counts
        """
        day_stats = {"fetched": 0, "inserted": 0, "updated": 0, "skipped": 0}
        date_str = target_date.strftime("%Y-%m-%d")

        try:
            logger.info(f"Fetching games for {date_str}...")
            if self.rate_limiter:
                wait_time = self.rate_limiter.wait()
                if wait_time > 0:
                    logger.info(f"Rate limiter waited {wait_time:.1f}s")

            # Convert date to datetime for API call
            target_datetime = datetime.combine(target_date, datetime.min.time())

            games = retry_with_backoff(
                self.client.get_games_for_date,
                args=(target_datetime,),
                logger=logger,
            )

            day_stats["fetched"] = len(games)
            self.stats.total_fetched += len(games)

            logger.info(f"  Found {len(games)} games for {date_str}")

            for game_data in games:
                # Normalize status
                game_data["status"] = normalize_status(game_data.get("status"))
                game_data["is_completed"] = is_game_finished(game_data["status"])

                # Map NBA API team IDs to internal database IDs
                nba_home_id = game_data.get("home_team_id")
                nba_away_id = game_data.get("away_team_id")

                internal_home_id = self._resolve_internal_team_id(nba_home_id)
                internal_away_id = self._resolve_internal_team_id(nba_away_id)

                if internal_home_id is None or internal_away_id is None:
                    logger.warning(
                        f"Skipping game {game_data['game_id']}: "
                        f"could not map team IDs (home={nba_home_id}, away={nba_away_id})"
                    )
                    self.stats.errors += 1
                    continue

                # Replace NBA API IDs with internal database IDs
                game_data["home_team_id"] = internal_home_id
                game_data["away_team_id"] = internal_away_id

                _should_upsert, action = self._should_upsert(game_data)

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
            logger.error(f"Error collecting {date_str}: {e}")
            self.stats.errors += 1
            raise

        return day_stats

    def collect_all(self) -> CollectionStats:
        """
        Collect games for all configured days.

        Returns:
            CollectionStats with summary of the run
        """
        dates = self._get_dates_to_collect()
        logger.info(f"Starting daily collection for {len(dates)} days")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        for target_date in dates:
            date_str = target_date.strftime("%Y-%m-%d")
            try:
                day_stats = self.collect_day(target_date)
                self.stats.day_stats[date_str] = day_stats
            except Exception as e:
                logger.error(f"Failed to collect {date_str}: {e}")
                self.stats.day_stats[date_str] = {"error": str(e)}
                # Continue with other days even if one fails

        self.stats.log_summary()
        return self.stats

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


def fetch_expected_game_count(target_date: date) -> Optional[int]:
    """
    Fetch expected game count from nba_api for a given date.

    AC2: expected_games가 None일 때 자동으로 API에서 예상 경기 수 조회

    Args:
        target_date: Date to fetch expected game count for

    Returns:
        Expected game count or None if lookup fails
    """
    try:
        client = NbaApiClient()
        target_datetime = datetime.combine(target_date, datetime.min.time())
        count = client.get_expected_game_count(target_datetime)
        return count
    except Exception as e:
        logger.warning(f"Failed to fetch expected game count from API: {e}")
        return None


def run_post_collection_validation(
    dry_run: bool = False,
    expected_games: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Run validation after data collection.

    This integrates the validation process with the daily collection workflow.
    AC5: 검증 프로세스가 일별 수집 프로세스와 연동되어 자동 실행되어야 한다
    AC2: expected_games가 None이면 API에서 자동으로 조회

    Args:
        dry_run: If True, don't send alerts
        expected_games: Optional expected game count for yesterday.
                       If None, automatically fetched from nba_api.

    Returns:
        Validation result dictionary
    """
    from pathlib import Path

    logger.info("=" * 60)
    logger.info("RUNNING POST-COLLECTION VALIDATION")
    logger.info("=" * 60)

    yesterday = date.today() - timedelta(days=1)

    # AC2: Auto-lookup expected games if not provided
    if expected_games is None:
        logger.info("expected_games not provided, fetching from API...")
        expected_games = fetch_expected_game_count(yesterday)
        if expected_games is not None:
            logger.info(f"Using API-fetched expected_games: {expected_games}")
        else:
            logger.warning(
                "Could not fetch expected_games from API, game count check will be skipped"
            )

    try:
        result = run_validation(
            target_date=yesterday,
            expected_games=expected_games,
            config_path=Path("configs/validation.yaml"),
            dry_run=dry_run,
        )

        if result.get("success"):
            logger.info(f"Validation completed: status={result.get('overall_status')}")
            if result.get("alerts", 0) > 0:
                logger.warning(f"Validation detected {result['alerts']} anomalies")
        else:
            logger.error(f"Validation failed: {result.get('error')}")

        return result

    except Exception as e:
        logger.error(f"Post-collection validation error: {e}")
        return {"success": False, "error": str(e)}


def main():
    """Main entry point for daily collection script."""
    parser = argparse.ArgumentParser(description="Collect daily NBA match results from nba_api")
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
        help="Skip validation checks after collection (validation runs by default)",
    )
    parser.add_argument(
        "--expected-games",
        type=int,
        help="Expected number of games for validation (optional)",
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
    logger.info(f"Days to collect: {args.days}")
    logger.info("=" * 60)

    collector = DailyCollector(
        dry_run=args.dry_run,
        days=args.days,
    )

    try:
        stats = collector.collect_all()

        if stats.errors > 0:
            logger.warning(f"Collection completed with {stats.errors} errors")
            if args.notify_on_failure:
                collector.send_failure_notification(
                    f"Collection completed with {stats.errors} errors"
                )
            sys.exit(1)

        logger.info("Collection completed successfully")

        # AC5: Run validation after collection by default (자동 실행)
        # Use --skip-validation to disable
        if not args.skip_validation:
            validation_result = run_post_collection_validation(
                dry_run=args.dry_run,
                expected_games=args.expected_games,
            )

            if not validation_result.get("success"):
                logger.error("Post-collection validation failed")
                if args.notify_on_failure:
                    collector.send_failure_notification(
                        f"Validation failed: {validation_result.get('error', 'Unknown error')}"
                    )
                sys.exit(1)

            # AC4: threshold 기반 alerting - threshold를 초과한 alert가 있을 때만 실패 처리
            # validation_result["alerts"]는 threshold를 초과한 alert만 포함
            # (NotificationService.check_and_notify에서 threshold 비교 후 생성)
            alerts_count = validation_result.get("alerts", 0)
            overall_status = validation_result.get("overall_status", "pass")

            if alerts_count > 0:
                # Threshold를 초과한 alert가 있으므로 실패 처리
                logger.warning(
                    f"Validation completed with {alerts_count} threshold-exceeded alerts "
                    f"(overall_status: {overall_status})"
                )
                if args.notify_on_failure:
                    checks = validation_result.get("checks", {})
                    collector.send_failure_notification(
                        f"Validation failed: {checks.get('failed', 0)} checks failed, "
                        f"{alerts_count} alerts triggered (threshold exceeded)"
                    )
                sys.exit(1)
            elif overall_status == "fail":
                # overall_status는 fail이지만 threshold를 초과한 alert는 없음
                # (e.g., 설정에서 높은 threshold를 사용하는 경우)
                # 이 경우는 warning만 남기고 성공으로 처리 (AC4: threshold-based alerting)
                logger.warning(
                    f"Validation status is '{overall_status}' but no alerts exceeded threshold. "
                    "Treating as success per AC4 threshold-based alerting policy."
                )

        sys.exit(0)

    except Exception as e:
        logger.error(f"Collection failed: {e}")
        if args.notify_on_failure:
            collector.send_failure_notification(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
