"""Deterministic hashing utilities for stable ID generation.

This module provides hash-based ID generation that is deterministic across
Python processes and sessions, unlike the built-in hash() function.
"""

import hashlib


def generate_deterministic_id(value: str, max_value: int = 10_000_000) -> int:
    """
    Generate a deterministic integer ID from a string using SHA-256.

    Unlike Python's built-in hash(), this function produces the same
    output for the same input across all Python processes, sessions,
    and platforms.

    Args:
        value: The string to hash (e.g., "2025-01-15_Lakers_Celtics")
        max_value: Maximum value for the returned ID (default 10M).
                   Result is: hash_int % max_value

    Returns:
        A deterministic integer ID in range [0, max_value)

    Examples:
        >>> generate_deterministic_id("2025-01-15_Lakers_Celtics")
        7823456  # Always the same for this input
        >>> generate_deterministic_id("abc123")
        4567890  # Always the same for this input
    """
    # Use SHA-256 for consistent hashing across all platforms/sessions
    hash_bytes = hashlib.sha256(value.encode("utf-8")).digest()
    # Take first 8 bytes and convert to integer
    hash_int = int.from_bytes(hash_bytes[:8], byteorder="big")
    return hash_int % max_value


def generate_game_id(
    date_str: str, home_team: str, away_team: str, match_id: str | None = None
) -> int:
    """
    Generate a deterministic game ID.

    If match_id is provided and numeric, returns it directly as integer.
    If match_id is non-numeric string, generates hash from it.
    Otherwise, generates hash from date + teams combination.

    Args:
        date_str: Game date string (e.g., "2025-01-15")
        home_team: Home team name or abbreviation
        away_team: Away team name or abbreviation
        match_id: Optional match ID from API response

    Returns:
        Deterministic integer game ID
    """
    if match_id is not None:
        # Try to use match_id directly if it's numeric
        try:
            return int(match_id)
        except (ValueError, TypeError):
            # Non-numeric match_id - hash it
            return generate_deterministic_id(str(match_id))

    # No match_id - generate from date + teams
    composite_key = f"{date_str}_{home_team}_{away_team}"
    return generate_deterministic_id(composite_key)


def generate_team_id(team_identifier: str) -> str:
    """
    Normalize team identifier to lowercase string format.

    This ensures team_id is always stored as a consistent string,
    regardless of whether the API returns numeric or string IDs.

    Args:
        team_identifier: Team ID or abbreviation from API

    Returns:
        Lowercase string team identifier
    """
    if team_identifier is None:
        raise ValueError("team_identifier cannot be None")
    return str(team_identifier).lower().strip()
