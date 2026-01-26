"""
NBA API Client package.

Provides unified access to nba_api endpoints with:
- Team ID mapping (abbreviation <-> nba_api integer ID)
- Rate limiting
- Error handling with retries

Also provides InjuryClient for fetching injury data via nbainjuries package.
Note: InjuryClient requires Java 8+ runtime.
"""

from .client import NbaApiClient
from .injuries import InjuryClient, get_injury_client
from .team_mapper import TeamIdMapper

__all__ = ["NbaApiClient", "TeamIdMapper", "InjuryClient", "get_injury_client"]
