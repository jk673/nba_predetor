#!/usr/bin/env python3
"""
Daily player statistics ingestion from StatPal API.

Ingests player season stats for all 30 NBA teams with:
- Game stats: PPG, APG, RPG, MPG
- Shooting stats: FG%, 3P%
- Rate limiting to respect API limits
- Separate parsing for Game and Shooting categories

Acceptance Criteria:
- [T1] Collect PPG, APG, RPG, MPG, FG%, 3P% for each player
- [T2] Parse both "Game" and "Shooting" categories from API response
- [T3] Store season cumulative stats
- [T4] Rate limit: ~10 team calls/hour, configurable interval

Usage:
    python -m scripts.ingest.player_stats --season 2025
    python -m scripts.ingest.player_stats --season 2025 --dry-run
    python -m scripts.ingest.player_stats --season 2025 --interval-seconds 0  # fast mode
    python -m scripts.ingest.player_stats --mock  # use mock data for testing

Schedule:
    Designed to run daily via cron or GitHub Actions.
    Total runtime with default interval: ~3 hours (30 teams * 6 min spacing)
"""

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.statpal.client import StatPalClient
from src.teams import TEAM_FULL_NAMES, get_team_abbreviations, get_team_name
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


@dataclass
class TeamStatsIngestionStats:
    """Statistics for a single team's stats ingestion."""

    team_abbr: str
    players_fetched: int = 0
    players_inserted: int = 0
    players_updated: int = 0
    players_no_change: int = 0
    errors: int = 0


@dataclass
class IngestionStats:
    """Statistics for the full ingestion run."""

    total_teams: int = 0
    total_players_fetched: int = 0
    total_players_inserted: int = 0
    total_players_updated: int = 0
    total_players_no_change: int = 0
    total_errors: int = 0
    team_stats: dict[str, TeamStatsIngestionStats] = field(default_factory=dict)
    error_details: list[str] = field(default_factory=list)

    def add_team_stats(self, stats: TeamStatsIngestionStats) -> None:
        """Add stats for a team."""
        self.team_stats[stats.team_abbr] = stats
        self.total_teams += 1
        self.total_players_fetched += stats.players_fetched
        self.total_players_inserted += stats.players_inserted
        self.total_players_updated += stats.players_updated
        self.total_players_no_change += stats.players_no_change
        self.total_errors += stats.errors

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_teams": self.total_teams,
            "total_players_fetched": self.total_players_fetched,
            "total_players_inserted": self.total_players_inserted,
            "total_players_updated": self.total_players_updated,
            "total_players_no_change": self.total_players_no_change,
            "total_errors": self.total_errors,
            "error_details": self.error_details[:10],
        }

    def log_summary(self) -> None:
        """Log a structured summary of ingestion stats."""
        logger.info("=" * 60)
        logger.info("PLAYER STATS INGESTION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Teams processed:         {self.total_teams}")
        logger.info(f"Players fetched:         {self.total_players_fetched}")
        logger.info(f"Players inserted:        {self.total_players_inserted}")
        logger.info(f"Players updated:         {self.total_players_updated}")
        logger.info(f"Players no change:       {self.total_players_no_change}")
        logger.info(f"Errors:                  {self.total_errors}")
        if self.error_details:
            logger.info("-" * 60)
            logger.info("Error details:")
            for error in self.error_details[:5]:
                logger.info(f"  - {error}")
        logger.info("=" * 60)
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


def get_current_season() -> int:
    """
    Determine the current NBA season year.

    Checks SEASON environment variable first, then calculates based on date.
    NBA season starts in October, so Oct-Dec = current year, Jan-Sep = previous year.

    Returns:
        Season year (e.g., 2025)
    """
    # Check environment variable first
    env_season = os.getenv("SEASON")
    if env_season:
        try:
            return int(env_season)
        except ValueError:
            logger.warning(f"Invalid SEASON env var '{env_season}', using date-based detection")

    # Calculate based on date
    today = date.today()
    # NBA season starts in October
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


def generate_mock_team_stats(team_abbr: str) -> dict[str, Any]:
    """
    Generate mock team stats data for testing.

    Args:
        team_abbr: Team abbreviation

    Returns:
        Mock team stats response
    """
    team_idx = list(TEAM_FULL_NAMES.keys()).index(team_abbr) if team_abbr in TEAM_FULL_NAMES else 0
    base_id = team_idx * 100

    game_players = []
    shooting_players = []

    for i in range(15):
        player_id = base_id + i + 1
        player_name = f"Player {player_id}"

        # Game stats
        game_players.append(
            {
                "id": player_id,
                "name": player_name,
                "points_per_game": round(5.0 + (i * 1.5), 1),
                "assists_per_game": round(1.0 + (i * 0.3), 1),
                "rebounds_per_game": round(2.0 + (i * 0.4), 1),
                "minutes": round(15.0 + (i * 1.5), 1),
                "games_played": 40 + i,
                "steals_per_game": round(0.5 + (i * 0.1), 1),
                "blocks_per_game": round(0.3 + (i * 0.1), 1),
            }
        )

        # Shooting stats
        shooting_players.append(
            {
                "id": player_id,
                "name": player_name,
                "field_goal_pct": round(40.0 + (i * 1.0), 1),  # As percentage
                "three_point_pct": round(30.0 + (i * 1.0), 1),  # As percentage
                "free_throw_pct": round(70.0 + (i * 1.0), 1),  # As percentage
            }
        )

    return {
        "statistics": {
            "category": [
                {"name": "Game", "player": game_players},
                {"name": "Shooting", "player": shooting_players},
            ]
        }
    }


class PlayerStatsIngester:
    """Handles ingestion of player statistics for all NBA teams."""

    def __init__(
        self,
        season: int,
        dry_run: bool = False,
        interval_seconds: float = 360.0,
        use_mock: bool = False,
        notify_webhook: str | None = None,
        rate_limiter: RateLimiter | None = None,
    ):
        """
        Initialize player stats ingester.

        Args:
            season: NBA season year
            dry_run: If True, don't write to database
            interval_seconds: Seconds between API calls (default 360)
            use_mock: If True, use mock data instead of API
            notify_webhook: Webhook URL for failure notifications
        """
        self.season = season
        self.dry_run = dry_run
        self.use_mock = use_mock
        self.interval_seconds = interval_seconds
        self.rate_limiter = rate_limiter
        if self.rate_limiter is not None:
            self.interval_seconds = self.rate_limiter.interval_seconds

        self.client = StatPalClient()
        self.repo = DatabaseRepository() if not dry_run else None
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")

        self.stats = IngestionStats()
        self._notification_sent = False

    def _fetch_team_stats(self, team_abbr: str) -> dict[str, Any]:
        """
        Fetch stats for a team.

        Args:
            team_abbr: Team abbreviation

        Returns:
            Raw API response with statistics
        """
        if self.use_mock:
            return generate_mock_team_stats(team_abbr)
        else:
            return retry_with_backoff(
                self.client.get_team_stats_by_abbr,
                args=(team_abbr,),
                kwargs={"use_cache": False},
                logger=logger,
            )

    def _ingest_team(self, team_abbr: str) -> TeamStatsIngestionStats:
        """
        Ingest stats for a single team.

        Args:
            team_abbr: Team abbreviation

        Returns:
            Statistics for this team's ingestion
        """
        stats = TeamStatsIngestionStats(team_abbr=team_abbr)
        team_name = get_team_name(team_abbr)

        logger.info(f"Processing {team_name} ({team_abbr})...")

        try:
            response = self._fetch_team_stats(team_abbr)

            player_stats_list = self.client.parse_team_stats_response(
                response, team_abbr, self.season
            )
            stats.players_fetched = len(player_stats_list)

            logger.info(f"  Parsed {len(player_stats_list)} players")

            # Upsert each player's stats
            for player_stats in player_stats_list:
                player_id = player_stats.get("player_id")
                if not player_stats.get("player_name"):
                    logger.warning(f"  Skipping player {player_id} - no name")
                    stats.errors += 1
                    continue

                stats_data = {
                    **player_stats,
                    "team_abbr": team_abbr.lower(),
                    "season": self.season,
                }

                if not self.dry_run and self.repo:
                    try:
                        _, action = retry_with_backoff(
                            self.repo.upsert_player_season_stats,
                            args=(stats_data,),
                            logger=logger,
                        )

                        if action == "inserted":
                            stats.players_inserted += 1
                        elif action == "updated":
                            stats.players_updated += 1
                        else:
                            stats.players_no_change += 1

                    except Exception as e:
                        logger.error(f"  Error upserting player {player_id}: {e}")
                        stats.errors += 1
                        self.stats.error_details.append(f"{team_abbr}:{player_id}: {str(e)[:100]}")
                else:
                    # Dry run - count as would-be-inserted
                    stats.players_inserted += 1

        except Exception as e:
            logger.error(f"  Error fetching stats for {team_abbr}: {e}")
            stats.errors += 1
            self.stats.error_details.append(f"{team_abbr}: {str(e)[:100]}")

        logger.info(
            f"  Completed: {stats.players_fetched} fetched, "
            f"{stats.players_inserted} inserted, {stats.players_updated} updated, "
            f"{stats.players_no_change} unchanged"
        )

        return stats

    def ingest_all(self) -> IngestionStats:
        """
        Ingest stats for all 30 NBA teams.

        Respects rate limiting between API calls.

        Returns:
            IngestionStats with summary of the run
        """
        teams = get_team_abbreviations()

        logger.info(f"Starting player stats ingestion for season {self.season}")
        logger.info(f"Processing {len(teams)} teams")
        logger.info(f"Rate limit interval: {self.interval_seconds}s between calls")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        if self.use_mock:
            logger.info("[MOCK MODE] Using mock data instead of API")

        for i, team_abbr in enumerate(teams):
            # Rate limit (wait before call)
            if self.rate_limiter is not None:
                wait_time = self.rate_limiter.wait()
                if wait_time > 0:
                    logger.info(f"Rate limiter waited {wait_time:.1f}s")
            elif i > 0 and self.interval_seconds > 0:
                time.sleep(self.interval_seconds)

            team_stats = self._ingest_team(team_abbr)
            self.stats.add_team_stats(team_stats)

            # Progress update every 5 teams
            if (i + 1) % 5 == 0:
                progress_pct = (i + 1) / len(teams) * 100
                logger.info(
                    f"Progress: {i + 1}/{len(teams)} teams processed " f"({progress_pct:.0f}%)"
                )

        self.stats.log_summary()
        return self.stats

    def send_failure_notification(self, error_message: str) -> bool:
        """Send failure notification via webhook (once only)."""
        if self._notification_sent:
            return False

        if not self.notify_webhook:
            logger.warning("No webhook URL configured for notifications")
            return False

        try:
            payload = {
                "text": f":warning: *Player Stats Ingestion Failed*\n"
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
    """Main entry point for player stats ingestion CLI."""
    parser = argparse.ArgumentParser(description="Ingest NBA player statistics from StatPal API")
    parser.add_argument(
        "--season",
        type=int,
        default=get_current_season(),
        help="NBA season year (default: current season)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without making database changes",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock data instead of calling API (for testing)",
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=360.0,
        help="Seconds between API calls (default: 360)",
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
    logger.info("NBA PLAYER STATS INGESTION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Season: {args.season}")
    logger.info("=" * 60)

    ingester = PlayerStatsIngester(
        season=args.season,
        dry_run=args.dry_run,
        interval_seconds=args.interval_seconds,
        use_mock=args.mock,
    )

    try:
        stats = ingester.ingest_all()

        if stats.total_errors > 0:
            logger.warning(f"Ingestion completed with {stats.total_errors} errors")
            if args.notify_on_failure:
                ingester.send_failure_notification(
                    f"Ingestion completed with {stats.total_errors} errors"
                )
            sys.exit(1)

        logger.info("Ingestion completed successfully")
        sys.exit(0)

    except Exception as e:
        logger.error(f"Ingestion failed: {e}")
        if args.notify_on_failure:
            ingester.send_failure_notification(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
