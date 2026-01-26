#!/usr/bin/env python3
"""
Backfill NBA season schedule and results from StatPal API.

Usage:
    python -m scripts.backfill_schedule [--season SEASON] [--dry-run]

This script fetches the full season schedule from the StatPal API
and stores all games in the database with proper status normalization.
"""

import argparse
import logging
import sys
from datetime import datetime

from src.db.repository import DatabaseRepository
from src.statpal.client import StatPalClient
from src.utils.hashing import generate_deterministic_id, generate_game_id

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


# Team abbreviation to full name mapping for StatPal API
TEAM_ABBR_MAP: dict[str, str] = {
    "atl": "Atlanta Hawks",
    "bos": "Boston Celtics",
    "bkn": "Brooklyn Nets",
    "nj": "Brooklyn Nets",  # Alternative abbreviation
    "cha": "Charlotte Hornets",
    "chi": "Chicago Bulls",
    "cle": "Cleveland Cavaliers",
    "dal": "Dallas Mavericks",
    "den": "Denver Nuggets",
    "det": "Detroit Pistons",
    "gs": "Golden State Warriors",
    "gsw": "Golden State Warriors",
    "hou": "Houston Rockets",
    "ind": "Indiana Pacers",
    "lac": "LA Clippers",
    "lal": "Los Angeles Lakers",
    "mem": "Memphis Grizzlies",
    "mia": "Miami Heat",
    "mil": "Milwaukee Bucks",
    "min": "Minnesota Timberwolves",
    "no": "New Orleans Pelicans",
    "nop": "New Orleans Pelicans",
    "ny": "New York Knicks",
    "nyk": "New York Knicks",
    "okc": "Oklahoma City Thunder",
    "orl": "Orlando Magic",
    "phi": "Philadelphia 76ers",
    "phx": "Phoenix Suns",
    "por": "Portland Trail Blazers",
    "sa": "San Antonio Spurs",
    "sas": "San Antonio Spurs",
    "sac": "Sacramento Kings",
    "tor": "Toronto Raptors",
    "utah": "Utah Jazz",
    "uta": "Utah Jazz",
    "wsh": "Washington Wizards",
    "was": "Washington Wizards",
}

# Reverse mapping: team name -> abbreviation
TEAM_NAME_TO_ABBR: dict[str, str] = {
    "Atlanta Hawks": "atl",
    "Boston Celtics": "bos",
    "Brooklyn Nets": "bkn",
    "Charlotte Hornets": "cha",
    "Chicago Bulls": "chi",
    "Cleveland Cavaliers": "cle",
    "Dallas Mavericks": "dal",
    "Denver Nuggets": "den",
    "Detroit Pistons": "det",
    "Golden State Warriors": "gsw",
    "Houston Rockets": "hou",
    "Indiana Pacers": "ind",
    "LA Clippers": "lac",
    "Los Angeles Clippers": "lac",
    "Los Angeles Lakers": "lal",
    "Memphis Grizzlies": "mem",
    "Miami Heat": "mia",
    "Milwaukee Bucks": "mil",
    "Minnesota Timberwolves": "min",
    "New Orleans Pelicans": "nop",
    "New York Knicks": "nyk",
    "Oklahoma City Thunder": "okc",
    "Orlando Magic": "orl",
    "Philadelphia 76ers": "phi",
    "Phoenix Suns": "phx",
    "Portland Trail Blazers": "por",
    "San Antonio Spurs": "sas",
    "Sacramento Kings": "sac",
    "Toronto Raptors": "tor",
    "Utah Jazz": "uta",
    "Washington Wizards": "was",
}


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


def parse_score(score_value: str | None) -> int | None:
    """
    Parse score from API response.

    Args:
        score_value: Score as string or None

    Returns:
        Score as integer or None
    """
    if score_value is None or score_value == "" or score_value == "-":
        return None
    try:
        return int(score_value)
    except (ValueError, TypeError):
        return None


def get_season_from_date(game_date: datetime) -> int:
    """
    Determine NBA season from game date.

    NBA season spans two calendar years (e.g., 2025-2026 season).
    Games from October onwards belong to the season starting that year.

    Args:
        game_date: Date of the game

    Returns:
        Season year (start year of the season)
    """
    if game_date.month >= 10:
        return game_date.year
    else:
        return game_date.year - 1


class SeasonBackfiller:
    """Handles backfilling of NBA season schedule and results."""

    def __init__(self, dry_run: bool = False):
        """
        Initialize the backfiller.

        Args:
            dry_run: If True, don't write to database
        """
        self.client = StatPalClient()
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

        # Team ID cache: team_name -> internal team pk
        self._team_cache: dict[str, int] = {}

    def _ensure_team_exists(self, team_name: str, team_api_id: str | None = None) -> int:
        """
        Ensure team exists in database and return its ID.

        Args:
            team_name: Full team name
            team_api_id: Team ID from API (if available)

        Returns:
            Database team_id
        """
        # Check cache first
        if team_name in self._team_cache:
            return self._team_cache[team_name]

        # Use API team_id if available, else derive from abbreviation
        if team_api_id:
            team_id = str(team_api_id)
        else:
            abbr = TEAM_NAME_TO_ABBR.get(team_name, team_name[:3].lower())
            team_id = abbr.lower()

        if self.repo:
            # Check if team exists
            existing = self.repo.get_team(team_id)
            if not existing:
                # Create team record
                abbr = TEAM_NAME_TO_ABBR.get(team_name, team_name[:3].lower())
                existing = self.repo.upsert_team(
                    {
                        "team_id": team_id,
                        "name": team_name,
                        "abbreviation": abbr.upper(),
                    }
                )
                logger.info(f"Created team: {team_name} (API ID: {team_id})")

            self._team_cache[team_name] = existing.id
            return existing.id

        # Fallback for dry-run mode: use deterministic hash
        fallback_id = generate_deterministic_id(team_name, max_value=1_000_000)
        self._team_cache[team_name] = fallback_id
        return fallback_id

    def _parse_match(self, match: dict) -> dict | None:
        """
        Parse a match from API response into game record format.

        Args:
            match: Raw match data from API

        Returns:
            Parsed game data dict or None if invalid
        """
        try:
            # Extract basic info
            home = match.get("home", {})
            away = match.get("away", {})

            home_name = home.get("name")
            away_name = away.get("name")

            if not home_name or not away_name:
                logger.warning(f"Missing team names in match: {match}")
                return None

            # Parse date and time
            date_str = match.get("date", "")
            time_str = match.get("time", "00:00")

            try:
                # Try various date formats
                for fmt in ["%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y"]:
                    try:
                        game_date = datetime.strptime(f"{date_str} {time_str}", f"{fmt} %H:%M")
                        break
                    except ValueError:
                        continue
                else:
                    # Try date-only formats as fallback
                    for fmt in ["%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"]:
                        try:
                            game_date = datetime.strptime(date_str, fmt)
                            break
                        except ValueError:
                            continue
                    else:
                        raise ValueError(f"No matching format for {date_str}")
            except ValueError as e:
                logger.warning(f"Failed to parse date {date_str}: {e}")
                return None

            # Get team IDs
            home_team_id = self._ensure_team_exists(home_name, home.get("id"))
            away_team_id = self._ensure_team_exists(away_name, away.get("id"))

            # Parse scores
            home_score = parse_score(home.get("totalscore"))
            away_score = parse_score(away.get("totalscore"))

            # Parse and normalize status
            raw_status = match.get("status", "")
            status = normalize_status(raw_status)

            # Generate deterministic game_id from match_id or create from date+teams
            match_id = match.get("match_id") or match.get("id")
            game_id = generate_game_id(
                date_str=date_str,
                home_team=home_name,
                away_team=away_name,
                match_id=match_id,
            )

            # Determine season
            season = get_season_from_date(game_date)

            return {
                "game_id": game_id,
                "home_team_id": home_team_id,
                "away_team_id": away_team_id,
                "game_date": game_date.date(),
                "season": season,
                "home_team_score": home_score,
                "away_team_score": away_score,
                "status": status,
                "is_completed": is_game_completed(status),
                "venue": match.get("venue") or match.get("stadium"),
            }

        except Exception as e:
            logger.error(f"Error parsing match: {e}")
            self.stats["errors"] += 1
            return None

    def fetch_and_store(self, target_season: int | None = None) -> tuple[int, int]:
        """
        Fetch season schedule and store in database.

        Args:
            target_season: Optional specific season to filter (e.g., 2025 for 2025-26 season)

        Returns:
            Tuple of (new_games, updated_games)
        """
        logger.info("Fetching season schedule from StatPal API...")

        # Fetch schedule
        response = self.client.get_season_schedule()

        if not response:
            logger.error("Failed to fetch season schedule")
            return 0, 0

        # Extract matches from response
        # Response structure: scores.tournament.match[]
        matches = response.get("scores", {}).get("tournament", {}).get("match", [])

        if not matches:
            # Try alternative structure
            matches = response.get("matches", [])

        if not matches:
            logger.warning("No matches found in API response")
            logger.debug(f"Response keys: {response.keys()}")
            return 0, 0

        logger.info(f"Found {len(matches)} matches in API response")
        self.stats["total_games"] = len(matches)

        # Process each match
        for match in matches:
            game_data = self._parse_match(match)

            if not game_data:
                self.stats["skipped_games"] += 1
                continue

            # Filter by season if specified
            if target_season and game_data["season"] != target_season:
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
        description="Backfill NBA season schedule and results from StatPal API"
    )
    parser.add_argument(
        "--season",
        type=int,
        default=None,
        help="Target season year (e.g., 2025 for 2025-26 season). Default: all seasons",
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

    if args.season:
        logger.info(f"Target season: {args.season}-{args.season + 1}")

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
