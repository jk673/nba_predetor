"""
Injury impact feature extraction.
"""

import logging
from typing import Any

from ..db.repository import DatabaseRepository
from ..nba_api_client import InjuryClient, NbaApiClient

logger = logging.getLogger(__name__)


class InjuryFeatureExtractor:
    """
    Extract injury impact features for teams.

    Calculates impact of injured players based on their importance to the team.
    """

    def __init__(
        self,
        api_client: NbaApiClient | None = None,
        injury_client: InjuryClient | None = None,
        db_repo: DatabaseRepository | None = None,
    ):
        """
        Initialize injury feature extractor.

        Args:
            api_client: NbaApiClient for roster data
            injury_client: InjuryClient for current injury reports
            db_repo: DatabaseRepository for team ID to abbreviation mapping
        """
        self.api_client = api_client or NbaApiClient()
        self.injury_client = injury_client or InjuryClient()
        self.db_repo = db_repo or DatabaseRepository()

    def calculate_injury_impact(self, team_id: int) -> float:
        """
        Calculate overall injury impact for a team.

        Higher values indicate more significant injury problems.

        Args:
            team_id: Team ID

        Returns:
            Injury impact score (0.0 = no injuries, higher = worse)
        """
        try:
            team = self.db_repo.get_team_by_id(team_id)
            if not team:
                logger.warning(f"Unknown team_id {team_id} for injury impact")
                return 0.0

            team_abbr = team.abbreviation.lower() if team.abbreviation else team.team_id
            injured_players = self.injury_client.get_team_injuries(team_abbr)

            if not injured_players:
                return 0.0

            # Get full roster to calculate percentage
            roster = self.api_client.get_team_roster(team_abbr)

            if not roster:
                logger.warning(f"Could not fetch roster for team {team_abbr}")
                return 0.0

            # Simple metric: percentage of injured players
            injury_rate = len(injured_players) / len(roster)

            # Could be enhanced with player importance weights
            # For now, simple percentage-based impact
            impact = injury_rate * 10.0  # Scale to 0-10 range

            logger.debug(
                f"Team {team_abbr}: {len(injured_players)}/{len(roster)} injured, impact={impact:.2f}"
            )

            return impact

        except Exception as e:
            logger.error(f"Failed to calculate injury impact for team {team_id}: {e}")
            return 0.0

    def get_injured_top_players(self, team_id: int, top_n: int = 5) -> list[dict[str, Any]]:
        """
        Get injured players who are among the team's top performers.

        Args:
            team_id: Team ID
            top_n: Number of top players to consider

        Returns:
            List of injured top players
        """
        try:
            team = self.db_repo.get_team_by_id(team_id)
            if not team:
                return []

            team_abbr = team.abbreviation.lower() if team.abbreviation else team.team_id
            injured_players = self.injury_client.get_team_injuries(team_abbr)

            # In a real implementation, would rank by player stats/importance
            # For now, return all injured players (limited to top_n)
            return injured_players[:top_n]

        except Exception as e:
            logger.error(f"Failed to get injured top players for team {team_id}: {e}")
            return []

    def extract_features(self, home_team_id: int, away_team_id: int) -> dict:
        """
        Extract injury features for a matchup.

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID

        Returns:
            Dictionary of injury features
        """
        home_impact = self.calculate_injury_impact(home_team_id)
        away_impact = self.calculate_injury_impact(away_team_id)

        return {
            "injury_impact_home": home_impact,
            "injury_impact_away": away_impact,
            "injury_impact_diff": home_impact - away_impact,  # Negative = home advantage
        }
