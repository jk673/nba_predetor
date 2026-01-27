"""
Player season statistics collection and processing.

Provides functions to collect, process, and store player cumulative season stats
from nba_api into the database.
"""

import logging
import os
from dataclasses import dataclass, field
from datetime import date

from src.db.repository import DatabaseRepository
from src.nba_api_client import NbaApiClient

logger = logging.getLogger(__name__)


def get_default_season() -> int:
    """
    Get default season from environment or calculate from date.

    Checks SEASON environment variable first, then calculates based on current date.
    NBA season starts in October, so Oct-Dec = current year, Jan-Sep = previous year.

    Returns:
        Season year (e.g., 2025)
    """
    env_season = os.getenv("SEASON")
    if env_season:
        try:
            return int(env_season)
        except ValueError:
            logger.warning(f"Invalid SEASON env var '{env_season}', using date-based detection")

    today = date.today()
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


@dataclass
class CollectionResult:
    """Result of a player stats collection operation."""

    season: int
    team_abbr: str | None = None
    players_fetched: int = 0
    players_inserted: int = 0
    players_updated: int = 0
    players_no_change: int = 0
    errors: int = 0
    error_messages: list = field(default_factory=list)

    @property
    def success(self) -> bool:
        """Return True if collection had no errors."""
        return self.errors == 0

    @property
    def total_processed(self) -> int:
        """Total players processed (inserted + updated + no_change)."""
        return self.players_inserted + self.players_updated + self.players_no_change


def collect_player_season_stats(
    season: int | None = None,
    team_abbr: str | None = None,
    client: NbaApiClient | None = None,
    repo: DatabaseRepository | None = None,
) -> CollectionResult:
    """
    Collect and store player season cumulative stats.

    Fetches PPG, APG, RPG, MPG, FG%, 3P% for players and upserts to database.

    Args:
        season: NBA season year (e.g., 2024). If None, uses SEASON env var
                or calculates from current date.
        team_abbr: Optional team abbreviation to filter (e.g., "bos").
                   If None, fetches all 30 teams.
        client: Optional NbaApiClient instance. Creates new one if not provided.
        repo: Optional DatabaseRepository instance. Creates new one if not provided.

    Returns:
        CollectionResult with statistics about the collection operation.

    Example:
        >>> result = collect_player_season_stats()  # Uses default season
        >>> print(f"Collected {result.players_fetched} players")
        >>> assert result.success

        >>> # Single team with explicit season
        >>> result = collect_player_season_stats(2024, team_abbr="bos")
    """
    # Use default season if not provided
    if season is None:
        season = get_default_season()
        logger.info(f"Using default season: {season}")

    result = CollectionResult(season=season, team_abbr=team_abbr)

    # Initialize client and repo
    if client is None:
        client = NbaApiClient()
    if repo is None:
        repo = DatabaseRepository()

    scope = team_abbr if team_abbr else "all teams"
    logger.info(f"Collecting player season stats for {season} ({scope})...")

    try:
        all_stats = client.get_all_player_stats(season=season)
        for stats in all_stats:
            if team_abbr and stats.get("team_abbr", "").lower() != team_abbr.lower():
                continue
            result.players_fetched += 1
            try:
                _, action = repo.upsert_player_season_stats(stats)

                if action == "inserted":
                    result.players_inserted += 1
                elif action == "updated":
                    result.players_updated += 1
                else:
                    result.players_no_change += 1

            except Exception as e:
                player_id = stats.get("player_id", "unknown")
                logger.error(f"Failed to upsert player {player_id}: {e}")
                result.errors += 1
                result.error_messages.append(f"{player_id}: {str(e)[:100]}")
    except Exception as e:
        logger.error(f"Failed to fetch player stats: {e}")
        result.errors += 1
        result.error_messages.append(str(e))
        return result

    logger.info(
        f"Collection complete: {result.players_inserted} inserted, "
        f"{result.players_updated} updated, {result.players_no_change} unchanged, "
        f"{result.errors} errors"
    )

    return result


def verify_collection(
    season: int,
    repo: DatabaseRepository | None = None,
) -> bool:
    """
    Verify that player stats collection was successful.

    Checks:
    1. count_player_season_stats(season) > 0
    2. get_top_scorers(season) returns players with PPG populated

    Args:
        season: NBA season year to verify
        repo: Optional DatabaseRepository instance

    Returns:
        True if verification passes, False otherwise
    """
    if repo is None:
        repo = DatabaseRepository()

    # Check 1: Count > 0
    count = repo.count_player_season_stats(season=season)
    if count == 0:
        logger.error(f"Verification failed: No player stats found for season {season}")
        return False

    logger.info(f"Verification: Found {count} player stats for season {season}")

    # Check 2: Top scorers have PPG
    top_scorers = repo.get_top_scorers(season=season, limit=5)
    if len(top_scorers) == 0:
        logger.error(f"Verification failed: No top scorers found for season {season}")
        return False

    # Check that top scorer has PPG
    top_scorer = top_scorers[0]
    if top_scorer.ppg is None:
        logger.error("Verification failed: Top scorer has no PPG value")
        return False

    logger.info(
        f"Verification: Top scorer is {top_scorer.player_name} with {top_scorer.ppg:.1f} PPG"
    )

    return True
