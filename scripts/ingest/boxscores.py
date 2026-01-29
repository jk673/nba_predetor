#!/usr/bin/env python3
"""
Boxscore ingestion: per-game player stats from nba_api.

Ingests boxscore data for finished games that lack player_stats rows:
- Queries DB for finished games with no player_stats
- Fetches per-player boxscore via NbaApiClient.get_boxscore_player_stats()
- Resolves API IDs to internal DB PKs (player, team, game)
- Upserts PlayerStatRecord rows

Acceptance Criteria:
- [T1] Ingest per-game player stats for all finished games missing boxscores
- [T2] Resolve NBA API IDs to internal DB PKs correctly
- [T3] Skip unknown players gracefully (log warning, don't fail)
- [T4] Support dry-run, mock, and batch-size options

Usage:
    python -m scripts.ingest.boxscores --season 2024
    python -m scripts.ingest.boxscores --season 2024 --dry-run
    python -m scripts.ingest.boxscores --season 2024 --batch-size 10
    python -m scripts.ingest.boxscores --mock

Schedule:
    Designed to run after game ingestion completes.
    Rate-limited per game (default 0.6s between API calls).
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
from src.db.schema import GameRecord, PlayerStatRecord
from src.nba_api_client import NbaApiClient
from src.nba_api_client.team_mapper import get_team_mapper
from src.utils.retry import retry_with_backoff

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


@dataclass
class GameIngestionStats:
    """Statistics for a single game's boxscore ingestion."""

    game_id: int
    players_fetched: int = 0
    players_inserted: int = 0
    players_updated: int = 0
    players_skipped: int = 0
    errors: int = 0


@dataclass
class IngestionStats:
    """Statistics for the full boxscore ingestion run."""

    total_games: int = 0
    total_games_processed: int = 0
    total_games_skipped: int = 0
    total_players_fetched: int = 0
    total_players_inserted: int = 0
    total_players_updated: int = 0
    total_players_skipped: int = 0
    total_errors: int = 0
    game_stats: dict[int, GameIngestionStats] = field(default_factory=dict)
    error_details: list[str] = field(default_factory=list)

    def add_game_stats(self, stats: GameIngestionStats) -> None:
        """Add stats for a game."""
        self.game_stats[stats.game_id] = stats
        self.total_games_processed += 1
        self.total_players_fetched += stats.players_fetched
        self.total_players_inserted += stats.players_inserted
        self.total_players_updated += stats.players_updated
        self.total_players_skipped += stats.players_skipped
        self.total_errors += stats.errors

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_games": self.total_games,
            "total_games_processed": self.total_games_processed,
            "total_games_skipped": self.total_games_skipped,
            "total_players_fetched": self.total_players_fetched,
            "total_players_inserted": self.total_players_inserted,
            "total_players_updated": self.total_players_updated,
            "total_players_skipped": self.total_players_skipped,
            "total_errors": self.total_errors,
            "error_details": self.error_details[:10],
        }

    def log_summary(self) -> None:
        """Log a structured summary of ingestion stats."""
        logger.info("=" * 60)
        logger.info("BOXSCORE INGESTION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Games found:             {self.total_games}")
        logger.info(f"Games processed:         {self.total_games_processed}")
        logger.info(f"Games skipped:           {self.total_games_skipped}")
        logger.info(f"Players fetched:         {self.total_players_fetched}")
        logger.info(f"Players inserted:        {self.total_players_inserted}")
        logger.info(f"Players updated:         {self.total_players_updated}")
        logger.info(f"Players skipped:         {self.total_players_skipped}")
        logger.info(f"Errors:                  {self.total_errors}")
        if self.error_details:
            logger.info("-" * 60)
            logger.info("Error details:")
            for error in self.error_details[:5]:
                logger.info(f"  - {error}")
        logger.info("=" * 60)
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


def get_current_season() -> int:
    """Determine the current NBA season year.

    Checks SEASON environment variable first, then calculates based on date.
    NBA season starts in October, so Oct-Dec = current year, Jan-Sep = previous year.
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


def generate_mock_boxscore(game_id: int, num_players: int = 10) -> list[dict[str, Any]]:
    """Generate mock boxscore data for testing.

    Args:
        game_id: Game identifier
        num_players: Number of players per game (default 10)

    Returns:
        List of player stat dicts matching NbaApiClient.get_boxscore_player_stats() format
    """
    players = []
    for i in range(num_players):
        players.append(
            {
                "player_id": str(9000 + game_id * 100 + i),
                "team_id": 1610612737 + (i % 2),  # Alternate between 2 nba_api team IDs
                "minutes_played": round(15.0 + i * 2.5, 1),
                "points": 5 + i * 2,
                "rebounds": 2 + i,
                "assists": 1 + i,
                "steals": i % 3,
                "blocks": i % 2,
                "turnovers": i % 4,
                "fouls": i % 5,
                "fg_made": 2 + i,
                "fg_attempted": 5 + i * 2,
                "three_pt_made": i % 3,
                "three_pt_attempted": 1 + i,
            }
        )
    return players


class BoxscoreIngester:
    """Handles ingestion of per-game boxscore player stats."""

    def __init__(
        self,
        season: int,
        dry_run: bool = False,
        use_mock: bool = False,
        notify_webhook: str | None = None,
        batch_size: int | None = None,
        interval_seconds: float = 0.6,
    ):
        """Initialize boxscore ingester.

        Args:
            season: NBA season year
            dry_run: If True, don't write to database
            use_mock: If True, use mock data instead of API
            notify_webhook: Webhook URL for failure notifications
            batch_size: Max number of games to process (None = all)
            interval_seconds: Seconds between API calls (default 0.6)
        """
        self.season = season
        self.dry_run = dry_run
        self.use_mock = use_mock
        self.batch_size = batch_size
        self.interval_seconds = interval_seconds

        self.client = NbaApiClient(rate_limit_seconds=interval_seconds)
        self.team_mapper = get_team_mapper()
        self.repo = DatabaseRepository() if not dry_run else None
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")

        self.stats = IngestionStats()
        self._notification_sent = False

    def _get_games_needing_boxscores(self) -> list[GameRecord]:
        """Query DB for finished games in the season that have no player_stats rows.

        Returns:
            List of GameRecord objects needing boxscore ingestion
        """
        if self.repo is None:
            return []

        with self.repo.get_session() as session:
            # Subquery: game internal IDs that already have player_stats
            games_with_stats = session.query(PlayerStatRecord.game_id).distinct().subquery()

            # Finished games in the season without player_stats
            finished_statuses = ("Finished", "Final", "FT", "After Over Time", "AOT", "Completed")
            games = (
                session.query(GameRecord)
                .filter(
                    GameRecord.season == self.season,
                    GameRecord.status.in_(finished_statuses),
                    ~GameRecord.id.in_(session.query(games_with_stats)),
                )
                .order_by(GameRecord.date)
                .all()
            )

            return games

    def _resolve_team_id(self, nba_team_id: int) -> int | None:
        """Resolve NBA API team_id to internal DB teams.id PK.

        Args:
            nba_team_id: nba_api integer team ID (e.g., 1610612737)

        Returns:
            Internal teams.id PK or None if not found
        """
        try:
            abbr = self.team_mapper.nba_id_to_abbr(nba_team_id)
        except ValueError:
            logger.warning(f"Unknown nba_api team ID: {nba_team_id}")
            return None

        if self.repo is None:
            return None

        team = self.repo.get_team_by_abbreviation(abbr)
        if team is None:
            logger.warning(f"Team {abbr} not found in DB")
            return None
        return team.id

    def _resolve_player_id(self, api_player_id: str) -> int | None:
        """Resolve NBA API player_id to internal DB players.id PK.

        Args:
            api_player_id: External player_id string from API

        Returns:
            Internal players.id PK or None if not found
        """
        if self.repo is None:
            return None

        player = self.repo.get_player(api_player_id)
        if player is None:
            return None
        return player.id

    def _ingest_game(self, game: GameRecord) -> GameIngestionStats:
        """Ingest boxscore for a single game.

        Args:
            game: GameRecord to ingest boxscore for

        Returns:
            Statistics for this game's ingestion
        """
        game_stats = GameIngestionStats(game_id=game.game_id)

        logger.info(f"Processing game {game.game_id} ({game.date})...")

        try:
            if self.use_mock:
                raw_stats = generate_mock_boxscore(game.game_id)
            else:
                raw_stats = retry_with_backoff(
                    self.client.get_boxscore_player_stats,
                    args=(game.game_id,),
                    logger=logger,
                )

            game_stats.players_fetched = len(raw_stats)
            logger.info(f"  Fetched {len(raw_stats)} player rows")

            for player_data in raw_stats:
                api_player_id = str(player_data["player_id"])
                nba_team_id = int(player_data["team_id"])

                # Resolve internal PKs
                internal_player_id = self._resolve_player_id(api_player_id)
                if internal_player_id is None:
                    logger.debug(f"  Skipping unknown player {api_player_id}")
                    game_stats.players_skipped += 1
                    continue

                internal_team_id = self._resolve_team_id(nba_team_id)
                if internal_team_id is None:
                    logger.warning(
                        f"  Skipping player {api_player_id}: team {nba_team_id} not found"
                    )
                    game_stats.players_skipped += 1
                    continue

                stats_data = {
                    "player_id": internal_player_id,
                    "game_id": game.id,  # Internal PK, not game_id
                    "team_id": internal_team_id,
                    "minutes_played": player_data.get("minutes_played"),
                    "points": player_data.get("points", 0),
                    "rebounds": player_data.get("rebounds", 0),
                    "assists": player_data.get("assists", 0),
                    "steals": player_data.get("steals", 0),
                    "blocks": player_data.get("blocks", 0),
                    "turnovers": player_data.get("turnovers", 0),
                    "fouls": player_data.get("fouls", 0),
                    "fg_made": player_data.get("fg_made", 0),
                    "fg_attempted": player_data.get("fg_attempted", 0),
                    "three_pt_made": player_data.get("three_pt_made", 0),
                    "three_pt_attempted": player_data.get("three_pt_attempted", 0),
                }

                if not self.dry_run and self.repo:
                    try:
                        _, action = self.repo.upsert_player_stats(stats_data)
                        if action == "inserted":
                            game_stats.players_inserted += 1
                        elif action == "updated":
                            game_stats.players_updated += 1
                    except Exception as e:
                        logger.error(f"  Error upserting stats for player {api_player_id}: {e}")
                        game_stats.errors += 1
                        self.stats.error_details.append(
                            f"game={game.game_id},player={api_player_id}: {str(e)[:100]}"
                        )
                else:
                    game_stats.players_inserted += 1

        except Exception as e:
            logger.error(f"  Error fetching boxscore for game {game.game_id}: {e}")
            game_stats.errors += 1
            self.stats.error_details.append(f"game={game.game_id}: {str(e)[:200]}")

        logger.info(
            f"  Completed: {game_stats.players_fetched} fetched, "
            f"{game_stats.players_inserted} inserted, {game_stats.players_updated} updated, "
            f"{game_stats.players_skipped} skipped"
        )

        return game_stats

    def ingest_all(self) -> IngestionStats:
        """Ingest boxscores for all finished games missing player_stats.

        Returns:
            IngestionStats with summary of the run
        """
        logger.info(f"Starting boxscore ingestion for season {self.season}")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        if self.use_mock:
            logger.info("[MOCK MODE] Using mock data instead of API")

        games = self._get_games_needing_boxscores()
        self.stats.total_games = len(games)

        if self.batch_size:
            games = games[: self.batch_size]
            logger.info(
                f"Batch size limit: processing {len(games)} of {self.stats.total_games} games"
            )

        self.stats.total_games_skipped = self.stats.total_games - len(games)
        logger.info(
            f"Found {self.stats.total_games} games needing boxscores, processing {len(games)}"
        )

        for i, game in enumerate(games):
            game_result = self._ingest_game(game)
            self.stats.add_game_stats(game_result)

            # Progress update every 10 games
            if (i + 1) % 10 == 0:
                progress_pct = (i + 1) / len(games) * 100
                logger.info(f"Progress: {i + 1}/{len(games)} games processed ({progress_pct:.0f}%)")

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
                "text": f":warning: *Boxscore Ingestion Failed*\n"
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
    """Main entry point for boxscore ingestion CLI."""
    parser = argparse.ArgumentParser(
        description="Ingest NBA per-game boxscore player stats from nba_api"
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
        "--batch-size",
        type=int,
        default=None,
        help="Max number of games to process (default: all)",
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=0.6,
        help="Seconds between API calls (default: 0.6)",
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
    logger.info("NBA BOXSCORE INGESTION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Season: {args.season}")
    logger.info("Data source: nba_api (BoxScoreTraditionalV2)")
    logger.info("=" * 60)

    ingester = BoxscoreIngester(
        season=args.season,
        dry_run=args.dry_run,
        use_mock=args.mock,
        batch_size=args.batch_size,
        interval_seconds=args.interval_seconds,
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
