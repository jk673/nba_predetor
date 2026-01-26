#!/usr/bin/env python3
"""
Migration script to fix standings table team_id values.

The standings table currently stores API team_ids (e.g., 2565, 2566) instead of
internal database team IDs (teams.id). This script migrates the data to use
the correct internal team IDs.

Usage:
    python -m scripts.migrate_standings_team_id [--dry-run]
"""

import argparse
import logging
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def get_api_id_to_internal_id_mapping(session) -> dict[int, int]:
    """
    Build a mapping from API team_id to internal teams.id.

    Returns:
        Dict mapping API team_id (int) -> internal teams.id (int)
    """
    mapping = {}

    # Query all teams
    result = session.execute(text("SELECT id, team_id, abbreviation FROM teams"))
    teams = result.fetchall()

    for team_id, external_id, abbreviation in teams:
        # If external_id is numeric, it's an API ID
        try:
            api_id = int(external_id)
            mapping[api_id] = team_id
            logger.debug(f"Mapped API ID {api_id} -> internal ID {team_id} ({abbreviation})")
        except (ValueError, TypeError):
            # Non-numeric external_id (e.g., 'gs', 'nj'), skip
            logger.debug(
                f"Skipping non-numeric team_id: {external_id} for internal ID {team_id}"
            )
            continue

    return mapping


def migrate_standings(session, mapping: dict[int, int], dry_run: bool = False) -> dict:
    """
    Migrate standings table team_id values.

    Args:
        session: Database session
        mapping: API team_id -> internal team.id mapping
        dry_run: If True, don't commit changes

    Returns:
        Stats dict with counts
    """
    stats = {
        "updated": 0,
        "skipped_already_correct": 0,
        "skipped_no_mapping": 0,
        "errors": 0,
    }

    # Get all standings with their team_id values
    result = session.execute(
        text("SELECT id, team_id FROM standings ORDER BY id")
    )
    standings = result.fetchall()

    logger.info(f"Found {len(standings)} standings records to process")

    for standing_id, current_team_id in standings:
        if current_team_id is None:
            stats["errors"] += 1
            continue

        # Check if current_team_id is already correct (internal ID exists in teams.id)
        check_result = session.execute(
            text("SELECT 1 FROM teams WHERE id = :team_id"),
            {"team_id": current_team_id},
        )
        if check_result.fetchone():
            # Already using internal ID
            stats["skipped_already_correct"] += 1
            continue

        # Try to find mapping from API ID to internal ID
        if current_team_id in mapping:
            new_team_id = mapping[current_team_id]
            if not dry_run:
                session.execute(
                    text("UPDATE standings SET team_id = :new_id WHERE id = :id"),
                    {"new_id": new_team_id, "id": standing_id},
                )
            logger.debug(
                f"Updated standings id={standing_id}: team_id {current_team_id} -> {new_team_id}"
            )
            stats["updated"] += 1
        else:
            logger.warning(
                f"No mapping found for API team_id {current_team_id} in standings id={standing_id}"
            )
            stats["skipped_no_mapping"] += 1

    if not dry_run:
        session.commit()
        logger.info("Changes committed to database")
    else:
        logger.info("[DRY-RUN] No changes committed")

    return stats


def main():
    parser = argparse.ArgumentParser(
        description="Migrate standings table team_id to use internal IDs"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be done without making changes",
    )
    parser.add_argument(
        "--database",
        default="sqlite:///nba_predictor.db",
        help="Database URL (default: sqlite:///nba_predictor.db)",
    )
    args = parser.parse_args()

    logger.info("=" * 60)
    logger.info("STANDINGS TEAM_ID MIGRATION")
    logger.info("=" * 60)

    if args.dry_run:
        logger.info("[DRY-RUN MODE]")

    engine = create_engine(args.database, echo=False)
    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        # Build mapping
        logger.info("Building API ID -> internal ID mapping...")
        mapping = get_api_id_to_internal_id_mapping(session)
        logger.info(f"Found {len(mapping)} mappable teams")

        if not mapping:
            logger.error("No mappings found! Check if teams table has API IDs")
            sys.exit(1)

        # Log mapping for verification
        logger.info("Mapping preview:")
        for api_id, internal_id in sorted(mapping.items())[:5]:
            logger.info(f"  API ID {api_id} -> internal ID {internal_id}")
        if len(mapping) > 5:
            logger.info(f"  ... and {len(mapping) - 5} more")

        # Perform migration
        logger.info("Migrating standings...")
        stats = migrate_standings(session, mapping, dry_run=args.dry_run)

        # Report
        logger.info("=" * 60)
        logger.info("MIGRATION RESULTS")
        logger.info("=" * 60)
        logger.info(f"Updated:                 {stats['updated']}")
        logger.info(f"Skipped (already OK):    {stats['skipped_already_correct']}")
        logger.info(f"Skipped (no mapping):    {stats['skipped_no_mapping']}")
        logger.info(f"Errors:                  {stats['errors']}")
        logger.info("=" * 60)

        if stats["updated"] > 0 and not args.dry_run:
            logger.info("Migration completed successfully!")
        elif stats["updated"] > 0 and args.dry_run:
            logger.info("Run without --dry-run to apply changes")
        else:
            logger.info("No changes needed")

    except Exception as e:
        logger.error(f"Migration failed: {e}")
        session.rollback()
        sys.exit(1)
    finally:
        session.close()


if __name__ == "__main__":
    main()
