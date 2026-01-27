#!/usr/bin/env python3
"""
Backfill NBA season schedule and results from nba_api.

Usage:
    python -m scripts.backfill_schedule [--season SEASON] [--dry-run]

This script fetches the full season schedule from nba_api
and stores all games in the database with proper status normalization.
"""

import argparse
import logging
import sys
from datetime import date, datetime

from src.db.repository import DatabaseRepository
from src.nba_api_client import NbaApiClient
from src.utils.hashing import generate_deterministic_id

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


# Status normalization mapping
STATUS_NORMALIZATION: dict[str, str] = {
    # Completed statuses
    "Finished": "Finished",
    "FT": "Finished",
    "Final": "Finished",
    "Ended": "Finished",
    "After Over Time": "After Over Time",
    "AOT": "After Over Time",
    "After OT": "After Over Time",
    "OT": "After Over Time",
    # Scheduled/Not started
    "Not Started": "Scheduled",
    "NS": "Scheduled",
    "Scheduled": "Scheduled",
    # In progress
    "In Progress": "In Progress",
    "Live": "In Progress",
    "1st Quarter": "In Progress",
    "2nd Quarter": "In Progress",
    "3rd Quarter": "In Progress",
    "4th Quarter": "In Progress",
    "Halftime": "In Progress",
    # Other
    "Postponed": "Postponed",
    "Cancelled": "Cancelled",
    "Suspended": "Suspended",
}


def normalize_status(raw_status: str) -> str:
    """
    Normalize game status to standard values.

    Args:
        raw_status: Raw status string from API

    Returns:
        Normalized status string
    """
    if not raw_status:
        return "Unknown"

    # Try exact match first
    if raw_status in STATUS_NORMALIZATION:
        return STATUS_NORMALIZATION[raw_status]

    # Try case-insensitive match
    raw_lower = raw_status.lower()
    for key, value in STATUS_NORMALIZATION.items():
        if key.lower() == raw_lower:
            return value

    # Check for partial matches
    if "overtime" in raw_lower or "ot" in raw_lower:
        return "After Over Time"
    if "finish" in raw_lower or "final" in raw_lower or "ended" in raw_lower:
        return "Finished"
    if "progress" in raw_lower or "live" in raw_lower or "quarter" in raw_lower:
        return "In Progress"
    if "postpone" in raw_lower:
        return "Postponed"
    if "cancel" in raw_lower:
        return "Cancelled"

    logger.warning(f"Unknown status: {raw_status}")
    return raw_status


def is_game_completed(status: str) -> bool:
    """Check if a game status indicates completion."""
    return status in ("Finished", "After Over Time")


def get_current_season() -> int:
    """
    Get current NBA season year.

    Returns:
        Season start year (e.g., 2025 for 2025-26 season)
    """
    today = date.today()
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


class SeasonBackfiller:
    """Handles backfilling of NBA season schedule and results."""

    def __init__(self, dry_run: bool = False):
        """
        Initialize the backfiller.

        Args:
            dry_run: If True, don't write to database
        """
        self.client = NbaApiClient(rate_limit_seconds=0.6)
        self.repo = DatabaseRepository() if not dry_run else None
        self.dry_run = dry_run

        # Statistics
        self.stats = {
            "total_games": 0,
            "new_games": 0,
            "updated_games": 0,
            "skipped_games": 0,
            "errors": 0,
            "finished_games": 0,
            "scheduled_games": 0,
        }

        # Team abbreviation -> internal team pk cache
        self._team_cache: dict[str, int] = {}

    def _resolve_team_id(self, team_abbr: str) -> int | None:
        """
        Resolve team abbreviation to internal database team ID.

        Args:
            team_abbr: Team abbreviation (e.g., 'bos', 'lal')

        Returns:
            Internal team ID (teams.id) or None if not found
        """
        abbr_lower = team_abbr.lower().strip()

        # Check cache first
        if abbr_lower in self._team_cache:
            return self._team_cache[abbr_lower]

        # Look up in database
        if self.repo:
            team = self.repo.get_team_by_abbreviation(abbr_lower)
            if team:
                self._team_cache[abbr_lower] = team.id
                return team.id

        # Fallback for dry-run mode: use deterministic hash
        if self.dry_run:
            fallback_id = generate_deterministic_id(abbr_lower, max_value=1_000_000)
            self._team_cache[abbr_lower] = fallback_id
            return fallback_id

        return None

    def _process_game(self, game: dict) -> dict | None:
        """
        Process a game from nba_api response into database format.

        Args:
            game: Game data dict from NbaApiClient.get_season_games()

        Returns:
            Processed game data dict or None if invalid
        """
        try:
            # nba_api returns game_id, home_team_id, away_team_id as integers (nba_api IDs)
            # We need to convert to our internal team IDs using abbreviation
            home_team_abbr = game.get("home_team_abbr", "")
            away_team_abbr = game.get("away_team_abbr", "")

            if not home_team_abbr or not away_team_abbr:
                logger.warning(f"Missing team abbreviation in game: {game}")
                return None

            # Resolve to internal team IDs
            home_team_id = self._resolve_team_id(home_team_abbr)
            away_team_id = self._resolve_team_id(away_team_abbr)

            if home_team_id is None:
                logger.warning(f"Could not resolve home team ID for {home_team_abbr}")
                return None
            if away_team_id is None:
                logger.warning(f"Could not resolve away team ID for {away_team_abbr}")
                return None

            # Get game_id - nba_api uses integer game IDs
            game_id = str(game.get("game_id", ""))
            if not game_id:
                logger.warning(f"Missing game_id in game: {game}")
                return None

            # Parse and normalize status
            raw_status = game.get("status", "")
            status = normalize_status(raw_status)

            # Get game date
            game_date = game.get("game_date")
            if isinstance(game_date, datetime):
                game_date = game_date.date()
            elif isinstance(game_date, str):
                try:
                    game_date = datetime.strptime(game_date, "%Y-%m-%d").date()
                except ValueError:
                    logger.warning(f"Failed to parse date {game_date}")
                    return None

            return {
                "game_id": game_id,
                "home_team_id": home_team_id,
                "away_team_id": away_team_id,
                "game_date": game_date,
                "season": game.get("season", get_current_season()),
                "home_team_score": game.get("home_team_score"),
                "away_team_score": game.get("away_team_score"),
                "status": status,
                "is_completed": game.get("is_completed", is_game_completed(status)),
                "venue": game.get("venue"),
            }

        except Exception as e:
            logger.error(f"Error processing game: {e}")
            self.stats["errors"] += 1
            return None

    def fetch_and_store(self, target_season: int | None = None) -> tuple[int, int]:
        """
        Fetch season schedule and store in database.

        Args:
            target_season: Optional specific season (e.g., 2025 for 2025-26 season).
                          If None, uses current season.

        Returns:
            Tuple of (new_games, updated_games)
        """
        if target_season is None:
            target_season = get_current_season()

        logger.info(f"Fetching season schedule from nba_api for {target_season}-{target_season + 1}...")

        # Fetch games from nba_api
        games = self.client.get_season_games(season=target_season)

        if not games:
            logger.warning("No games found in API response")
            return 0, 0

        logger.info(f"Found {len(games)} games in API response")
        self.stats["total_games"] = len(games)

        # Process each game
        for game in games:
            game_data = self._process_game(game)

            if not game_data:
                self.stats["skipped_games"] += 1
                continue

            # Update statistics
            if is_game_completed(game_data["status"]):
                self.stats["finished_games"] += 1
            else:
                self.stats["scheduled_games"] += 1

            if self.dry_run:
                logger.debug(
                    f"[DRY-RUN] Would upsert game: {game_data['game_id']} "
                    f"({game_data['game_date']})"
                )
                self.stats["new_games"] += 1
                continue

            # Upsert to database
            try:
                existing = self.repo.get_game(game_data["game_id"])
                self.repo.upsert_game(game_data)

                if existing:
                    self.stats["updated_games"] += 1
                else:
                    self.stats["new_games"] += 1

            except Exception as e:
                logger.error(f"Failed to upsert game {game_data['game_id']}: {e}")
                self.stats["errors"] += 1

        return self.stats["new_games"], self.stats["updated_games"]

    def print_summary(self) -> None:
        """Print backfill summary statistics."""
        print("\n" + "=" * 50)
        print("BACKFILL SUMMARY")
        print("=" * 50)
        print(f"Total games in API:    {self.stats['total_games']}")
        print(f"New games inserted:    {self.stats['new_games']}")
        print(f"Games updated:         {self.stats['updated_games']}")
        print(f"Games skipped:         {self.stats['skipped_games']}")
        print(f"Errors:                {self.stats['errors']}")
        print("-" * 50)
        print(f"Finished games:        {self.stats['finished_games']}")
        print(f"Scheduled games:       {self.stats['scheduled_games']}")
        print("=" * 50)

        if self.dry_run:
            print("\n[DRY-RUN MODE] No changes were made to the database.")


def main():
    """Main entry point for backfill script."""
    parser = argparse.ArgumentParser(
        description="Backfill NBA season schedule and results from nba_api"
    )
    parser.add_argument(
        "--season",
        type=int,
        default=None,
        help="Target season year (e.g., 2025 for 2025-26 season). Default: current season",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without making database changes",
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

    logger.info("Starting NBA season schedule backfill...")

    season = args.season or get_current_season()
    logger.info(f"Target season: {season}-{season + 1}")

    if args.dry_run:
        logger.info("Running in DRY-RUN mode (no database changes)")

    # Run backfill
    backfiller = SeasonBackfiller(dry_run=args.dry_run)
    new_games, updated_games = backfiller.fetch_and_store(target_season=args.season)

    # Print summary
    backfiller.print_summary()

    # Exit with error code if there were errors
    if backfiller.stats["errors"] > 0:
        sys.exit(1)

    sys.exit(0)


if __name__ == "__main__":
    main()
