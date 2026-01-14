"""
NBA Team abbreviations - Single source of truth.

This module provides the definitive list of 30 NBA team abbreviations
used throughout the codebase for roster ingestion and other team-related operations.
"""

from typing import List, FrozenSet

# Official NBA team abbreviations (30 teams)
# Based on StatPal API team abbreviation format
NBA_TEAM_ABBREVIATIONS: List[str] = [
    # Eastern Conference - Atlantic Division
    "bos",  # Boston Celtics
    "bkn",  # Brooklyn Nets (also "nj" in some APIs)
    "ny",   # New York Knicks
    "phi",  # Philadelphia 76ers
    "tor",  # Toronto Raptors
    # Eastern Conference - Central Division
    "chi",  # Chicago Bulls
    "cle",  # Cleveland Cavaliers
    "det",  # Detroit Pistons
    "ind",  # Indiana Pacers
    "mil",  # Milwaukee Bucks
    # Eastern Conference - Southeast Division
    "atl",  # Atlanta Hawks
    "cha",  # Charlotte Hornets
    "mia",  # Miami Heat
    "orl",  # Orlando Magic
    "wsh",  # Washington Wizards
    # Western Conference - Northwest Division
    "den",  # Denver Nuggets
    "min",  # Minnesota Timberwolves
    "okc",  # Oklahoma City Thunder
    "por",  # Portland Trail Blazers
    "utah", # Utah Jazz
    # Western Conference - Pacific Division
    "gs",   # Golden State Warriors
    "lac",  # Los Angeles Clippers
    "lal",  # Los Angeles Lakers
    "phx",  # Phoenix Suns
    "sac",  # Sacramento Kings
    # Western Conference - Southwest Division
    "dal",  # Dallas Mavericks
    "hou",  # Houston Rockets
    "mem",  # Memphis Grizzlies
    "no",   # New Orleans Pelicans
    "sa",   # San Antonio Spurs
]

# Frozen set for O(1) lookups
NBA_TEAM_ABBREVIATIONS_SET: FrozenSet[str] = frozenset(NBA_TEAM_ABBREVIATIONS)

# Team full names mapping (for display/logging purposes)
TEAM_FULL_NAMES = {
    "atl": "Atlanta Hawks",
    "bos": "Boston Celtics",
    "bkn": "Brooklyn Nets",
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


def get_team_abbreviations() -> List[str]:
    """
    Get the list of 30 NBA team abbreviations.

    Returns:
        List of lowercase team abbreviations
    """
    return NBA_TEAM_ABBREVIATIONS.copy()


def is_valid_team_abbr(abbr: str) -> bool:
    """
    Check if a team abbreviation is valid.

    Args:
        abbr: Team abbreviation to validate

    Returns:
        True if valid, False otherwise
    """
    return abbr.lower() in NBA_TEAM_ABBREVIATIONS_SET


def get_team_name(abbr: str) -> str:
    """
    Get the full team name for an abbreviation.

    Args:
        abbr: Team abbreviation

    Returns:
        Full team name or abbreviation if not found
    """
    return TEAM_FULL_NAMES.get(abbr.lower(), abbr.upper())
