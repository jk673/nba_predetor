#!/usr/bin/env python3
"""
Incremental daily match results collection from StatPal API.

This script collects match results from the past 7 days (d-1 to d-7)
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
from datetime import datetime
from typing import Any, Dict, Optional, cast

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.statpal.client import StatPalClient
from src.utils.hashing import generate_deterministic_id, generate_game_id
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

    def _parse_match(self, match: Dict, _day_offset: str) -> Optional[Dict]:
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
        team_id = str(team_api_id) if team_api_id else team_name[:3].lower()

        if self.repo:
            existing = self.repo.get_team(team_id)
            if not existing:
                abbr = team_name[:3].upper()
                existing = self.repo.upsert_team(
                    {"team_id": team_id, "name": team_name, "abbreviation": abbr}
                )
            return cast(int, existing.id)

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
        if (
            existing.home_team_score != game_data["home_team_score"]
            or existing.away_team_score != game_data["away_team_score"]
            or existing.status != game_data["status"]
            or existing.is_completed is False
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

            # Normalize matches to list if single dict returned
            # Some APIs return a single object (dict) instead of list when there's only one match
            if isinstance(matches, dict):
                matches = [matches]

            day_stats["fetched"] = len(matches)
            self.stats.total_fetched += len(matches)

            logger.info(f"  Found {len(matches)} matches for {day_offset}")

            for match in matches:
                game_data = self._parse_match(match, day_offset)
                if not game_data:
                    continue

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
            logger.error(f"Error collecting {day_offset}: {e}")
            self.stats.errors += 1
            raise

        return day_stats

    def collect_all(self) -> CollectionStats:
        """
        Collect games for all configured day offsets (d-1 to d-N).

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


def fetch_expected_game_count(target_date) -> Optional[int]:
    """
    Fetch expected game count from StatPal API for a given date.

    AC2: expected_games가 None일 때 자동으로 API에서 예상 경기 수 조회

    Args:
        target_date: Date to fetch expected game count for

    Returns:
        Expected game count or None if lookup fails
    """
    from datetime import date

    try:
        client = StatPalClient()

        # Calculate day offset from today
        today = date.today()
        delta = (target_date - today).days

        # Map to day offset format (d-1, d-2, etc. for past; d1, d2, etc. for future)
        if delta < 0:
            day_offset = f"d{delta}"  # e.g., d-1 for yesterday
        elif delta > 0:
            day_offset = f"d{delta}"  # e.g., d1 for tomorrow
        else:
            day_offset = "d0"  # today (may not be supported, fallback to d-1)

        logger.info(
            f"Fetching expected game count from API for {target_date} (offset: {day_offset})"
        )

        response = client.get_daily_games(day_offset, use_cache=True)

        # Extract matches from response
        matches = response.get("scores", {}).get("tournament", {}).get("match", [])
        if not matches:
            matches = response.get("matches", [])

        # Normalize matches to list if single dict returned
        # Some APIs return a single object (dict) instead of list when there's only one match
        if isinstance(matches, dict):
            matches = [matches]

        expected_count = len(matches)
        logger.info(f"API reports {expected_count} games for {target_date}")

        return expected_count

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
                       If None, automatically fetched from StatPal API.

    Returns:
        Validation result dictionary
    """
    from datetime import date, timedelta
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
    logger.info(f"Days to collect: d-1 to d-{args.days}")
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
