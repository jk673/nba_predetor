"""
[NBA11-105] Validation SQL queries module.

Provides queries for:
- Duplicate match_id detection
- Expected vs actual game count comparison
- Data integrity checks
"""

import logging
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.db.schema import GameRecord

logger = logging.getLogger(__name__)


class ValidationQueries:
    """
    Executes validation queries against the NBA database.

    Provides methods for detecting data quality issues:
    - Duplicate games (same game_id appearing multiple times)
    - Missing games (expected vs actual count mismatch)
    - Data integrity violations
    """

    def __init__(self, session: Session):
        """
        Initialize with database session.

        Args:
            session: SQLAlchemy database session
        """
        self.session = session

    def find_duplicate_games(
        self, target_date: date | None = None, season: int | None = None
    ) -> list[dict[str, Any]]:
        """
        Find duplicate game_id entries in the games table.

        Uses GROUP BY game_id HAVING COUNT(*) > 1 pattern.

        Args:
            target_date: Optional date to filter by (checks games on this date)
            season: Optional season to filter by

        Returns:
            List of dicts with duplicate game info:
            [{"game_id": int, "count": int, "game_date": datetime}, ...]
        """
        try:
            query = (
                self.session.query(
                    GameRecord.game_id,
                    func.count(GameRecord.game_id).label("count"),
                    func.min(GameRecord.game_date).label("game_date"),
                )
                .group_by(GameRecord.game_id)
                .having(func.count(GameRecord.game_id) > 1)
            )

            if target_date:
                query = query.filter(func.date(GameRecord.game_date) == target_date)

            if season:
                query = query.filter(GameRecord.season == season)

            results = query.all()

            duplicates = [
                {"game_id": r.game_id, "count": r.count, "game_date": r.game_date} for r in results
            ]

            logger.debug(f"Found {len(duplicates)} duplicate game_ids")
            return duplicates

        except SQLAlchemyError as e:
            logger.error(f"Error finding duplicate games: {e}")
            raise

    def count_games_by_date(self, target_date: date) -> int:
        """
        Count total games collected for a specific date.

        Args:
            target_date: Date to count games for

        Returns:
            Number of games on the target date
        """
        try:
            count = (
                self.session.query(GameRecord)
                .filter(func.date(GameRecord.game_date) == target_date)
                .count()
            )

            logger.debug(f"Found {count} games for {target_date}")
            return count

        except SQLAlchemyError as e:
            logger.error(f"Error counting games by date: {e}")
            raise

    def compare_game_counts(self, target_date: date, expected_count: int) -> dict[str, Any]:
        """
        Compare expected vs actual game counts for a date.

        Args:
            target_date: Date to check
            expected_count: Expected number of games from schedule/API

        Returns:
            Dict with comparison result:
            {
                "date": date,
                "expected": int,
                "actual": int,
                "difference": int,
                "status": "ok" | "missing" | "extra"
            }
        """
        try:
            actual_count = self.count_games_by_date(target_date)
            difference = actual_count - expected_count

            if difference == 0:
                status = "ok"
            elif difference < 0:
                status = "missing"
            else:
                status = "extra"

            result = {
                "date": target_date,
                "expected": expected_count,
                "actual": actual_count,
                "difference": difference,
                "status": status,
            }

            logger.info(
                f"Game count comparison for {target_date}: "
                f"expected={expected_count}, actual={actual_count}, status={status}"
            )

            return result

        except SQLAlchemyError as e:
            logger.error(f"Error comparing game counts: {e}")
            raise

    def get_daily_game_stats(self, target_date: date) -> dict[str, Any]:
        """
        Get detailed statistics for games on a specific date.

        Args:
            target_date: Date to get stats for

        Returns:
            Dict with game statistics:
            {
                "date": date,
                "total_games": int,
                "completed_games": int,
                "incomplete_games": int,
                "unique_teams": int
            }
        """
        try:
            games = (
                self.session.query(GameRecord)
                .filter(func.date(GameRecord.game_date) == target_date)
                .all()
            )

            total = len(games)
            completed = sum(1 for g in games if g.is_completed)
            incomplete = total - completed

            # Count unique teams
            team_ids = set()
            for game in games:
                team_ids.add(game.home_team_id)
                team_ids.add(game.away_team_id)

            return {
                "date": target_date,
                "total_games": total,
                "completed_games": completed,
                "incomplete_games": incomplete,
                "unique_teams": len(team_ids),
            }

        except SQLAlchemyError as e:
            logger.error(f"Error getting daily game stats: {e}")
            raise

    def find_orphaned_games(self) -> list[dict[str, Any]]:
        """
        Find games with missing team references.

        Returns:
            List of games with invalid home_team_id or away_team_id
        """
        try:
            # Raw SQL for left join check
            # Note: Join on teams.id (Integer PK), not teams.team_id (String external ID)
            # games.home_team_id and games.away_team_id are Integer FKs to teams.id
            sql = text("""
                SELECT g.game_id, g.home_team_id, g.away_team_id, g.date
                FROM games g
                LEFT JOIN teams ht ON g.home_team_id = ht.id
                LEFT JOIN teams at ON g.away_team_id = at.id
                WHERE ht.id IS NULL OR at.id IS NULL
            """)

            result = self.session.execute(sql)
            orphaned = [
                {
                    "game_id": row.game_id,
                    "home_team_id": row.home_team_id,
                    "away_team_id": row.away_team_id,
                    "game_date": row.date,
                }
                for row in result
            ]

            logger.debug(f"Found {len(orphaned)} orphaned games")
            return orphaned

        except SQLAlchemyError as e:
            logger.error(f"Error finding orphaned games: {e}")
            raise

    def check_data_freshness(self, max_age_hours: int = 24) -> dict[str, Any]:
        """
        Check if data has been updated within the expected timeframe.

        Args:
            max_age_hours: Maximum acceptable hours since last update

        Returns:
            Dict with freshness info:
            {
                "last_update": datetime,
                "age_hours": float,
                "is_stale": bool
            }
        """
        try:
            latest_game = (
                self.session.query(GameRecord).order_by(GameRecord.updated_at.desc()).first()
            )

            if not latest_game:
                return {"last_update": None, "age_hours": -1, "is_stale": True}

            now = datetime.utcnow()
            age = (now - latest_game.updated_at).total_seconds() / 3600

            return {
                "last_update": latest_game.updated_at,
                "age_hours": round(age, 2),
                "is_stale": age > max_age_hours,
            }

        except SQLAlchemyError as e:
            logger.error(f"Error checking data freshness: {e}")
            raise

    def get_season_summary(self, season: int) -> dict[str, Any]:
        """
        Get summary statistics for a season.

        Args:
            season: Season year to summarize

        Returns:
            Dict with season summary statistics
        """
        try:
            games = self.session.query(GameRecord).filter(GameRecord.season == season).all()

            total = len(games)
            completed = sum(1 for g in games if g.is_completed)

            # Date range
            dates = [g.game_date for g in games]
            min_date = min(dates) if dates else None
            max_date = max(dates) if dates else None

            return {
                "season": season,
                "total_games": total,
                "completed_games": completed,
                "completion_rate": round(completed / total * 100, 2) if total > 0 else 0,
                "first_game_date": min_date,
                "last_game_date": max_date,
            }

        except SQLAlchemyError as e:
            logger.error(f"Error getting season summary: {e}")
            raise

    def check_data_completeness(self, target_date: date) -> list[dict[str, Any]]:
        """
        Check for completed games with missing score data.

        Finds games that have a "finished" status but are missing
        home_score or away_score values. These indicate data quality issues
        where the game completed but scores weren't properly recorded.

        Args:
            target_date: Date to check for incomplete data

        Returns:
            List of dicts with incomplete game info:
            [{"game_id": int, "date": date, "status": str,
              "home_score": int|None, "away_score": int|None}, ...]
        """
        # Status values that indicate a completed game (case-insensitive)
        COMPLETED_STATUSES = {
            "finished",
            "ft",
            "final",
            "after over time",
            "aot",
            "completed",
            "ended",
        }

        try:
            # Use ORM query for SQLite compatibility
            # GameRecord.date is already a Date column, use func.date for datetime comparison
            games = (
                self.session.query(GameRecord)
                .filter(func.date(GameRecord.date) == target_date)
                .filter((GameRecord.home_score.is_(None)) | (GameRecord.away_score.is_(None)))
                .all()
            )

            # Filter by completed status (case-insensitive)
            incomplete = []
            for game in games:
                if game.status and game.status.lower() in COMPLETED_STATUSES:
                    incomplete.append(
                        {
                            "game_id": game.game_id,
                            "date": game.game_date,
                            "status": game.status,
                            "home_score": game.home_score,
                            "away_score": game.away_score,
                        }
                    )

            logger.debug(f"Found {len(incomplete)} completed games with missing scores")
            return incomplete

        except SQLAlchemyError as e:
            logger.error(f"Error checking data completeness: {e}")
            raise
