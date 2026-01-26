#!/usr/bin/env python3
"""
Initialize team Elo ratings for a new NBA season.

This script initializes Elo ratings for all 30 NBA teams for a specified season.
It supports carry-over from the previous season or starting fresh at the default
rating (1500).

Acceptance Criteria:
- [E1] All 30 teams initialized with Elo ratings
- [E2] Carry-over formula: new = prev * 0.75 + 1500 * 0.25
- [E3] Teams without previous data get default rating (1500)
- [E4] Idempotent - safe to run multiple times without force
- [E5] Force-reset option to overwrite existing data

Usage:
    # Initialize 2024 season with carry-over from 2023
    python -m scripts.init_elo --season 2024

    # Initialize without carry-over (all teams get 1500)
    python -m scripts.init_elo --season 2024 --no-carryover

    # Force reset existing data
    python -m scripts.init_elo --season 2024 --force-reset

    # Dry run (no database changes)
    python -m scripts.init_elo --season 2024 --dry-run
"""

import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import date, datetime
from typing import Any

from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.elo.initializer import EloInitializer

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


# Expected number of NBA teams
EXPECTED_TEAM_COUNT = 30


def get_current_season() -> int:
    """
    Determine the current NBA season year.

    NBA seasons span two calendar years (e.g., 2024-25 season starts Oct 2024).
    We use the start year as the season identifier.
    """
    today = date.today()
    # NBA season starts in October
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


def format_season_display(season: int) -> str:
    """Format season year for display (e.g., 2024 -> '2024-25')."""
    return f"{season}-{str(season + 1)[-2:]}"


def main():
    """Main entry point for Elo initialization script."""
    parser = argparse.ArgumentParser(
        description="Initialize team Elo ratings for a new NBA season",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Initialize current season with carry-over
  python -m scripts.init_elo

  # Initialize specific season
  python -m scripts.init_elo --season 2024

  # Initialize without carry-over (all teams get 1500)
  python -m scripts.init_elo --season 2024 --no-carryover

  # Force reset existing data
  python -m scripts.init_elo --season 2024 --force-reset

  # Preview changes without writing to database
  python -m scripts.init_elo --season 2024 --dry-run
        """,
    )
    parser.add_argument(
        "--season",
        type=int,
        default=None,
        help="Season year to initialize (e.g., 2024). Defaults to current season.",
    )
    parser.add_argument(
        "--no-carryover",
        action="store_true",
        help="Initialize all teams with default Elo (1500) instead of carrying over from previous season",
    )
    parser.add_argument(
        "--force-reset",
        action="store_true",
        help="Overwrite existing Elo ratings for the season",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without writing to database",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose (debug) logging",
    )
    parser.add_argument(
        "--json-output",
        action="store_true",
        help="Output results in JSON format",
    )

    args = parser.parse_args()

    # Configure logging
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Determine season
    season = args.season or get_current_season()
    season_display = format_season_display(season)

    # Log startup
    if not args.json_output:
        logger.info("=" * 60)
        logger.info("NBA ELO INITIALIZATION")
        logger.info(f"Timestamp: {datetime.now().isoformat()}")
        logger.info(f"Season: {season_display} ({season})")
        logger.info(f"Mode: {'Carry-over' if not args.no_carryover else 'Fresh start'}")
        if args.force_reset:
            logger.info("Force reset: ENABLED")
        if args.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")
        logger.info("=" * 60)

    try:
        # Initialize repository and initializer
        repo = DatabaseRepository()
        session = repo.get_session()

        try:
            initializer = EloInitializer(session)

            # Check team count before proceeding
            teams = initializer._fetch_all_teams()
            if len(teams) == 0:
                logger.error("No teams found in database. Run team data collection first.")
                sys.exit(1)

            if len(teams) != EXPECTED_TEAM_COUNT:
                logger.warning(
                    f"Expected {EXPECTED_TEAM_COUNT} teams, found {len(teams)}. "
                    "Some teams may be missing."
                )

            # Run initialization
            result = initializer.initialize_season(
                season=season,
                use_carryover=not args.no_carryover,
                force_reset=args.force_reset,
                dry_run=args.dry_run,
            )

            # Output results
            if args.json_output:
                output = {
                    "status": "success",
                    "season": season,
                    "season_display": season_display,
                    "teams_initialized": result.teams_initialized,
                    "teams_with_carryover": result.teams_with_carryover,
                    "teams_with_default": result.teams_with_default,
                    "dry_run": args.dry_run,
                }
                print(json.dumps(output, indent=2))
            else:
                # Log summary
                logger.info("=" * 60)
                logger.info("INITIALIZATION SUMMARY")
                logger.info("=" * 60)
                logger.info(f"Season: {season_display}")
                logger.info(f"Teams initialized:       {result.teams_initialized}")
                logger.info(f"  - With carry-over:     {result.teams_with_carryover}")
                logger.info(f"  - With default (1500): {result.teams_with_default}")
                logger.info("=" * 60)

                # Show sample ratings if verbose
                if args.verbose and result.ratings:
                    logger.info("Sample ratings:")
                    for team in teams[:5]:
                        if team.id in result.ratings:
                            logger.info(
                                f"  {team.abbreviation}: {result.ratings[team.id]:.1f}"
                            )

                if args.dry_run:
                    logger.info("[DRY-RUN] No changes were made to the database")
                else:
                    logger.info("Initialization completed successfully")

            # Verify results
            if result.teams_initialized == 0 and not args.dry_run:
                logger.warning(
                    "No teams were initialized. "
                    "Use --force-reset to overwrite existing data."
                )
                sys.exit(0)

            sys.exit(0)

        finally:
            session.close()

    except Exception as e:
        logger.error(f"Initialization failed: {e}")
        if args.json_output:
            output = {
                "status": "error",
                "error": str(e),
            }
            print(json.dumps(output, indent=2))
        sys.exit(1)


if __name__ == "__main__":
    main()
