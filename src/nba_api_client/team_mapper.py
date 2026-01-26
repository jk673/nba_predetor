"""
Team ID mapping between abbreviations and nba_api integer IDs.

Handles conversions between:
- nba_api integer IDs (e.g., 1610612737 for Atlanta Hawks)
- Standard NBA abbreviations (e.g., "ATL")
- Project abbreviations (e.g., "atl" lowercase, "nj" for Brooklyn, "gs" for Golden State)
"""

import logging
from functools import lru_cache

from nba_api.stats.static import teams

logger = logging.getLogger(__name__)


# Map project-specific abbreviations to standard NBA abbreviations
# Used for StatPal compatibility
PROJECT_ABBR_TO_NBA: dict[str, str] = {
    # Standard mappings (lowercase -> uppercase)
    "atl": "ATL",
    "bos": "BOS",
    "bkn": "BKN",
    "cha": "CHA",
    "chi": "CHI",
    "cle": "CLE",
    "dal": "DAL",
    "den": "DEN",
    "det": "DET",
    "gsw": "GSW",
    "hou": "HOU",
    "ind": "IND",
    "lac": "LAC",
    "lal": "LAL",
    "mem": "MEM",
    "mia": "MIA",
    "mil": "MIL",
    "min": "MIN",
    "nop": "NOP",
    "nyk": "NYK",
    "okc": "OKC",
    "orl": "ORL",
    "phi": "PHI",
    "phx": "PHX",
    "por": "POR",
    "sac": "SAC",
    "sas": "SAS",
    "tor": "TOR",
    "uta": "UTA",
    "was": "WAS",
    # StatPal-specific abbreviations
    "nj": "BKN",  # Brooklyn Nets (formerly New Jersey)
    "gs": "GSW",  # Golden State Warriors
    "no": "NOP",  # New Orleans Pelicans
    "ny": "NYK",  # New York Knicks
    "sa": "SAS",  # San Antonio Spurs
    "utah": "UTA",  # Utah Jazz
    "wsh": "WAS",  # Washington Wizards
}

# Reverse mapping: NBA abbreviation -> project abbreviation (lowercase)
NBA_TO_PROJECT_ABBR: dict[str, str] = {
    "ATL": "atl",
    "BOS": "bos",
    "BKN": "bkn",
    "CHA": "cha",
    "CHI": "chi",
    "CLE": "cle",
    "DAL": "dal",
    "DEN": "den",
    "DET": "det",
    "GSW": "gsw",
    "HOU": "hou",
    "IND": "ind",
    "LAC": "lac",
    "LAL": "lal",
    "MEM": "mem",
    "MIA": "mia",
    "MIL": "mil",
    "MIN": "min",
    "NOP": "nop",
    "NYK": "nyk",
    "OKC": "okc",
    "ORL": "orl",
    "PHI": "phi",
    "PHX": "phx",
    "POR": "por",
    "SAC": "sac",
    "SAS": "sas",
    "TOR": "tor",
    "UTA": "uta",
    "WAS": "was",
}


class TeamIdMapper:
    """
    Bidirectional mapping between team abbreviations and nba_api integer IDs.

    Uses nba_api.stats.static.teams for authoritative data.

    Example:
        mapper = TeamIdMapper()
        nba_id = mapper.abbr_to_nba_id("atl")  # Returns 1610612737
        abbr = mapper.nba_id_to_abbr(1610612737)  # Returns "atl"
    """

    def __init__(self):
        """Initialize mapper with data from nba_api static teams."""
        self._nba_teams: list[dict] = teams.get_teams()
        self._build_mappings()

    def _build_mappings(self) -> None:
        """Build internal mapping dictionaries."""
        # nba_api ID -> team info
        self._id_to_team: dict[int, dict] = {}
        # NBA abbreviation (uppercase) -> nba_api ID
        self._nba_abbr_to_id: dict[str, int] = {}

        for team in self._nba_teams:
            team_id = team["id"]
            abbr = team["abbreviation"]
            self._id_to_team[team_id] = team
            self._nba_abbr_to_id[abbr] = team_id

        logger.debug(f"Loaded {len(self._nba_teams)} teams from nba_api")

    def _normalize_abbr(self, abbr: str) -> str:
        """
        Normalize project abbreviation to NBA standard abbreviation.

        Args:
            abbr: Team abbreviation (any case, project or standard)

        Returns:
            NBA standard abbreviation (uppercase)

        Raises:
            ValueError: If abbreviation is not recognized
        """
        # Try lowercase first (project format)
        abbr_lower = abbr.lower()
        if abbr_lower in PROJECT_ABBR_TO_NBA:
            return PROJECT_ABBR_TO_NBA[abbr_lower]

        # Try uppercase (already NBA format)
        abbr_upper = abbr.upper()
        if abbr_upper in self._nba_abbr_to_id:
            return abbr_upper

        raise ValueError(f"Unknown team abbreviation: {abbr}")

    def abbr_to_nba_id(self, abbr: str) -> int:
        """
        Convert team abbreviation to nba_api integer ID.

        Args:
            abbr: Team abbreviation (e.g., "atl", "ATL", "gs", "GSW")

        Returns:
            nba_api integer team ID (e.g., 1610612737)

        Raises:
            ValueError: If abbreviation is not recognized
        """
        nba_abbr = self._normalize_abbr(abbr)
        if nba_abbr not in self._nba_abbr_to_id:
            raise ValueError(f"Team abbreviation not found in nba_api: {nba_abbr}")
        return self._nba_abbr_to_id[nba_abbr]

    def nba_id_to_abbr(self, nba_id: int) -> str:
        """
        Convert nba_api integer ID to project abbreviation (lowercase).

        Args:
            nba_id: nba_api integer team ID (e.g., 1610612737)

        Returns:
            Project abbreviation (lowercase, e.g., "atl")

        Raises:
            ValueError: If nba_id is not recognized
        """
        if nba_id not in self._id_to_team:
            raise ValueError(f"Unknown nba_api team ID: {nba_id}")

        nba_abbr = self._id_to_team[nba_id]["abbreviation"]
        return NBA_TO_PROJECT_ABBR.get(nba_abbr, nba_abbr.lower())

    def nba_id_to_nba_abbr(self, nba_id: int) -> str:
        """
        Convert nba_api integer ID to NBA standard abbreviation (uppercase).

        Args:
            nba_id: nba_api integer team ID

        Returns:
            NBA standard abbreviation (uppercase, e.g., "ATL")
        """
        if nba_id not in self._id_to_team:
            raise ValueError(f"Unknown nba_api team ID: {nba_id}")
        return self._id_to_team[nba_id]["abbreviation"]

    def get_team_info(self, abbr: str) -> dict:
        """
        Get full team info from nba_api.

        Args:
            abbr: Team abbreviation

        Returns:
            Dict with id, full_name, abbreviation, nickname, city, state, year_founded
        """
        nba_id = self.abbr_to_nba_id(abbr)
        return self._id_to_team[nba_id]

    def get_all_teams(self) -> list[dict]:
        """
        Get all NBA teams.

        Returns:
            List of team dicts with id, full_name, abbreviation, nickname, city, state
        """
        return self._nba_teams.copy()

    @property
    def all_abbreviations(self) -> list[str]:
        """Get all project abbreviations (lowercase)."""
        return list(NBA_TO_PROJECT_ABBR.values())

    @property
    def all_nba_ids(self) -> list[int]:
        """Get all nba_api integer team IDs."""
        return list(self._id_to_team.keys())


# Singleton instance for convenience
@lru_cache(maxsize=1)
def get_team_mapper() -> TeamIdMapper:
    """Get cached TeamIdMapper instance."""
    return TeamIdMapper()
