#!/usr/bin/env python3
"""
Daily player roster ingestion from StatPal API or nba_api.

Ingests player rosters for all 30 NBA teams with:
- Rate limiting to respect API limits (~10 calls/hour)
- Team change tracking with history preservation
- Configurable interval for production vs testing

Acceptance Criteria:
- [T1] Ingest ~450 players (30 teams x ~15 players) without duplicates
- [T2] Store player_id, name, position, age, salary (nullable)
- [T3] Team change policy: KEEP HISTORY with effective_from/effective_to
- [T4] Rate limit: ~10 team calls/hour, configurable interval

Usage:
    python -m scripts.ingest.players --season 2025
    python -m scripts.ingest.players --season 2025 --dry-run
    python -m scripts.ingest.players --season 2025 --interval-seconds 0  # fast mode for tests
    python -m scripts.ingest.players --mock  # use mock data for testing
    python -m scripts.ingest.players --source nba_api  # use nba_api (note: no salary data)

Schedule:
    Designed to run daily via cron or GitHub Actions.
    Total runtime with default interval: ~3 hours (30 teams * 6 min spacing)
    Note: nba_api source also requires 30 API calls (one per team)
"""

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.nba_api_client import NbaApiClient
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
class TeamIngestionStats:
    """Statistics for a single team's roster ingestion."""

    team_abbr: str
    players_fetched: int = 0
    players_inserted: int = 0
    players_updated: int = 0
    history_changed: int = 0
    errors: int = 0


@dataclass
class IngestionStats:
    """Statistics for the full ingestion run."""

    total_teams: int = 0
    total_players_fetched: int = 0
    total_players_inserted: int = 0
    total_players_updated: int = 0
    total_history_changed: int = 0
    total_errors: int = 0
    team_stats: dict[str, TeamIngestionStats] = field(default_factory=dict)
    error_details: list[str] = field(default_factory=list)

    def add_team_stats(self, stats: TeamIngestionStats) -> None:
        """Add stats for a team."""
        self.team_stats[stats.team_abbr] = stats
        self.total_teams += 1
        self.total_players_fetched += stats.players_fetched
        self.total_players_inserted += stats.players_inserted
        self.total_players_updated += stats.players_updated
        self.total_history_changed += stats.history_changed
        self.total_errors += stats.errors

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_teams": self.total_teams,
            "total_players_fetched": self.total_players_fetched,
            "total_players_inserted": self.total_players_inserted,
            "total_players_updated": self.total_players_updated,
            "total_history_changed": self.total_history_changed,
            "total_errors": self.total_errors,
            "error_details": self.error_details[:10],
        }

    def log_summary(self) -> None:
        """Log a structured summary of ingestion stats."""
        logger.info("=" * 60)
        logger.info("PLAYER ROSTER INGESTION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Teams processed:         {self.total_teams}")
        logger.info(f"Players fetched:         {self.total_players_fetched}")
        logger.info(f"Players inserted:        {self.total_players_inserted}")
        logger.info(f"Players updated:         {self.total_players_updated}")
        logger.info(f"Team changes (trades):   {self.total_history_changed}")
        logger.info(f"Errors:                  {self.total_errors}")
        if self.error_details:
            logger.info("-" * 60)
            logger.info("Error details:")
            for error in self.error_details[:5]:
                logger.info(f"  - {error}")
        logger.info("=" * 60)
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


def get_current_season() -> int:
    """Determine the current NBA season year."""
    today = date.today()
    # NBA season starts in October
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


def parse_player_data(raw: dict[str, Any]) -> dict[str, Any] | None:
    """
    Parse raw API response into player data dict.

    Tolerant parsing that handles various field naming conventions.

    Args:
        raw: Raw player data from API

    Returns:
        Parsed player data dict or None if essential fields missing
    """
    # Extract player_id (required)
    player_id = raw.get("id") or raw.get("player_id")
    if player_id is None:
        return None

    try:
        player_id = int(player_id)
    except (ValueError, TypeError):
        return None

    # Extract name (required)
    name = raw.get("full_name")
    if not name:
        first = raw.get("first_name", "")
        last = raw.get("last_name", "")
        name = f"{first} {last}".strip()
    if not name:
        name = raw.get("name", "")
    if not name:
        return None

    # Extract optional fields
    position = raw.get("position")
    if position:
        position = str(position)[:10]  # Truncate to fit column

    age = raw.get("age")
    if age is not None:
        try:
            age = int(age)
        except (ValueError, TypeError):
            age = None

    salary = raw.get("salary")
    if salary is not None:
        try:
            # Handle string salary like "$1,000,000"
            if isinstance(salary, str):
                salary = salary.replace("$", "").replace(",", "")
            salary = int(float(salary))
        except (ValueError, TypeError):
            salary = None

    return {
        "player_id": player_id,
        "name": name,
        "position": position,
        "age": age,
        "salary": salary,
    }


def generate_mock_roster(team_abbr: str) -> dict[str, Any]:
    """
    Generate mock roster data for testing.

    Args:
        team_abbr: Team abbreviation

    Returns:
        Mock roster response
    """
    # Generate 15 mock players per team
    team_idx = list(TEAM_FULL_NAMES.keys()).index(team_abbr) if team_abbr in TEAM_FULL_NAMES else 0
    base_id = team_idx * 100

    positions = ["PG", "SG", "SF", "PF", "C"]
    players = []

    for i in range(15):
        players.append(
            {
                "id": base_id + i + 1,
                "full_name": f"Player {base_id + i + 1}",
                "position": positions[i % 5],
                "age": 22 + (i % 10),
                "salary": 1000000 + (i * 500000) if i < 10 else None,  # Some have null salary
            }
        )

    return {"players": players}


class PlayerRosterIngester:
    """Handles ingestion of player rosters for all NBA teams."""

    def __init__(
        self,
        season: int,
        dry_run: bool = False,
        interval_seconds: float = 360.0,
        use_mock: bool = False,
        notify_webhook: str | None = None,
        rate_limiter: RateLimiter | None = None,
        source: str = "statpal",
    ):
        """
        Initialize player roster ingester.

        Args:
            season: NBA season year
            dry_run: If True, don't write to database
            interval_seconds: Seconds between API calls (default 360 = 6 min)
            use_mock: If True, use mock data instead of API
            notify_webhook: Webhook URL for failure notifications
            rate_limiter: Optional rate limiter for API calls
            source: Data source - "statpal" or "nba_api"
        """
        self.season = season
        self.dry_run = dry_run
        self.use_mock = use_mock
        self.interval_seconds = interval_seconds
        self.source = source.lower()

        if self.source == "nba_api":
            self.client = NbaApiClient(rate_limit_seconds=0.6)
        else:
            self.client = StatPalClient()

        self.repo = DatabaseRepository() if not dry_run else None
        self.rate_limiter = rate_limiter or RateLimiter(interval_seconds=interval_seconds)
        self.interval_seconds = self.rate_limiter.interval_seconds
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")

        self.stats = IngestionStats()
        self._notification_sent = False

    def _fetch_roster(self, team_abbr: str) -> list[dict[str, Any]]:
        """
        Fetch roster for a team.

        Args:
            team_abbr: Team abbreviation

        Returns:
            List of raw player dicts
        """
        if self.use_mock:
            response = generate_mock_roster(team_abbr)
            # Extract players from mock response
            return response.get("players") or response.get("roster") or []

        if self.source == "nba_api":
            # nba_api returns list of player dicts directly
            return retry_with_backoff(
                self.client.get_team_roster,
                args=(team_abbr,),
                kwargs={"season": self.season},
                logger=logger,
            )

        # StatPal path
        response = retry_with_backoff(
            self.client.get_roster_by_abbr,
            args=(team_abbr,),
            kwargs={"use_cache": False},
            logger=logger,
        )

        # Extract players from various response formats
        # Primary format: {"team": {"player": [...]}} - StatPal API structure
        if "team" in response and isinstance(response["team"], dict):
            team_data = response["team"]
            players = team_data.get("player", [])
            if players:
                return players

        # Fallback formats for backward compatibility
        players = response.get("players") or response.get("roster") or []
        return players

    def _ingest_team(self, team_abbr: str) -> TeamIngestionStats:
        """
        Ingest roster for a single team.

        Args:
            team_abbr: Team abbreviation

        Returns:
            Statistics for this team's ingestion
        """
        stats = TeamIngestionStats(team_abbr=team_abbr)
        team_name = get_team_name(team_abbr)

        logger.info(f"Processing {team_name} ({team_abbr})...")

        try:
            raw_players = self._fetch_roster(team_abbr)
            stats.players_fetched = len(raw_players)

            logger.info(f"  Fetched {len(raw_players)} players")

            for raw in raw_players:
                player_data = parse_player_data(raw)
                if not player_data:
                    logger.warning(f"  Skipping invalid player data: {raw}")
                    stats.errors += 1
                    continue

                if not self.dry_run and self.repo:
                    try:
                        _, action = retry_with_backoff(
                            self.repo.upsert_player_roster,
                            kwargs={
                                "player_data": player_data,
                                "team_abbr": team_abbr,
                                "season": self.season,
                            },
                            logger=logger,
                        )

                        if action == "inserted":
                            stats.players_inserted += 1
                        elif action == "updated":
                            stats.players_updated += 1
                        elif action == "history_changed":
                            stats.history_changed += 1
                            stats.players_updated += 1

                    except Exception as e:
                        logger.error(f"  Error upserting player {player_data['player_id']}: {e}")
                        stats.errors += 1
                        self.stats.error_details.append(f"{team_abbr}: {str(e)[:100]}")
                else:
                    # Dry run - count as would-be-inserted
                    stats.players_inserted += 1

        except Exception as e:
            logger.error(f"  Error fetching roster for {team_abbr}: {e}")
            stats.errors += 1
            self.stats.error_details.append(f"{team_abbr}: {str(e)[:100]}")

        logger.info(
            f"  Completed: {stats.players_fetched} fetched, "
            f"{stats.players_inserted} inserted, {stats.players_updated} updated, "
            f"{stats.history_changed} team changes"
        )

        return stats

    def ingest_all(self) -> IngestionStats:
        """
        Ingest rosters for all 30 NBA teams.

        Respects rate limiting between API calls.

        Returns:
            IngestionStats with summary of the run
        """
        teams = get_team_abbreviations()

        logger.info(f"Starting player roster ingestion for season {self.season}")
        logger.info(f"Processing {len(teams)} teams")
        logger.info(f"Rate limit interval: {self.interval_seconds}s between calls")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        if self.use_mock:
            logger.info("[MOCK MODE] Using mock data instead of API")

        estimated_time = self.rate_limiter.estimated_total_time(len(teams))
        logger.info(f"Estimated total time: {estimated_time / 60:.1f} minutes")

        for i, team_abbr in enumerate(teams):
            # Rate limit (wait before call)
            wait_time = self.rate_limiter.wait()
            if wait_time > 0:
                logger.info(f"Rate limiter waited {wait_time:.1f}s")

            team_stats = self._ingest_team(team_abbr)
            self.stats.add_team_stats(team_stats)

            # Progress update every 5 teams
            if (i + 1) % 5 == 0:
                progress_pct = (i + 1) / len(teams) * 100
                logger.info(f"Progress: {i + 1}/{len(teams)} teams processed ({progress_pct:.0f}%)")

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
                "text": f":warning: *Player Roster Ingestion Failed*\n"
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
    """Main entry point for player roster ingestion CLI."""
    parser = argparse.ArgumentParser(
        description="Ingest NBA player rosters from StatPal API or nba_api"
    )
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
        help="Seconds between API calls (default: 360 = 6 minutes)",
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
    parser.add_argument(
        "--source",
        choices=["statpal", "nba_api"],
        default="statpal",
        help="Data source: 'statpal' (default) or 'nba_api' (note: no salary data)",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info("=" * 60)
    logger.info("NBA PLAYER ROSTER INGESTION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Season: {args.season}")
    logger.info(f"Data source: {args.source}")
    logger.info("=" * 60)

    ingester = PlayerRosterIngester(
        season=args.season,
        dry_run=args.dry_run,
        interval_seconds=args.interval_seconds,
        use_mock=args.mock,
        source=args.source,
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
