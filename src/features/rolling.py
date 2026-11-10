"""
Rolling statistics feature extraction.
"""

import logging
from datetime import date

from ..db.repository import DatabaseRepository

logger = logging.getLogger(__name__)


class RollingStatsExtractor:
    """
    Extract rolling/moving average statistics features.

    Calculates recent form and performance trends.
    """

    def __init__(self, db_repo: DatabaseRepository | None = None):
        """
        Initialize rolling stats extractor.

        Args:
            db_repo: Database repository for accessing game history
        """
        self.db_repo = db_repo or DatabaseRepository()

    def calculate_rolling_win_rate(
        self,
        team_id: int,
        season: int,
        window: int = 10,
        before_date: date | None = None,
    ) -> float:
        """
        Calculate rolling win rate over recent games.

        Args:
            team_id: Team ID
            season: Season year
            window: Number of recent games to consider

        Returns:
            Win rate over the window (0.0 to 1.0)
        """
        try:
            games = self.db_repo.get_team_games(
                team_id, season, before_date=before_date or date.today()
            )
            completed_games = [g for g in games if g.is_completed]

            # Take most recent games
            recent_games = completed_games[-window:]

            if not recent_games:
                return 0.5  # Default neutral

            wins = 0
            for game in recent_games:
                if game.home_team_id == team_id:
                    if game.home_team_score > game.away_team_score:
                        wins += 1
                else:
                    if game.away_team_score > game.home_team_score:
                        wins += 1

            win_rate = wins / len(recent_games)

            logger.debug(
                f"Team {team_id}: {wins}/{len(recent_games)} wins in last {window} games, "
                f"win_rate={win_rate:.3f}"
            )

            return win_rate

        except Exception as e:
            logger.error(f"Failed to calculate rolling win rate for team {team_id}: {e}")
            return 0.5

    def calculate_rolling_point_diff(
        self,
        team_id: int,
        season: int,
        window: int = 10,
        before_date: date | None = None,
    ) -> float:
        """
        Calculate rolling average point differential.

        Args:
            team_id: Team ID
            season: Season year
            window: Number of recent games to consider

        Returns:
            Average point differential (positive = team scores more)
        """
        try:
            games = self.db_repo.get_team_games(
                team_id, season, before_date=before_date or date.today()
            )
            completed_games = [g for g in games if g.is_completed]

            # Take most recent games
            recent_games = completed_games[-window:]

            if not recent_games:
                return 0.0

            total_diff = 0.0
            for game in recent_games:
                if game.home_team_id == team_id:
                    diff = game.home_team_score - game.away_team_score
                else:
                    diff = game.away_team_score - game.home_team_score
                total_diff += diff

            avg_diff = total_diff / len(recent_games)

            logger.debug(
                f"Team {team_id}: avg point diff = {avg_diff:.2f} over last {window} games"
            )

            return avg_diff

        except Exception as e:
            logger.error(f"Failed to calculate rolling point diff for team {team_id}: {e}")
            return 0.0

    def extract_features(
        self,
        home_team_id: int,
        away_team_id: int,
        season: int,
        window: int = 10,
        before_date: date | None = None,
    ) -> dict:
        """
        Extract rolling statistics features for a matchup.

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            season: Season year
            window: Rolling window size

        Returns:
            Dictionary of rolling stats features
        """
        home_win_rate = self.calculate_rolling_win_rate(
            home_team_id, season, window, before_date=before_date
        )
        away_win_rate = self.calculate_rolling_win_rate(
            away_team_id, season, window, before_date=before_date
        )

        home_point_diff = self.calculate_rolling_point_diff(
            home_team_id, season, window, before_date=before_date
        )
        away_point_diff = self.calculate_rolling_point_diff(
            away_team_id, season, window, before_date=before_date
        )

        return {
            "rolling_win_rate_home": home_win_rate,
            "rolling_win_rate_away": away_win_rate,
            "rolling_win_rate_diff": home_win_rate - away_win_rate,
            "rolling_point_diff_home": home_point_diff,
            "rolling_point_diff_away": away_point_diff,
            "rolling_point_diff_advantage": home_point_diff - away_point_diff,
        }
