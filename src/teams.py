"""
NBA Team abbreviations - Single source of truth.

This module provides the definitive list of 30 NBA team abbreviations
used throughout the codebase for roster ingestion and other team-related operations.
"""

# Official NBA team abbreviations (30 teams)
# Based on StatPal API team abbreviation format
NBA_TEAM_ABBREVIATIONS: list[str] = [
    # Eastern Conference - Atlantic Division
    "bos",  # Boston Celtics
    "bkn",  # Brooklyn Nets (also "nj" in some APIs)
    "ny",  # New York Knicks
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
    "utah",  # Utah Jazz
    # Western Conference - Pacific Division
    "gs",  # Golden State Warriors
    "lac",  # Los Angeles Clippers
    "lal",  # Los Angeles Lakers
    "phx",  # Phoenix Suns
    "sac",  # Sacramento Kings
    # Western Conference - Southwest Division
    "dal",  # Dallas Mavericks
    "hou",  # Houston Rockets
    "mem",  # Memphis Grizzlies
    "no",  # New Orleans Pelicans
    "sa",  # San Antonio Spurs
]

# Frozen set for O(1) lookups
NBA_TEAM_ABBREVIATIONS_SET: frozenset[str] = frozenset(NBA_TEAM_ABBREVIATIONS)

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

# Alternative abbreviations (other data sources, legacy rows) -> canonical StatPal abbreviation
TEAM_ABBR_ALIASES: dict[str, str] = {
    "bk": "bkn",
    "brk": "bkn",
    "nj": "bkn",
    "cho": "cha",
    "gsw": "gs",
    "nop": "no",
    "nor": "no",
    "nyk": "ny",
    "pho": "phx",
    "sas": "sa",
    "uta": "utah",
    "was": "wsh",
    # Relocated franchises, as labelled in pre-2008 ESPN data
    "sea": "okc",  # Seattle SuperSonics -> Oklahoma City Thunder (2008)
    "van": "mem",  # Vancouver Grizzlies -> Memphis Grizzlies (2001)
}

# Full-name variants the API may return -> canonical StatPal abbreviation
_TEAM_NAME_VARIANTS: dict[str, str] = {
    "la clippers": "lac",
    "la lakers": "lal",
}

# Lowercased full name -> canonical StatPal abbreviation
_TEAM_NAME_TO_ABBR: dict[str, str] = {
    **{name.lower(): abbr for abbr, name in TEAM_FULL_NAMES.items()},
    **_TEAM_NAME_VARIANTS,
}


def resolve_team_abbr(identifier: str | None) -> str | None:
    """
    Resolve any known team identifier to the canonical StatPal abbreviation.

    Accepts a canonical abbreviation ("ny"), a known alias ("NYK") or a full
    team name ("New York Knicks"), case-insensitively. This is the single place
    that decides which of the 30 NBA teams an identifier refers to.

    Args:
        identifier: Abbreviation, alias or full team name

    Returns:
        Canonical lowercase abbreviation, or None if the identifier is not an NBA team
    """
    if not identifier:
        return None
    key = " ".join(str(identifier).lower().split())
    if key in NBA_TEAM_ABBREVIATIONS_SET:
        return key
    return TEAM_ABBR_ALIASES.get(key) or _TEAM_NAME_TO_ABBR.get(key)


def get_team_abbreviations() -> list[str]:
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
