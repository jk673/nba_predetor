#!/usr/bin/env python3
"""
Backfill Elo ratings from existing game data.

This script processes completed games chronologically and calculates
Elo ratings for each team based on game results.

Usage:
    python -m scripts.backfill_elo [--season YEAR] [--dry-run] [--verbose]

Example:
    python -m scripts.backfill_elo --season 2025 --dry-run
    python -m scripts.backfill_elo --season 2025
"""

import argparse
import logging
import sys
from dataclasses import dataclass
from datetime import datetime

from src.db.repository import DatabaseRepository
from src.db.schema import GameRecord
from src.elo.engine import EloEngine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


@dataclass
class BackfillStats:
    """Statistics for Elo backfill operation."""

    games_processed: int = 0
    games_skipped: int = 0
    errors: int = 0
    teams_with_ratings: int = 0


def get_completed_games(repo: DatabaseRepository, season: int) -> list[GameRecord]:
    """
    Get all completed games for a season, ordered chronologically.

    Args:
        repo: Database repository
        season: Season year (e.g., 2025 for 2025-26 season)

    Returns:
        List of completed GameRecord objects, ordered by date
    """
    session = repo.get_session()
    try:
        games = (
            session.query(GameRecord)
            .filter(
                GameRecord.season == season,
                GameRecord.status.in_(["Finished", "After Over Time"]),
            )
            .order_by(GameRecord.date)
            .all()
        )
        return games
    finally:
        session.close()


def backfill_elo_ratings(
    season: int,
    dry_run: bool = False,
    verbose: bool = False,
) -> BackfillStats:
    """
    Backfill Elo ratings from existing game data.

    Process:
    1. Initialize all teams at default Elo (1500)
    2. Process completed games chronologically
    3. Update Elo ratings after each game

    Args:
        season: Season year to process
        dry_run: If True, don't write to database
        verbose: Enable verbose logging

    Returns:
        BackfillStats with operation summary
    """
    stats = BackfillStats()

    # Create repository and engine
    repo = DatabaseRepository()
    engine = EloEngine(
        db_repo=repo,
        initial_rating=1500.0,
        k_factor=20.0,
        home_advantage=100.0,
        use_mov=True,
    )

    # Step 1: Initialize season ratings
    logger.info(f"Initializing Elo ratings for season {season}...")

    if not dry_run:
        ratings = engine.reset_season_ratings(
            season=season,
            carry_over_pct=0.0,  # Start fresh, no carry-over
            force_reset=True,
        )
        stats.teams_with_ratings = len(ratings)
        logger.info(f"Initialized {len(ratings)} teams with default rating 1500.0")
    else:
        logger.info("[DRY-RUN] Would initialize all teams with rating 1500.0")

    # Step 2: Get all completed games
    logger.info(f"Fetching completed games for season {season}...")
    games = get_completed_games(repo, season)
    logger.info(f"Found {len(games)} completed games")

    if not games:
        logger.warning("No completed games found, nothing to process")
        return stats

    # Step 3: Process games chronologically
    logger.info("Processing games chronologically...")

    current_date = None
    games_on_date = 0

    for game in games:
        try:
            # Log progress by date
            game_date = game.date.date() if hasattr(game.date, "date") else game.date
            if game_date != current_date:
                if current_date is not None and verbose:
                    logger.info(f"  {current_date}: processed {games_on_date} games")
                current_date = game_date
                games_on_date = 0

            # Skip games without scores
            if game.home_score is None or game.away_score is None:
                logger.warning(f"Skipping game {game.game_id}: missing scores")
                stats.games_skipped += 1
                continue

            if dry_run:
                if verbose:
                    logger.debug(
                        f"[DRY-RUN] Would update: {game.game_id} "
                        f"(Home: {game.home_score}, Away: {game.away_score})"
                    )
                stats.games_processed += 1
                games_on_date += 1
                continue

            # Update Elo ratings
            new_home, new_away = engine.update_ratings(
                home_team_id=game.home_team_id,
                away_team_id=game.away_team_id,
                home_score=game.home_score,
                away_score=game.away_score,
                season=season,
                game_id=game.id,
            )

            if verbose:
                logger.debug(
                    f"  {game.game_id}: Home {new_home:.1f}, Away {new_away:.1f}"
                )

            stats.games_processed += 1
            games_on_date += 1

        except Exception as e:
            logger.error(f"Error processing game {game.game_id}: {e}")
            stats.errors += 1

    # Log final date
    if current_date is not None and verbose:
        logger.info(f"  {current_date}: processed {games_on_date} games")

    return stats


def print_current_ratings(repo: DatabaseRepository, season: int, top_n: int = 10) -> None:
    """Print top/bottom teams by Elo rating."""
    from src.db.schema import TeamEloRecord, TeamRecord

    session = repo.get_session()
    try:
        # Get all team Elo ratings for the season with team names
        results = (
            session.query(TeamEloRecord, TeamRecord.name)
            .join(TeamRecord, TeamEloRecord.team_id == TeamRecord.id)
            .filter(TeamEloRecord.season == season)
            .order_by(TeamEloRecord.elo_rating.desc())
            .all()
        )

        if not results:
            logger.info("No Elo ratings found for this season")
            return

        print("\n" + "=" * 50)
        print(f"ELO RATINGS - SEASON {season}-{season + 1 - 2000}")
        print("=" * 50)

        print(f"\nTop {top_n} Teams:")
        print("-" * 40)
        for i, (elo_record, team_name) in enumerate(results[:top_n], 1):
            print(f"{i:2}. {team_name:25} {elo_record.elo_rating:7.1f}")

        print(f"\nBottom {top_n} Teams:")
        print("-" * 40)
        for i, (elo_record, team_name) in enumerate(results[-top_n:], len(results) - top_n + 1):
            print(f"{i:2}. {team_name:25} {elo_record.elo_rating:7.1f}")

        print("=" * 50)

    finally:
        session.close()


def main():
    """Main entry point for Elo backfill script."""
    parser = argparse.ArgumentParser(
        description="Backfill Elo ratings from existing game data"
    )
    parser.add_argument(
        "--season",
        type=int,
        default=2025,
        help="Season year to process (default: 2025 for 2025-26 season)",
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
    parser.add_argument(
        "--show-ratings",
        action="store_true",
        help="Show final ratings after backfill",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    print("=" * 60)
    print("ELO RATING BACKFILL")
    print(f"Timestamp: {datetime.now().isoformat()}")
    print(f"Season: {args.season}-{args.season + 1 - 2000}")
    if args.dry_run:
        print("Mode: DRY-RUN (no database changes)")
    print("=" * 60)

    # Run backfill
    stats = backfill_elo_ratings(
        season=args.season,
        dry_run=args.dry_run,
        verbose=args.verbose,
    )

    # Print summary
    print("\n" + "=" * 60)
    print("BACKFILL SUMMARY")
    print("=" * 60)
    print(f"Games processed:     {stats.games_processed}")
    print(f"Games skipped:       {stats.games_skipped}")
    print(f"Errors:              {stats.errors}")
    print(f"Teams with ratings:  {stats.teams_with_ratings}")
    print("=" * 60)

    if args.dry_run:
        print("\n[DRY-RUN MODE] No changes were made to the database.")

    # Show ratings if requested
    if args.show_ratings and not args.dry_run:
        repo = DatabaseRepository()
        print_current_ratings(repo, args.season)

    # Exit with error if there were errors
    if stats.errors > 0:
        logger.error(f"Backfill completed with {stats.errors} errors")
        sys.exit(1)

    logger.info("Backfill completed successfully")
    sys.exit(0)


if __name__ == "__main__":
    main()
