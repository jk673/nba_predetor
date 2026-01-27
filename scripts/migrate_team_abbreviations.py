#!/usr/bin/env python3
"""
Migrate team abbreviations to canonical nba_api format.

This script:
1. Updates existing team abbreviations to nba_api format
2. Merges duplicate teams (moves players to canonical team, deletes duplicates)
3. Ensures all 30 NBA teams use consistent abbreviations

Usage:
    python -m scripts.migrate_team_abbreviations --dry-run  # Preview changes
    python -m scripts.migrate_team_abbreviations            # Apply changes
"""

import argparse
import logging
import os
import sys
from datetime import datetime

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Mapping from alternate abbreviations to canonical nba_api abbreviations
# Key: old abbreviation (case-insensitive), Value: canonical abbreviation
ABBREVIATION_MAPPING = {
    # These are the ones that may differ from legacy formats
    "gs": "gsw",      # Golden State Warriors (nba_api uses 'gsw')
    "sa": "sas",      # San Antonio Spurs (nba_api uses 'sas')
    "ny": "nyk",      # New York Knicks (nba_api uses 'nyk')
    "wsh": "was",     # Washington Wizards (nba_api uses 'was')
    "utah": "uta",    # Utah Jazz (nba_api uses 'uta')
    "no": "nop",      # New Orleans Pelicans (nba_api uses 'nop')
    "nj": "bkn",      # Brooklyn Nets (nba_api uses 'bkn')
}

# Full team name mapping for reference
TEAM_FULL_NAMES = {
    "atl": "Atlanta Hawks",
    "bos": "Boston Celtics",
    "nj": "Brooklyn Nets",
    "cha": "Charlotte Hornets",
    "chi": "Chicago Bulls",
    "cle": "Cleveland Cavaliers",
    "dal": "Dallas Mavericks",
    "den": "Denver Nuggets",
    "det": "Detroit Pistons",
    "gs": "Golden State Warriors",
    "hou": "Houston Rockets",
    "ind": "Indiana Pacers",
    "lac": "Los Angeles Clippers",
    "lal": "Los Angeles Lakers",
    "mem": "Memphis Grizzlies",
    "mia": "Miami Heat",
    "mil": "Milwaukee Bucks",
    "min": "Minnesota Timberwolves",
    "no": "New Orleans Pelicans",
    "ny": "New York Knicks",
    "okc": "Oklahoma City Thunder",
    "orl": "Orlando Magic",
    "phi": "Philadelphia 76ers",
    "phx": "Phoenix Suns",
    "por": "Portland Trail Blazers",
    "sa": "San Antonio Spurs",
    "sac": "Sacramento Kings",
    "tor": "Toronto Raptors",
    "utah": "Utah Jazz",
    "wsh": "Washington Wizards",
}


def get_canonical_abbr(abbr: str) -> str:
    """Get the canonical API abbreviation for a team."""
    abbr_lower = abbr.lower().strip()
    return ABBREVIATION_MAPPING.get(abbr_lower, abbr_lower)


def migrate_team_abbreviations(database_url: str, dry_run: bool = False) -> dict:
    """
    Migrate team abbreviations to match nba_api format.

    Returns:
        Dictionary with migration statistics
    """
    engine = create_engine(database_url, echo=False)
    Session = sessionmaker(bind=engine)
    session = Session()

    stats = {
        "teams_updated": 0,
        "teams_merged": 0,
        "players_moved": 0,
        "roster_history_updated": 0,
        "injuries_updated": 0,
        "player_season_stats_updated": 0,
        "duplicate_teams_deleted": 0,
        "errors": [],
    }

    try:
        # Step 1: Get all teams
        result = session.execute(text("SELECT id, team_id, name, abbreviation FROM teams ORDER BY id"))
        teams = result.fetchall()

        logger.info(f"Found {len(teams)} teams in database")

        # Build mapping of abbreviation -> team records
        abbr_to_teams: dict[str, list] = {}
        for team in teams:
            abbr = (team.abbreviation or "").lower()
            if abbr:
                if abbr not in abbr_to_teams:
                    abbr_to_teams[abbr] = []
                abbr_to_teams[abbr].append(team)

        # Step 2: Identify teams needing abbreviation update
        for old_abbr, canonical_abbr in ABBREVIATION_MAPPING.items():
            old_teams = abbr_to_teams.get(old_abbr, [])
            canonical_teams = abbr_to_teams.get(canonical_abbr, [])

            if not old_teams and not canonical_teams:
                continue

            logger.info(f"Processing {old_abbr.upper()} -> {canonical_abbr.upper()}")

            if old_teams and canonical_teams:
                # Both exist - keep the older one (likely has better metadata), merge the newer duplicate
                # Sort by id to get the older one first
                old_team = old_teams[0]  # This is the one with old abbreviation (e.g., GSW)
                duplicate_team = canonical_teams[0]  # This is the duplicate created later (e.g., GS)

                logger.info(f"  Keeping team id={old_team.id} ({old_abbr.upper()}), merging duplicate id={duplicate_team.id} ({canonical_abbr.upper()})")

                if not dry_run:
                    # Move players from duplicate to original
                    result = session.execute(
                        text("UPDATE players SET team_id = :keep_id WHERE team_id = :dup_id"),
                        {"keep_id": old_team.id, "dup_id": duplicate_team.id}
                    )
                    stats["players_moved"] += result.rowcount

                    # Update roster_history from duplicate to original
                    result = session.execute(
                        text("UPDATE roster_history SET team_id = :keep_id, team_abbr = :new_abbr WHERE team_id = :dup_id"),
                        {"keep_id": old_team.id, "new_abbr": canonical_abbr, "dup_id": duplicate_team.id}
                    )
                    stats["roster_history_updated"] += result.rowcount

                    # Update standings
                    session.execute(
                        text("UPDATE standings SET team_id = :keep_id WHERE team_id = :dup_id"),
                        {"keep_id": old_team.id, "dup_id": duplicate_team.id}
                    )

                    # Update elo_ratings
                    session.execute(
                        text("UPDATE elo_ratings SET team_id = :keep_id WHERE team_id = :dup_id"),
                        {"keep_id": old_team.id, "dup_id": duplicate_team.id}
                    )

                    # Update games home_team_id
                    session.execute(
                        text("UPDATE games SET home_team_id = :keep_id WHERE home_team_id = :dup_id"),
                        {"keep_id": old_team.id, "dup_id": duplicate_team.id}
                    )

                    # Update games away_team_id
                    session.execute(
                        text("UPDATE games SET away_team_id = :keep_id WHERE away_team_id = :dup_id"),
                        {"keep_id": old_team.id, "dup_id": duplicate_team.id}
                    )

                    # Delete duplicate team
                    session.execute(
                        text("DELETE FROM teams WHERE id = :dup_id"),
                        {"dup_id": duplicate_team.id}
                    )
                    stats["duplicate_teams_deleted"] += 1

                    # Update the kept team's abbreviation to canonical form
                    session.execute(
                        text("UPDATE teams SET abbreviation = :abbr, team_id = :team_id WHERE id = :id"),
                        {
                            "abbr": canonical_abbr.upper(),
                            "team_id": canonical_abbr,
                            "id": old_team.id
                        }
                    )

                    # Update roster_history for the kept team
                    result = session.execute(
                        text("UPDATE roster_history SET team_abbr = :new_abbr WHERE team_id = :team_id"),
                        {"new_abbr": canonical_abbr, "team_id": old_team.id}
                    )
                    stats["roster_history_updated"] += result.rowcount

                stats["teams_merged"] += 1
                stats["teams_updated"] += 1

            elif old_teams:
                # Only old abbreviation exists, just update it
                for old_team in old_teams:
                    logger.info(f"  Updating team id={old_team.id}: {old_abbr.upper()} -> {canonical_abbr.upper()}")

                    if not dry_run:
                        session.execute(
                            text("UPDATE teams SET abbreviation = :abbr, team_id = :team_id WHERE id = :id"),
                            {
                                "abbr": canonical_abbr.upper(),
                                "team_id": canonical_abbr,
                                "id": old_team.id
                            }
                        )

                        # Update roster_history team_abbr
                        result = session.execute(
                            text("UPDATE roster_history SET team_abbr = :new_abbr WHERE team_id = :team_id"),
                            {"new_abbr": canonical_abbr, "team_id": old_team.id}
                        )
                        stats["roster_history_updated"] += result.rowcount

                    stats["teams_updated"] += 1

        # Step 3: Update injuries table team_abbr
        for old_abbr, canonical_abbr in ABBREVIATION_MAPPING.items():
            if not dry_run:
                result = session.execute(
                    text("UPDATE injuries SET team_abbr = :new_abbr WHERE LOWER(team_abbr) = :old_abbr"),
                    {"new_abbr": canonical_abbr, "old_abbr": old_abbr}
                )
                stats["injuries_updated"] += result.rowcount

        # Step 4: Update player_season_stats table team_abbr
        for old_abbr, canonical_abbr in ABBREVIATION_MAPPING.items():
            if not dry_run:
                result = session.execute(
                    text("UPDATE player_season_stats SET team_abbr = :new_abbr WHERE LOWER(team_abbr) = :old_abbr"),
                    {"new_abbr": canonical_abbr, "old_abbr": old_abbr}
                )
                stats["player_season_stats_updated"] += result.rowcount

        # Step 5: Normalize all team abbreviations to uppercase
        if not dry_run:
            session.execute(text("UPDATE teams SET abbreviation = UPPER(abbreviation)"))

        if not dry_run:
            session.commit()
            logger.info("Migration committed successfully")
        else:
            session.rollback()
            logger.info("[DRY-RUN] No changes made")

    except Exception as e:
        session.rollback()
        logger.error(f"Migration failed: {e}")
        stats["errors"].append(str(e))
        raise
    finally:
        session.close()

    return stats


def main():
    parser = argparse.ArgumentParser(description="Migrate team abbreviations to nba_api format")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview changes without applying them",
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL", "sqlite:///./nba_predictor.db"),
        help="Database URL",
    )

    args = parser.parse_args()

    logger.info("=" * 60)
    logger.info("TEAM ABBREVIATION MIGRATION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Mode: {'DRY-RUN' if args.dry_run else 'APPLY'}")
    logger.info("=" * 60)

    try:
        stats = migrate_team_abbreviations(args.database_url, args.dry_run)

        logger.info("=" * 60)
        logger.info("MIGRATION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Teams updated:              {stats['teams_updated']}")
        logger.info(f"Teams merged:               {stats['teams_merged']}")
        logger.info(f"Players moved:              {stats['players_moved']}")
        logger.info(f"Roster history updated:     {stats['roster_history_updated']}")
        logger.info(f"Injuries updated:           {stats['injuries_updated']}")
        logger.info(f"Player season stats updated: {stats['player_season_stats_updated']}")
        logger.info(f"Duplicate teams deleted:    {stats['duplicate_teams_deleted']}")

        if stats["errors"]:
            logger.error(f"Errors: {stats['errors']}")
            sys.exit(1)

        sys.exit(0)

    except Exception as e:
        logger.error(f"Migration failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
