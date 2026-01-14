"""
StatPal API client with retry logic, backoff, and caching.
"""

import os
import time
import json
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime
from pathlib import Path

import requests
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)
from dotenv import load_dotenv

from .models import Game, Team, Player, PlayerStats

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)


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
        access_key: Optional[str] = None,
        base_url: Optional[str] = None,
        cache_dir: Optional[Path] = None,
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
                "Authorization": f"Bearer {self.access_key}",
                "Content-Type": "application/json",
            }
        )

    def _get_cache_path(self, cache_key: str) -> Path:
        """Get cache file path for a given key."""
        return self.cache_dir / f"{cache_key}.json"

    def _get_from_cache(self, cache_key: str) -> Optional[Dict[str, Any]]:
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
            with open(cache_path, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load cache for {cache_key}: {e}")
            return None

    def _save_to_cache(self, cache_key: str, data: Dict[str, Any]) -> None:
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
        self, endpoint: str, params: Optional[Dict[str, Any]] = None, use_cache: bool = True
    ) -> Dict[str, Any]:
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

        # Make API request
        logger.info(f"Making API request to {endpoint}")
        response = self.session.get(url, params=params)
        response.raise_for_status()

        data = response.json()

        # Save to cache
        if use_cache:
            self._save_to_cache(cache_key, data)

        return data

    def get_games(
        self, date: Optional[datetime] = None, team_id: Optional[int] = None
    ) -> List[Game]:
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

    def get_team(self, team_id: int) -> Optional[Team]:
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

    def get_teams(self) -> List[Team]:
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

    def get_player(self, player_id: int) -> Optional[Player]:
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

    def get_team_roster(self, team_id: int) -> List[Player]:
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

    def get_injured_players(self, team_id: Optional[int] = None) -> List[Player]:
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

    def get_player_stats(self, player_id: int, game_id: Optional[int] = None) -> List[PlayerStats]:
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

    def get_season_schedule(self) -> Dict[str, Any]:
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

    def get_daily_games(self, day_offset: str, use_cache: bool = False) -> Dict[str, Any]:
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

    def get_standings(self, use_cache: bool = True) -> Dict[str, Any]:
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

    def get_roster_by_abbr(self, team_abbr: str, use_cache: bool = True) -> Dict[str, Any]:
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

    def get_injuries_by_abbr(self, team_abbr: str, use_cache: bool = False) -> Dict[str, Any]:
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
