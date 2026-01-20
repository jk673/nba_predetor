"""
StatPal API client with retry logic, backoff, and caching.
"""

import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from .models import Game, Player, PlayerStats, Team

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)


def _extract_player_id(player: dict[str, Any]) -> int | None:
    """Extract player ID from player dict."""
    player_id = player.get("id") or player.get("player_id")
    if player_id is None:
        return None
    try:
        return int(player_id)
    except (ValueError, TypeError):
        return None


def _extract_player_name(player: dict[str, Any]) -> str | None:
    """Extract player name from player dict."""
    name = player.get("full_name") or player.get("name")
    if not name:
        first = player.get("first_name", "")
        last = player.get("last_name", "")
        name = f"{first} {last}".strip()
    return name if name else None


def _to_float(value: Any) -> float | None:
    """Convert value to float, return None if invalid."""
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def _to_int(value: Any) -> int | None:
    """Convert value to int, return None if invalid."""
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _to_pct(value: Any) -> float | None:
    """Convert percentage value to decimal (0-1 range)."""
    if value is None:
        return None
    try:
        val = float(value)
        if val > 1:
            val = val / 100
        return val
    except (ValueError, TypeError):
        return None


def _parse_minutes(value: Any) -> float | None:
    """Parse minutes, handling time format (32:15)."""
    if value is None:
        return None
    try:
        if isinstance(value, str) and ":" in value:
            parts = value.split(":")
            minutes = float(parts[0])
            seconds = float(parts[1]) if len(parts) > 1 else 0
            return minutes + seconds / 60
        return float(value)
    except (ValueError, TypeError):
        return None


def parse_player_identity(player_data: dict[str, Any]) -> dict[str, Any] | None:
    """
    Parse player identity information from API response.

    Args:
        player_data: Raw player data

    Returns:
        Dict with player_id, player_name or None if essential fields missing
    """
    player_id = _extract_player_id(player_data)
    if player_id is None:
        return None

    player_name = _extract_player_name(player_data)
    if not player_name:
        return None

    return {
        "player_id": player_id,
        "player_name": player_name,
    }


def parse_game_stats(player_data: dict[str, Any]) -> dict[str, Any]:
    """
    Parse Game category statistics from API response.

    Extracts: PPG, APG, RPG, MPG, games_played, SPG, BPG, TOPG

    Args:
        player_data: Raw player data from Game category

    Returns:
        Dict with parsed game stats
    """
    stats: dict[str, Any] = {}

    stats["ppg"] = _to_float(player_data.get("points_per_game") or player_data.get("ppg"))
    stats["apg"] = _to_float(player_data.get("assists_per_game") or player_data.get("apg"))
    stats["rpg"] = _to_float(player_data.get("rebounds_per_game") or player_data.get("rpg"))
    stats["mpg"] = _parse_minutes(
        player_data.get("minutes") or player_data.get("mpg") or player_data.get("minutes_per_game")
    )
    stats["games_played"] = _to_int(
        player_data.get("games_played") or player_data.get("games") or player_data.get("gp")
    )

    stats["spg"] = _to_float(player_data.get("steals_per_game") or player_data.get("spg"))
    stats["bpg"] = _to_float(player_data.get("blocks_per_game") or player_data.get("bpg"))
    stats["topg"] = _to_float(player_data.get("turnovers_per_game") or player_data.get("topg"))

    return {k: v for k, v in stats.items() if v is not None}


def parse_shooting_stats(player_data: dict[str, Any]) -> dict[str, Any]:
    """
    Parse Shooting category statistics from API response.

    Extracts: FG%, 3P%, FT%

    Args:
        player_data: Raw player data from Shooting category

    Returns:
        Dict with parsed shooting stats
    """
    stats: dict[str, Any] = {}

    fg_pct = (
        player_data.get("field_goal_pct")
        or player_data.get("fg_pct")
        or player_data.get("fg%")
        or player_data.get("field_goal_percentage")
    )
    three_p_pct = (
        player_data.get("three_point_pct")
        or player_data.get("three_p_pct")
        or player_data.get("3p%")
        or player_data.get("three_point_percentage")
    )
    ft_pct = (
        player_data.get("free_throw_pct")
        or player_data.get("ft_pct")
        or player_data.get("ft%")
        or player_data.get("free_throw_percentage")
    )

    stats["fg_pct"] = _to_pct(fg_pct)
    stats["three_p_pct"] = _to_pct(three_p_pct)
    stats["ft_pct"] = _to_pct(ft_pct)

    return {k: v for k, v in stats.items() if v is not None}


class StatPalClient:
    """
    StatPal API client with retry/backoff mechanism and caching support.

    Features:
    - Automatic retry with exponential backoff
    - Response caching to minimize API calls
    - Environment-based configuration (STATPAL_ACCESS_KEY)
    """

    def __init__(
        self,
        access_key: str | None = None,
        base_url: str | None = None,
        cache_dir: Path | None = None,
        cache_ttl: int = 3600,
    ):
        """
        Initialize StatPal API client.

        Args:
            access_key: API access key (defaults to STATPAL_ACCESS_KEY env var)
            base_url: API base URL (defaults to STATPAL_BASE_URL env var)
            cache_dir: Directory for caching responses
            cache_ttl: Cache time-to-live in seconds (default: 1 hour)
        """
        self.access_key = access_key or os.getenv("STATPAL_ACCESS_KEY")
        self.base_url = base_url or os.getenv("STATPAL_BASE_URL", "https://api.statpal.com")

        if not self.access_key:
            logger.warning("STATPAL_ACCESS_KEY not set. API calls may fail.")

        self.cache_dir = cache_dir or Path("cache/statpal")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl = cache_ttl

        self.session = requests.Session()
        self.session.headers.update(
            {
                "Content-Type": "application/json",
            }
        )

    def _get_cache_path(self, cache_key: str) -> Path:
        """Get cache file path for a given key."""
        return self.cache_dir / f"{cache_key}.json"

    def _get_from_cache(self, cache_key: str) -> dict[str, Any] | None:
        """Retrieve data from cache if valid."""
        cache_path = self._get_cache_path(cache_key)

        if not cache_path.exists():
            return None

        # Check if cache is still valid
        cache_age = time.time() - cache_path.stat().st_mtime
        if cache_age > self.cache_ttl:
            logger.debug(f"Cache expired for {cache_key}")
            return None

        try:
            with open(cache_path) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load cache for {cache_key}: {e}")
            return None

    def _save_to_cache(self, cache_key: str, data: dict[str, Any]) -> None:
        """Save data to cache."""
        cache_path = self._get_cache_path(cache_key)
        try:
            with open(cache_path, "w") as f:
                json.dump(data, f)
        except Exception as e:
            logger.warning(f"Failed to save cache for {cache_key}: {e}")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((requests.exceptions.RequestException,)),
    )
    def _make_request(
        self, endpoint: str, params: dict[str, Any] | None = None, use_cache: bool = True
    ) -> dict[str, Any]:
        """
        Make HTTP request to StatPal API with retry logic.

        Args:
            endpoint: API endpoint path
            params: Query parameters
            use_cache: Whether to use caching

        Returns:
            Response data as dictionary
        """
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        cache_key = f"{endpoint}_{json.dumps(params or {}, sort_keys=True)}"

        # Try cache first
        if use_cache:
            cached_data = self._get_from_cache(cache_key)
            if cached_data is not None:
                logger.debug(f"Cache hit for {endpoint}")
                return cached_data

        # Make API request with access_key as query parameter
        logger.info(f"Making API request to {endpoint}")
        request_params = params.copy() if params else {}
        if self.access_key:
            request_params["access_key"] = self.access_key
        response = self.session.get(url, params=request_params)
        response.raise_for_status()

        data = response.json()

        # Save to cache
        if use_cache:
            self._save_to_cache(cache_key, data)

        return data

    def get_games(self, date: datetime | None = None, team_id: int | None = None) -> list[Game]:
        """
        Get games for a specific date or team.

        Args:
            date: Game date (defaults to today)
            team_id: Filter by team ID

        Returns:
            List of Game objects
        """
        params = {}
        if date:
            params["date"] = date.strftime("%Y-%m-%d")
        if team_id:
            params["team_id"] = team_id

        try:
            data = self._make_request("games", params=params)
            # Parse response into Game objects
            # This is a placeholder - adjust based on actual API response structure
            games = [Game(**game_data) for game_data in data.get("games", [])]
            return games
        except Exception as e:
            logger.error(f"Failed to fetch games: {e}")
            return []

    def get_team(self, team_id: int) -> Team | None:
        """
        Get team details by ID.

        Args:
            team_id: Team ID

        Returns:
            Team object or None if not found
        """
        try:
            data = self._make_request(f"teams/{team_id}")
            return Team(**data)
        except Exception as e:
            logger.error(f"Failed to fetch team {team_id}: {e}")
            return None

    def get_teams(self) -> list[Team]:
        """
        Get all NBA teams.

        Returns:
            List of Team objects
        """
        try:
            data = self._make_request("teams")
            teams = [Team(**team_data) for team_data in data.get("teams", [])]
            return teams
        except Exception as e:
            logger.error(f"Failed to fetch teams: {e}")
            return []

    def get_player(self, player_id: int) -> Player | None:
        """
        Get player details by ID.

        Args:
            player_id: Player ID

        Returns:
            Player object or None if not found
        """
        try:
            data = self._make_request(f"players/{player_id}")
            return Player(**data)
        except Exception as e:
            logger.error(f"Failed to fetch player {player_id}: {e}")
            return None

    def get_team_roster(self, team_id: int) -> list[Player]:
        """
        Get team roster.

        Args:
            team_id: Team ID

        Returns:
            List of Player objects
        """
        try:
            data = self._make_request(f"teams/{team_id}/roster")
            players = [Player(**player_data) for player_data in data.get("players", [])]
            return players
        except Exception as e:
            logger.error(f"Failed to fetch roster for team {team_id}: {e}")
            return []

    def get_injured_players(self, team_id: int | None = None) -> list[Player]:
        """
        Get list of injured players.

        Args:
            team_id: Optional team ID to filter by

        Returns:
            List of injured Player objects
        """
        params = {}
        if team_id:
            params["team_id"] = team_id
        params["status"] = "injured"

        try:
            data = self._make_request("players/injuries", params=params)
            players = [Player(**player_data) for player_data in data.get("players", [])]
            return players
        except Exception as e:
            logger.error(f"Failed to fetch injured players: {e}")
            return []

    def get_player_stats(self, player_id: int, game_id: int | None = None) -> list[PlayerStats]:
        """
        Get player statistics.

        Args:
            player_id: Player ID
            game_id: Optional specific game ID

        Returns:
            List of PlayerStats objects
        """
        params = {}
        if game_id:
            params["game_id"] = game_id

        try:
            data = self._make_request(f"players/{player_id}/stats", params=params)
            stats = [PlayerStats(**stat_data) for stat_data in data.get("stats", [])]
            return stats
        except Exception as e:
            logger.error(f"Failed to fetch player stats for {player_id}: {e}")
            return []

    def get_season_schedule(self) -> dict[str, Any]:
        """
        Get full season schedule and results.

        Returns:
            Raw API response containing all season games.
            Response structure: scores.tournament.match[]
        """
        try:
            data = self._make_request("season-schedule", use_cache=True)
            return data
        except Exception as e:
            logger.error(f"Failed to fetch season schedule: {e}")
            return {}

    def get_daily_games(self, day_offset: str, use_cache: bool = False) -> dict[str, Any]:
        """
        Get games for a specific day offset.

        Args:
            day_offset: Day offset token (e.g., "d-1" for yesterday, "d-7" for 7 days ago)
                       Valid range: d-7 to d7
            use_cache: Whether to use caching (default False for fresh data)

        Returns:
            Raw API response containing games for the specified day.
            Response structure: scores.tournament.match[]
        """
        # Validate day_offset format
        if not day_offset.startswith("d"):
            raise ValueError(f"Invalid day_offset format: {day_offset}. Expected 'd-N' or 'dN'")

        try:
            data = self._make_request(f"daily/{day_offset}", use_cache=use_cache)
            return data
        except Exception as e:
            logger.error(f"Failed to fetch daily games for {day_offset}: {e}")
            raise

    def get_standings(self, use_cache: bool = True) -> dict[str, Any]:
        """
        Get current NBA standings.

        Returns:
            Raw API response containing standings data.
            Response structure typically contains team standings with:
            - Conference standings (East/West)
            - Team records (wins, losses)
            - Home/Away records
            - Form indicators (last_10, streak)

        Raises:
            Exception: If API request fails
        """
        try:
            data = self._make_request("standings", use_cache=use_cache)
            return data
        except Exception as e:
            logger.error(f"Failed to fetch standings: {e}")
            raise

    def get_roster_by_abbr(self, team_abbr: str, use_cache: bool = True) -> dict[str, Any]:
        """
        Get team roster by team abbreviation.

        Args:
            team_abbr: Team abbreviation (e.g., "bos", "lal")
            use_cache: Whether to use caching (default True)

        Returns:
            Raw API response containing roster data.
            Expected structure: {"players": [...]} or {"roster": [...]}
            Each player expected to have: id/player_id, full_name/first_name+last_name,
            position, age, salary (nullable)

        Raises:
            Exception: If API request fails
        """
        try:
            data = self._make_request(f"rosters/{team_abbr.lower()}", use_cache=use_cache)
            return data
        except Exception as e:
            logger.error(f"Failed to fetch roster for {team_abbr}: {e}")
            raise

    def get_injuries_by_abbr(self, team_abbr: str, use_cache: bool = False) -> dict[str, Any]:
        """
        Get injury report for a team by abbreviation.

        Args:
            team_abbr: Team abbreviation (e.g., "bos", "lal")
            use_cache: Whether to use caching (default False for fresh injury data)

        Returns:
            Raw API response containing injury data.
            Expected structure: {"injuries": [...]} or {"players": [...]}
            Each injury expected to have: player_id, player_name, status, description, date

        Raises:
            Exception: If API request fails
        """
        try:
            data = self._make_request(f"injuries/{team_abbr.lower()}", use_cache=use_cache)
            return data
        except Exception as e:
            logger.error(f"Failed to fetch injuries for {team_abbr}: {e}")
            raise

    def get_team_stats_by_abbr(self, team_abbr: str, use_cache: bool = True) -> dict[str, Any]:
        """
        Get player statistics for a team by abbreviation.

        Args:
            team_abbr: Team abbreviation (e.g., "bos", "lal")
            use_cache: Whether to use caching (default True)

        Returns:
            Raw API response containing team player statistics.
            Expected structure: {"statistics": {"category": [...]}}
            Categories include "Game" (PPG, APG, RPG, MPG) and "Shooting" (FG%, 3P%)
            Each category has: {"name": "Game", "player": [...]}
            Each player expected to have:
            - Game: points_per_game, assists_per_game, rebounds_per_game, minutes
            - Shooting: field_goal_pct, three_point_pct

        Raises:
            Exception: If API request fails
        """
        try:
            data = self._make_request(f"team-stats/{team_abbr.lower()}", use_cache=use_cache)
            return data
        except Exception as e:
            logger.error(f"Failed to fetch team stats for {team_abbr}: {e}")
            raise

    def fetch_player_season_stats(
        self,
        season: int,
        team_abbr: str | None = None,
        use_cache: bool = True,
        rate_limit_seconds: float = 6.0,
        max_retries: int = 2,
        per_team_callback: Any | None = None,
    ) -> list[dict[str, Any]]:
        """
        Fetch player season cumulative stats.

        Retrieves PPG, APG, RPG, MPG, FG%, 3P%, FT% and select per-game stats.
        If team_abbr is provided, fetches only that team.
        Otherwise, fetches all 30 teams.

        Args:
            season: NBA season year (e.g., 2024)
            team_abbr: Optional team abbreviation to filter (e.g., "bos")
            use_cache: Whether to use caching
            rate_limit_seconds: Seconds to wait between team API calls (default 6)
            max_retries: Maximum retries per team on failure (default 2)
            per_team_callback: Optional callback function(team_abbr, player_stats_list)
                              called after each team is fetched. When provided, enables
                              streaming mode for memory efficiency (stats not accumulated).

        Returns:
            List of player stats dicts ready for upsert, each containing:
            - player_id, player_name, team_abbr, season
            - ppg, apg, rpg, mpg, fg_pct, three_p_pct, ft_pct (nullable floats)
            - spg, bpg, topg, games_played (nullable)
            Note: Returns empty list if per_team_callback is provided (streaming mode).
        """
        from src.teams import get_team_abbreviations

        # Determine which teams to fetch
        if team_abbr:
            teams = [team_abbr.lower()]
        else:
            teams = get_team_abbreviations()

        # In streaming mode (callback provided), don't accumulate stats
        streaming_mode = per_team_callback is not None
        all_player_stats: list[dict[str, Any]] = []
        total_teams = len(teams)
        successful_teams = 0
        total_players = 0
        failed_teams_list: list[str] = []

        for idx, team in enumerate(teams):
            # Rate limiting: wait before call (except first)
            if idx > 0 and rate_limit_seconds > 0:
                time.sleep(rate_limit_seconds)

            # Progress logging
            logger.info(f"Fetching stats for {team.upper()} ({idx + 1}/{total_teams})...")

            # Retry logic for individual team
            for attempt in range(max_retries + 1):
                try:
                    response = self.get_team_stats_by_abbr(team, use_cache=use_cache)
                    player_stats = self._parse_team_stats_response(response, team, season)

                    if streaming_mode:
                        # Call callback for immediate processing (memory efficient)
                        per_team_callback(team, player_stats)
                        total_players += len(player_stats)
                    else:
                        # Accumulate stats for batch return
                        all_player_stats.extend(player_stats)

                    successful_teams += 1
                    logger.debug(f"  Fetched {len(player_stats)} players from {team.upper()}")
                    break
                except Exception as e:
                    if attempt < max_retries:
                        wait_time = (attempt + 1) * 2  # Exponential backoff: 2s, 4s
                        logger.warning(
                            f"  Retry {attempt + 1}/{max_retries} for {team.upper()} "
                            f"after error: {e}. Waiting {wait_time}s..."
                        )
                        time.sleep(wait_time)
                    else:
                        logger.error(
                            f"  Failed to fetch stats for {team.upper()} after "
                            f"{max_retries + 1} attempts: {e}"
                        )
                        failed_teams_list.append(team.upper())

        # Summary logging
        failed_count = len(failed_teams_list)
        player_count = total_players if streaming_mode else len(all_player_stats)
        logger.info(
            f"Fetch complete: {successful_teams}/{total_teams} teams succeeded, "
            f"{failed_count} failed, {player_count} total players"
        )
        if failed_teams_list:
            logger.warning(f"Failed teams: {', '.join(failed_teams_list)}")

        return all_player_stats

    def parse_team_stats_response(
        self,
        response: dict[str, Any],
        team_abbr: str,
        season: int,
    ) -> list[dict[str, Any]]:
        """
        Public wrapper for team stats response parsing.

        Args:
            response: Raw API response from team-stats endpoint
            team_abbr: Team abbreviation
            season: NBA season year

        Returns:
            List of player stats dicts ready for upsert
        """
        return self._parse_team_stats_response(response, team_abbr, season)

    def _parse_team_stats_response(
        self,
        response: dict[str, Any],
        team_abbr: str,
        season: int,
    ) -> list[dict[str, Any]]:
        """
        Parse team stats API response into player stats dicts.

        Merges Game and Shooting categories by player_id.
        Uses separate parsing functions for each category.

        Args:
            response: Raw API response from team-stats endpoint
            team_abbr: Team abbreviation
            season: NBA season year

        Returns:
            List of player stats dicts
        """
        categories = response.get("statistics", {}).get("category", [])

        # Separate Game and Shooting categories
        game_players: list[dict[str, Any]] = []
        shooting_players: list[dict[str, Any]] = []
        found_game = False
        found_shooting = False

        for category in categories:
            cat_name = category.get("name", "").lower()
            players = category.get("player", [])

            if cat_name == "game":
                game_players = players
                found_game = True
            elif cat_name == "shooting":
                shooting_players = players
                found_shooting = True

        # Warn if categories are missing
        if not found_game:
            logger.warning(
                f"[{team_abbr.upper()}] 'Game' category missing in API response. "
                f"PPG/APG/RPG/MPG will be unavailable."
            )
        if not found_shooting:
            logger.warning(
                f"[{team_abbr.upper()}] 'Shooting' category missing in API response. "
                f"FG%/3P% will be unavailable."
            )

        # Parse each category separately with error handling
        game_stats = self._parse_game_category(game_players, team_abbr)
        shooting_stats = self._parse_shooting_category(shooting_players, team_abbr)

        # Merge by player_id
        merged: dict[int, dict[str, Any]] = {}

        # Add game stats
        for player_id, stats in game_stats.items():
            merged[player_id] = {
                **stats,
                "team_abbr": team_abbr.lower(),
                "season": season,
            }

        # Merge shooting stats
        for player_id, stats in shooting_stats.items():
            if player_id in merged:
                merged[player_id].update(stats)
            else:
                merged[player_id] = {
                    **stats,
                    "team_abbr": team_abbr.lower(),
                    "season": season,
                }

        return list(merged.values())

    def _parse_game_category(
        self,
        players: list[dict[str, Any]],
        team_abbr: str,
    ) -> dict[int, dict[str, Any]]:
        """
        Parse Game category statistics.

        Extracts: player_id, player_name, PPG, APG, RPG, MPG, games_played,
              SPG, BPG, TOPG

        Args:
            players: List of player data from Game category
            team_abbr: Team abbreviation for error logging

        Returns:
            Dict mapping player_id to parsed game stats
        """
        result: dict[int, dict[str, Any]] = {}

        for player in players:
            try:
                identity = parse_player_identity(player)
                if not identity:
                    logger.debug(f"  [{team_abbr.upper()}] Skipping player: missing ID or name")
                    continue

                stats = parse_game_stats(player)
                player_id = identity["player_id"]
                result[player_id] = {
                    **identity,
                    **stats,
                }
            except Exception as e:
                player_id_str = player.get("id") or player.get("player_id") or "unknown"
                logger.warning(
                    f"  [{team_abbr.upper()}] Error parsing game stats for player "
                    f"{player_id_str}: {e}"
                )
                continue

        return result

    def _parse_shooting_category(
        self,
        players: list[dict[str, Any]],
        team_abbr: str,
    ) -> dict[int, dict[str, Any]]:
        """
        Parse Shooting category statistics.

        Extracts: player_id, player_name, FG%, 3P%, FT%

        Args:
            players: List of player data from Shooting category
            team_abbr: Team abbreviation for error logging

        Returns:
            Dict mapping player_id to parsed shooting stats
        """
        result: dict[int, dict[str, Any]] = {}

        for player in players:
            try:
                player_id = _extract_player_id(player)
                if player_id is None:
                    continue

                stats = parse_shooting_stats(player)
                player_name = _extract_player_name(player)

                entry = {
                    "player_id": player_id,
                    **stats,
                }
                if player_name:
                    entry["player_name"] = player_name

                result[player_id] = entry
            except Exception as e:
                player_id_str = player.get("id") or player.get("player_id") or "unknown"
                logger.warning(
                    f"  [{team_abbr.upper()}] Error parsing shooting stats for player "
                    f"{player_id_str}: {e}"
                )
                continue

        return result

    def _extract_player_id(self, player: dict[str, Any]) -> int | None:
        """Extract player ID from player dict."""
        return _extract_player_id(player)

    def _extract_player_name(self, player: dict[str, Any]) -> str | None:
        """Extract player name from player dict."""
        return _extract_player_name(player)

    def _to_float(self, value: Any) -> float | None:
        """Convert value to float, return None if invalid."""
        return _to_float(value)

    def _to_int(self, value: Any) -> int | None:
        """Convert value to int, return None if invalid."""
        return _to_int(value)

    def _to_pct(self, value: Any) -> float | None:
        """Convert percentage value to decimal (0-1 range)."""
        return _to_pct(value)

    def _parse_minutes(self, value: Any) -> float | None:
        """Parse minutes, handling time format (32:15)."""
        return _parse_minutes(value)
