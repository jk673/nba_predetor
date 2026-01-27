#!/usr/bin/env python3
"""
Team standings and performance collection from nba_api.

This script collects current NBA team standings including:
- Overall and conference rankings
- Win/loss records (total, home, away)
- Conference and division info
- Form indicators (last_10, streak)

Acceptance Criteria:
- [T1] 30 teams' standings stored in standings table
- [T2] Conference (East/West) and division info stored
- [T3] last_10 and streak form indicators stored
- [T4] standings table DDL with proper constraints
- [T5] Safe parsing with validation for missing/abnormal values
- [T6] Daily upsert without duplicate inserts

Usage:
    python -m scripts.collect_standings [--dry-run] [--notify-on-failure]

Schedule:
    Designed to run daily once via GitHub Actions cron job.
"""

import argparse
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.nba_api_client import NbaApiClient
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


# Expected number of NBA teams
EXPECTED_TEAM_COUNT = 30

# Valid conferences
VALID_CONFERENCES = frozenset({"East", "West", "Eastern", "Western"})

# Conference normalization mapping
CONFERENCE_MAP = {
    "East": "East",
    "Eastern": "East",
    "West": "West",
    "Western": "West",
}

# Valid divisions by conference
VALID_DIVISIONS = {
    "East": frozenset({"Atlantic", "Central", "Southeast"}),
    "West": frozenset({"Northwest", "Pacific", "Southwest"}),
}


@dataclass
class CollectionStats:
    """Statistics for a standings collection run."""

    teams_fetched: int = 0
    teams_inserted: int = 0
    teams_updated: int = 0
    teams_skipped: int = 0
    validation_errors: int = 0
    errors: int = 0
    error_details: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert stats to dictionary for logging."""
        return {
            "teams_fetched": self.teams_fetched,
            "teams_inserted": self.teams_inserted,
            "teams_updated": self.teams_updated,
            "teams_skipped": self.teams_skipped,
            "validation_errors": self.validation_errors,
            "errors": self.errors,
            "error_details": self.error_details[:10],  # Limit to first 10 errors
        }

    def log_summary(self) -> None:
        """Log a structured summary of collection stats."""
        logger.info("=" * 60)
        logger.info("STANDINGS COLLECTION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Teams fetched:           {self.teams_fetched}")
        logger.info(f"Teams inserted:          {self.teams_inserted}")
        logger.info(f"Teams updated:           {self.teams_updated}")
        logger.info(f"Teams skipped:           {self.teams_skipped}")
        logger.info(f"Validation errors:       {self.validation_errors}")
        logger.info(f"Errors:                  {self.errors}")
        if self.error_details:
            logger.info("-" * 60)
            logger.info("Error details:")
            for error in self.error_details[:5]:
                logger.info(f"  - {error}")
        logger.info("=" * 60)

        # Structured JSON log for machine parsing
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


def normalize_conference(raw_conference: str | None) -> str | None:
    """Normalize conference name to 'East' or 'West'."""
    if not raw_conference:
        return None

    # Try direct lookup
    normalized = CONFERENCE_MAP.get(raw_conference)
    if normalized:
        return normalized

    # Try case-insensitive lookup
    raw_lower = raw_conference.lower()
    if "east" in raw_lower:
        return "East"
    if "west" in raw_lower:
        return "West"

    return None


def parse_record(record_str: str | None) -> tuple[int, int]:
    """
    Parse a record string like '15-10' into wins and losses.

    Returns (0, 0) if parsing fails.
    """
    if not record_str:
        return 0, 0

    # Try various formats
    patterns = [
        r"(\d+)-(\d+)",  # "15-10"
        r"(\d+)W-(\d+)L",  # "15W-10L"
    ]

    for pattern in patterns:
        match = re.match(pattern, str(record_str).strip())
        if match:
            return int(match.group(1)), int(match.group(2))

    return 0, 0


def parse_streak(streak_str: str | None) -> tuple[str | None, int]:
    """
    Parse streak string like 'W5' or 'L3' into type and length.

    Returns (None, 0) if parsing fails.
    """
    if not streak_str:
        return None, 0

    # Common patterns: "W5", "L3", "Won 5", "Lost 3"
    patterns = [
        r"^([WL])(\d+)$",  # "W5" or "L3"
        r"^Won (\d+)$",  # "Won 5"
        r"^Lost (\d+)$",  # "Lost 3"
    ]

    streak_str = str(streak_str).strip()

    match = re.match(patterns[0], streak_str)
    if match:
        return match.group(1), int(match.group(2))

    match = re.match(patterns[1], streak_str, re.IGNORECASE)
    if match:
        return "W", int(match.group(1))

    match = re.match(patterns[2], streak_str, re.IGNORECASE)
    if match:
        return "L", int(match.group(1))

    return None, 0


def parse_games_behind(gb_str: str | None) -> float | None:
    """Parse games behind value."""
    if not gb_str:
        return None

    gb_str = str(gb_str).strip()

    # Handle "-" or "0" as 0.0 (conference leader)
    if gb_str in ("-", "0", "0.0", "--"):
        return 0.0

    try:
        return float(gb_str)
    except (ValueError, TypeError):
        return None


def get_current_season() -> int:
    """Determine the current NBA season year."""
    today = date.today()
    # NBA season starts in October
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


def generate_mock_standings() -> list[dict[str, Any]]:
    """Generate mock standings data for testing without API access."""
    teams_data = [
        # Eastern Conference
        ("Boston Celtics", "bos", "East", "Atlantic"),
        ("New York Knicks", "nyk", "East", "Atlantic"),
        ("Philadelphia 76ers", "phi", "East", "Atlantic"),
        ("Brooklyn Nets", "bkn", "East", "Atlantic"),
        ("Toronto Raptors", "tor", "East", "Atlantic"),
        ("Cleveland Cavaliers", "cle", "East", "Central"),
        ("Milwaukee Bucks", "mil", "East", "Central"),
        ("Indiana Pacers", "ind", "East", "Central"),
        ("Detroit Pistons", "det", "East", "Central"),
        ("Chicago Bulls", "chi", "East", "Central"),
        ("Miami Heat", "mia", "East", "Southeast"),
        ("Orlando Magic", "orl", "East", "Southeast"),
        ("Atlanta Hawks", "atl", "East", "Southeast"),
        ("Charlotte Hornets", "cha", "East", "Southeast"),
        ("Washington Wizards", "wsh", "East", "Southeast"),
        # Western Conference
        ("Oklahoma City Thunder", "okc", "West", "Northwest"),
        ("Denver Nuggets", "den", "West", "Northwest"),
        ("Minnesota Timberwolves", "min", "West", "Northwest"),
        ("Utah Jazz", "uta", "West", "Northwest"),
        ("Portland Trail Blazers", "por", "West", "Northwest"),
        ("Golden State Warriors", "gsw", "West", "Pacific"),
        ("Los Angeles Lakers", "lal", "West", "Pacific"),
        ("Los Angeles Clippers", "lac", "West", "Pacific"),
        ("Phoenix Suns", "phx", "West", "Pacific"),
        ("Sacramento Kings", "sac", "West", "Pacific"),
        ("Houston Rockets", "hou", "West", "Southwest"),
        ("Dallas Mavericks", "dal", "West", "Southwest"),
        ("Memphis Grizzlies", "mem", "West", "Southwest"),
        ("New Orleans Pelicans", "nop", "West", "Southwest"),
        ("San Antonio Spurs", "sas", "West", "Southwest"),
    ]

    standings = []
    for i, (name, abbr, conf, div) in enumerate(teams_data):
        wins = max(1, 30 - i)
        losses = max(1, 10 + i)
        standings.append(
            {
                "team_abbr": abbr,
                "conference": conf,
                "division": div,
                "wins": wins,
                "losses": losses,
                "win_pct": round(wins / (wins + losses), 3),
                "home_wins": wins // 2 + 2,
                "home_losses": losses // 2,
                "away_wins": wins // 2 - 2,
                "away_losses": losses // 2,
                "last_10_wins": min(7, 10 - i // 3),
                "last_10_losses": max(3, i // 3),
                "streak_type": "W" if i % 3 == 0 else "L",
                "streak_length": 3 if i % 3 == 0 else 2,
                "games_behind": 0.0 if i == 0 else i * 0.5,
                "rank_conference": (i % 15) + 1,
                "rank_overall": i + 1,
                "season": get_current_season(),
            }
        )

    return standings


class StandingsCollector:
    """Handles collection of NBA team standings."""

    def __init__(
        self,
        dry_run: bool = False,
        notify_webhook: str | None = None,
        use_mock: bool = False,
        rate_limiter: RateLimiter | None = None,
    ):
        """
        Initialize the standings collector.

        Args:
            dry_run: If True, don't write to database
            notify_webhook: Webhook URL for failure notifications
            use_mock: If True, use mock data instead of API (for testing)
            rate_limiter: Optional rate limiter for API calls
        """
        self.client = NbaApiClient(rate_limit_seconds=0.6)
        self.repo = DatabaseRepository() if not dry_run else None
        self.dry_run = dry_run
        self.use_mock = use_mock
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")
        self.rate_limiter = rate_limiter

        self.stats = CollectionStats()
        self._notification_sent = False  # Prevent duplicate notifications

        # Snapshot date is always today's date
        self.snapshot_date = date.today()
        self.season = get_current_season()

        # Cache for team abbreviation -> internal id mapping
        self._team_id_cache: dict[str, int] = {}

    def _resolve_team_id(self, abbreviation: str) -> int | None:
        """
        Resolve team abbreviation to internal database team ID.

        Args:
            abbreviation: Team abbreviation (e.g., 'bos', 'lal')

        Returns:
            Internal team ID (teams.id) or None if not found
        """
        abbr_lower = abbreviation.lower().strip()

        # Check cache first
        if abbr_lower in self._team_id_cache:
            return self._team_id_cache[abbr_lower]

        # Look up in database
        if self.repo:
            team = self.repo.get_team_by_abbreviation(abbr_lower)
            if team:
                self._team_id_cache[abbr_lower] = team.id
                return team.id

        return None

    def _validate_team_data(self, team_data: dict) -> list[str]:
        """
        Validate team standing data.

        Returns list of validation error messages (empty if valid).
        """
        errors = []

        # Required fields
        required_fields = ["team_id", "season", "date", "wins", "losses"]
        for field_name in required_fields:
            if field_name not in team_data or team_data[field_name] is None:
                errors.append(f"Missing required field: {field_name}")

        # Numeric validations
        wins = team_data.get("wins", 0)
        losses = team_data.get("losses", 0)
        if wins < 0 or losses < 0:
            errors.append(f"Invalid record: {wins}-{losses}")

        # Conference validation (must be East or West if provided)
        conference = team_data.get("conference")
        if conference is None:
            errors.append("Missing or invalid conference")
        elif conference not in ("East", "West"):
            errors.append(f"Invalid conference: {conference}")

        return errors

    def _process_standings(self, standings: list[dict]) -> list[dict]:
        """
        Process standings data from nba_api into database format.

        Args:
            standings: List of standings dicts from NbaApiClient.get_standings()

        Returns:
            List of dicts ready for database upsert
        """
        results = []

        for rank, standing in enumerate(standings, start=1):
            # Get team abbreviation and resolve to internal team ID
            team_abbr = standing.get("team_abbr", "")
            internal_team_id = self._resolve_team_id(team_abbr)

            if internal_team_id is None:
                logger.warning(f"Could not resolve internal team ID for abbr={team_abbr}")
                self.stats.validation_errors += 1
                continue

            # Normalize conference
            conference = standing.get("conference", "")
            if conference not in ("East", "West"):
                conference = normalize_conference(conference)

            results.append({
                "team_id": internal_team_id,
                "season": standing.get("season", self.season),
                "date": self.snapshot_date,
                "snapshot_date": self.snapshot_date,
                "rank_overall": standing.get("rank_overall", rank),
                "rank_conference": standing.get("rank_conference"),
                "conference": conference,
                "division": standing.get("division"),
                "wins": standing.get("wins", 0),
                "losses": standing.get("losses", 0),
                "win_pct": standing.get("win_pct", 0.0),
                "games_behind": standing.get("games_behind"),
                "home_record": standing.get("home_record"),
                "away_record": standing.get("away_record"),
                "home_wins": standing.get("home_wins", 0),
                "home_losses": standing.get("home_losses", 0),
                "away_wins": standing.get("away_wins", 0),
                "away_losses": standing.get("away_losses", 0),
                "conference_record": None,  # Not provided by nba_api
                "division_record": None,  # Not provided by nba_api
                "streak": standing.get("streak"),
                "streak_type": standing.get("streak_type"),
                "streak_length": standing.get("streak_length", 0),
                "last_10_wins": standing.get("last_10_wins", 0),
                "last_10_losses": standing.get("last_10_losses", 0),
            })

        return results

    def _should_upsert(self, standing_data: dict) -> tuple[bool, str]:
        """
        Determine if a standing should be upserted.

        Returns:
            Tuple of (should_upsert, action) where action is "insert", "update", or "skip"
        """
        if self.dry_run or not self.repo:
            return True, "insert"  # Assume insert in dry-run

        existing = self.repo.get_team_standing(
            team_id=standing_data["team_id"],
            season=standing_data["season"],
            snapshot_date=standing_data["date"],
        )

        if existing is None:
            return True, "insert"

        # Check if data has changed
        fields_to_check = [
            "wins",
            "losses",
            "win_pct",
            "games_behind",
            "home_record",
            "away_record",
            "home_wins",
            "home_losses",
            "away_wins",
            "away_losses",
            "conference_record",
            "division_record",
            "streak",
            "streak_type",
            "streak_length",
            "last_10_wins",
            "last_10_losses",
            "rank_overall",
            "rank_conference",
            "conference",
            "division",
        ]

        for field_name in fields_to_check:
            if getattr(existing, field_name, None) != standing_data.get(field_name):
                return True, "update"

        return False, "skip"

    def collect(self) -> CollectionStats:
        """
        Collect and store current NBA standings.

        Returns:
            CollectionStats with summary of the run
        """
        logger.info(f"Starting standings collection for season {self.season}")
        logger.info(f"Snapshot date: {self.snapshot_date}")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        if self.use_mock:
            logger.info("[MOCK MODE] Using mock data instead of API")

        try:
            # Fetch standings from API or use mock data
            if self.use_mock:
                logger.info("Generating mock standings data...")
                standings = generate_mock_standings()
            else:
                logger.info("Fetching standings from nba_api...")
                standings = retry_with_backoff(
                    self.client.get_standings,
                    kwargs={"season": self.season},
                    logger=logger,
                )

            self.stats.teams_fetched = len(standings)
            logger.info(f"Found {len(standings)} teams")

            # Validate team count
            if len(standings) != EXPECTED_TEAM_COUNT:
                logger.warning(
                    f"Team count mismatch: expected {EXPECTED_TEAM_COUNT}, got {len(standings)}"
                )
                if len(standings) == 0:
                    raise ValueError("No teams found in API response")

            # Process standings into database format
            processed_standings = self._process_standings(standings)

            # Upsert each standing
            for standing_data in processed_standings:
                # Validate (T5)
                validation_errors = self._validate_team_data(standing_data)
                if validation_errors:
                    for error in validation_errors:
                        logger.warning(
                            f"Validation error for team {standing_data.get('team_id')}: {error}"
                        )
                        self.stats.error_details.append(error)
                    self.stats.validation_errors += 1
                    continue

                # Determine action
                should_upsert, action = self._should_upsert(standing_data)

                if not should_upsert:
                    self.stats.teams_skipped += 1
                    continue

                # Perform upsert (T6)
                if not self.dry_run and self.repo:
                    try:
                        retry_with_backoff(
                            self.repo.upsert_standing,
                            args=(standing_data,),
                            logger=logger,
                        )
                    except Exception as e:
                        logger.error(
                            f"Failed to upsert standing for team {standing_data['team_id']}: {e}"
                        )
                        self.stats.errors += 1
                        self.stats.error_details.append(f"Upsert error: {str(e)[:100]}")
                        continue

                if action == "insert":
                    self.stats.teams_inserted += 1
                    logger.debug(f"INSERT: team_id={standing_data['team_id']}")
                elif action == "update":
                    self.stats.teams_updated += 1
                    logger.debug(f"UPDATE: team_id={standing_data['team_id']}")

        except Exception as e:
            logger.error(f"Collection failed: {e}")
            self.stats.errors += 1
            self.stats.error_details.append(f"Collection error: {str(e)[:200]}")
            raise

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
                "text": f":warning: *NBA Standings Collection Failed*\n"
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


def main():
    """Main entry point for standings collection script."""
    parser = argparse.ArgumentParser(
        description="Collect NBA team standings from nba_api"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without making database changes",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock data instead of calling API (for local testing)",
    )
    parser.add_argument(
        "--notify-on-failure",
        action="store_true",
        help="Send notification on failure",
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
    logger.info("NBA STANDINGS COLLECTION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info("=" * 60)

    collector = StandingsCollector(
        dry_run=args.dry_run,
        use_mock=args.mock,
    )

    try:
        stats = collector.collect()

        if stats.errors > 0 or stats.validation_errors > 0:
            logger.warning(
                f"Collection completed with {stats.errors} errors, "
                f"{stats.validation_errors} validation errors"
            )
            if args.notify_on_failure:
                collector.send_failure_notification(
                    f"Collection completed with {stats.errors} errors"
                )
            sys.exit(1)

        # Verify expected team count (T1)
        if stats.teams_fetched != EXPECTED_TEAM_COUNT:
            logger.warning(f"Expected {EXPECTED_TEAM_COUNT} teams, got {stats.teams_fetched}")

        logger.info("Collection completed successfully")
        sys.exit(0)

    except Exception as e:
        logger.error(f"Collection failed: {e}")
        if args.notify_on_failure:
            collector.send_failure_notification(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
