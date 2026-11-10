"""
Rest and back-to-back game feature extraction.
"""

import logging
from datetime import date, datetime

from ..db.repository import DatabaseRepository

logger = logging.getLogger(__name__)


class RestAdvantageExtractor:
    """
    Extract rest advantage features.

    Analyzes days of rest and back-to-back game situations.
    """

    def __init__(self, db_repo: DatabaseRepository | None = None):
        """
        Initialize rest advantage extractor.

        Args:
            db_repo: Database repository for accessing game schedules
        """
        self.db_repo = db_repo or DatabaseRepository()

    def get_days_since_last_game(
        self, team_id: int, current_date: date | datetime, season: int
    ) -> int:
        """
        Get number of days since team's last game.

        Args:
            team_id: Team ID
            current_date: Current game date
            season: Season year

        Returns:
            Number of days since last game (0 if back-to-back)
        """
        try:
            current_date = (
                current_date.date() if isinstance(current_date, datetime) else current_date
            )
            games = self.db_repo.get_team_games(team_id, season, before_date=current_date)

            # Find most recent game before current_date
            previous_games = [g for g in games if g.is_completed]

            if not previous_games:
                return 7  # Default: well-rested

            last_game = max(previous_games, key=lambda g: g.game_date)
            days_rest = (current_date - last_game.game_date).days - 1

            return days_rest

        except Exception as e:
            logger.error(f"Failed to get days since last game for team {team_id}: {e}")
            return 3  # Default: moderate rest

    def is_back_to_back(self, team_id: int, current_date: date | datetime, season: int) -> bool:
        """
        Check if team is playing on consecutive days (back-to-back).

        Args:
            team_id: Team ID
            current_date: Current game date
            season: Season year

        Returns:
            True if back-to-back game situation
        """
        days_rest = self.get_days_since_last_game(team_id, current_date, season)
        return days_rest == 0

    def extract_features(
        self,
        home_team_id: int,
        away_team_id: int,
        game_date: datetime,
        season: int,
    ) -> dict:
        """
        Extract rest advantage features for a matchup.

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            game_date: Game date
            season: Season year

        Returns:
            Dictionary of rest features
        """
        home_rest = self.get_days_since_last_game(home_team_id, game_date, season)
        away_rest = self.get_days_since_last_game(away_team_id, game_date, season)

        home_b2b = self.is_back_to_back(home_team_id, game_date, season)
        away_b2b = self.is_back_to_back(away_team_id, game_date, season)

        # Rest advantage: positive means home team more rested
        rest_advantage = home_rest - away_rest

        logger.debug(
            f"Rest: Home {home_rest} days, Away {away_rest} days, "
            f"Home B2B: {home_b2b}, Away B2B: {away_b2b}"
        )

        return {
            "rest_days_home": home_rest,
            "rest_days_away": away_rest,
            "rest_advantage": rest_advantage,
            "is_back_to_back_home": home_b2b,
            "is_back_to_back_away": away_b2b,
        }
