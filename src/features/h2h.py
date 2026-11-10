"""
Head-to-head (H2H) matchup feature extraction.
"""

import logging
from datetime import date

from ..db.repository import DatabaseRepository

logger = logging.getLogger(__name__)


class HeadToHeadExtractor:
    """
    Extract head-to-head matchup features.

    Analyzes historical performance between specific team pairs.
    """

    def __init__(self, db_repo: DatabaseRepository | None = None):
        """
        Initialize H2H feature extractor.

        Args:
            db_repo: Database repository for accessing historical games
        """
        self.db_repo = db_repo or DatabaseRepository()

    def calculate_h2h_advantage(
        self,
        team_a_id: int,
        team_b_id: int,
        season: int,
        lookback_games: int = 10,
        before_date: date | None = None,
    ) -> float:
        """
        Calculate head-to-head advantage for team A against team B.

        Args:
            team_a_id: Team A ID
            team_b_id: Team B ID
            season: Current season
            lookback_games: Number of recent H2H games to consider

        Returns:
            H2H advantage score (positive = team A advantage, negative = team B advantage)
        """
        try:
            # Get recent games between these teams
            team_a_games = self.db_repo.get_team_games(
                team_a_id, season, before_date=before_date or date.today()
            )

            # Filter for H2H matchups
            h2h_games = [
                g
                for g in team_a_games
                if (g.home_team_id == team_b_id or g.away_team_id == team_b_id) and g.is_completed
            ]

            # Take most recent games
            h2h_games = h2h_games[-lookback_games:]

            if not h2h_games:
                logger.debug(f"No H2H history for {team_a_id} vs {team_b_id}")
                return 0.0

            # Calculate win rate for team A
            wins = 0
            for game in h2h_games:
                if game.home_team_id == team_a_id:
                    if game.home_team_score > game.away_team_score:
                        wins += 1
                else:  # team_a is away
                    if game.away_team_score > game.home_team_score:
                        wins += 1

            win_rate = wins / len(h2h_games)

            # Convert to advantage score (-5 to +5 range)
            advantage = (win_rate - 0.5) * 10.0

            logger.debug(
                f"H2H {team_a_id} vs {team_b_id}: {wins}/{len(h2h_games)} wins, "
                f"advantage={advantage:.2f}"
            )

            return advantage

        except Exception as e:
            logger.error(f"Failed to calculate H2H advantage: {e}")
            return 0.0

    def extract_features(
        self, home_team_id: int, away_team_id: int, season: int, before_date: date | None = None
    ) -> dict:
        """
        Extract H2H features for a matchup.

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            season: Season year

        Returns:
            Dictionary of H2H features
        """
        h2h_advantage = self.calculate_h2h_advantage(
            home_team_id, away_team_id, season, before_date=before_date
        )

        return {
            "h2h_advantage": h2h_advantage,  # Positive = home team historical advantage
        }
