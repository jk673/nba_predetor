"""
Roster power/strength feature extraction.
"""

import logging
from typing import Optional

from ..statpal.client import StatPalClient

logger = logging.getLogger(__name__)


class RosterPowerExtractor:
    """
    Extract roster strength features.
    
    Calculates relative roster power between teams based on player stats.
    """
    
    def __init__(self, api_client: Optional[StatPalClient] = None):
        """
        Initialize roster power extractor.
        
        Args:
            api_client: StatPal API client for fetching player data
        """
        self.api_client = api_client or StatPalClient()
    
    def calculate_roster_power(self, team_id: int) -> float:
        """
        Calculate overall roster power for a team.
        
        Args:
            team_id: Team ID
            
        Returns:
            Roster power score (higher = stronger roster)
        """
        try:
            roster = self.api_client.get_team_roster(team_id)
            
            if not roster:
                logger.warning(f"Could not fetch roster for team {team_id}")
                return 50.0  # Default neutral value
            
            # Simple metric: roster size (healthy players)
            healthy_players = [p for p in roster if not p.is_injured]
            
            # Could be enhanced with:
            # - Player stats aggregation
            # - Position balance
            # - Star player presence
            # For now, simple count-based metric
            power = len(healthy_players) * 5.0  # Scale appropriately
            
            logger.debug(f"Team {team_id}: roster power = {power:.2f}")
            
            return power
            
        except Exception as e:
            logger.error(f"Failed to calculate roster power for team {team_id}: {e}")
            return 50.0  # Default neutral value
    
    def extract_features(self, home_team_id: int, away_team_id: int) -> dict:
        """
        Extract roster power features for a matchup.
        
        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            
        Returns:
            Dictionary of roster power features
        """
        home_power = self.calculate_roster_power(home_team_id)
        away_power = self.calculate_roster_power(away_team_id)
        
        return {
            "roster_power_home": home_power,
            "roster_power_away": away_power,
            "roster_power_diff": home_power - away_power,  # Positive = home advantage
        }
