"""
NBA API Client for accessing nba_api endpoints.

Provides unified access with:
- Rate limiting
- Error handling with retries
- Response transformation to match existing DB schema
- File-based caching with TTL
"""

import hashlib
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from nba_api.stats.endpoints import (
    boxscoretraditionalv2,
    commonteamroster,
    leaguedashplayerstats,
    leaguegamefinder,
    leaguestandings,
    scoreboardv2,
)

from src.utils.rate_limiter import RateLimiter

from .team_mapper import NBA_TO_PROJECT_ABBR, TeamIdMapper, get_team_mapper

logger = logging.getLogger(__name__)


def get_current_season() -> str:
    """
    Get current NBA season in 'YYYY-YY' format.

    NBA season starts in October. Before October, use previous year.

    Returns:
        Season string like '2024-25'
    """
    now = datetime.now()
    year = now.year if now.month >= 10 else now.year - 1
    return f"{year}-{str(year + 1)[-2:]}"


def get_season_year() -> int:
    """
    Get current NBA season year (start year).

    Returns:
        Season start year (e.g., 2024 for 2024-25 season)
    """
    now = datetime.now()
    return now.year if now.month >= 10 else now.year - 1


def _safe_int(value: Any, default: int = 0) -> int:
    """Safely convert a value to int, handling NaN and None.

    Args:
        value: Value to convert (could be float, int, NaN, None, etc.)
        default: Default value if conversion fails

    Returns:
        Integer value or default
    """
    import math

    if value is None:
        return default
    try:
        # Check for NaN (only applicable to floats)
        if isinstance(value, float) and math.isnan(value):
            return default
        return int(value)
    except (ValueError, TypeError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Safely convert a value to float, handling NaN and None.

    Args:
        value: Value to convert
        default: Default value if conversion fails

    Returns:
        Float value or default
    """
    import math

    if value is None:
        return default
    try:
        result = float(value)
        if math.isnan(result):
            return default
        return result
    except (ValueError, TypeError):
        return default


class NbaApiClient:
    """
    Unified client for nba_api endpoints.

    Features:
    - Built-in rate limiting (default 0.6s between calls)
    - Team ID mapping (abbreviation <-> nba_api ID)
    - Response transformation to match existing DB schema
    - Error handling with retries

    Example:
        client = NbaApiClient()

        # Get all standings (single API call)
        standings = client.get_standings(season=2024)

        # Get all player stats (single API call)
        stats = client.get_all_player_stats(season=2024)

        # Get team roster (per-team call)
        roster = client.get_team_roster("atl", season=2024)
    """

    # Custom headers to avoid blocks from NBA.com
    DEFAULT_HEADERS = {
        "Host": "stats.nba.com",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Referer": "https://www.nba.com/",
        "Origin": "https://www.nba.com",
        "x-nba-stats-origin": "stats",
        "x-nba-stats-token": "true",
    }

    def __init__(
        self,
        rate_limit_seconds: float = 0.6,
        max_retries: int = 3,
        retry_delay: float = 2.0,
        cache_dir: Path | str | None = None,
        cache_ttl: int = 3600,
        timeout: int = 60,
    ):
        """
        Initialize NBA API client.

        Args:
            rate_limit_seconds: Minimum seconds between API calls (default 0.6)
            max_retries: Maximum retry attempts on failure (default 3)
            retry_delay: Base delay between retries in seconds (default 2.0)
            cache_dir: Directory for caching responses (default: cache/nba_api)
            cache_ttl: Cache time-to-live in seconds (default: 1 hour)
            timeout: Request timeout in seconds (default: 60)
        """
        self.team_mapper = get_team_mapper()
        self.rate_limiter = RateLimiter(interval_seconds=rate_limit_seconds)
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.timeout = timeout
        self.headers = self.DEFAULT_HEADERS.copy()

        # Caching configuration
        if cache_dir is None:
            self.cache_dir = Path("cache/nba_api")
        else:
            self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl = cache_ttl

    def _wait_for_rate_limit(self) -> None:
        """Wait for rate limiter before making API call."""
        wait_time = self.rate_limiter.wait()
        if wait_time > 0:
            logger.debug(f"Rate limiter waited {wait_time:.2f}s")

    def _get_cache_key(self, method_name: str, params: dict[str, Any]) -> str:
        """Generate a unique cache key from method name and parameters."""
        params_str = json.dumps(params, sort_keys=True)
        hash_input = f"{method_name}:{params_str}"
        return hashlib.md5(hash_input.encode()).hexdigest()

    def _get_cache_path(self, cache_key: str) -> Path:
        """Get cache file path for a given key."""
        return self.cache_dir / f"{cache_key}.json"

    def _get_from_cache(self, cache_key: str) -> dict[str, Any] | list | None:
        """
        Retrieve data from cache if valid.

        Args:
            cache_key: Cache key

        Returns:
            Cached data or None if not found/expired
        """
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
                data = json.load(f)
                logger.debug(f"Cache hit for {cache_key}")
                return data
        except Exception as e:
            logger.warning(f"Failed to load cache for {cache_key}: {e}")
            return None

    def _save_to_cache(self, cache_key: str, data: dict[str, Any] | list) -> None:
        """
        Save data to cache.

        Args:
            cache_key: Cache key
            data: Data to cache
        """
        cache_path = self._get_cache_path(cache_key)
        try:
            with open(cache_path, "w") as f:
                json.dump(data, f)
            logger.debug(f"Saved to cache: {cache_key}")
        except Exception as e:
            logger.warning(f"Failed to save cache for {cache_key}: {e}")

    def _call_with_retry(self, func, *args, **kwargs) -> Any:
        """
        Call function with retry logic.

        Args:
            func: Function to call
            *args: Positional arguments
            **kwargs: Keyword arguments

        Returns:
            Function result

        Raises:
            Exception: If all retries fail
        """
        last_exception = None

        for attempt in range(self.max_retries):
            try:
                self._wait_for_rate_limit()
                return func(*args, **kwargs)
            except Exception as e:
                last_exception = e
                delay = self.retry_delay * (2**attempt)  # Exponential backoff
                logger.warning(
                    f"API call failed (attempt {attempt + 1}/{self.max_retries}): {e}. "
                    f"Retrying in {delay:.1f}s..."
                )
                time.sleep(delay)

        logger.error(f"API call failed after {self.max_retries} attempts")
        raise last_exception

    def _format_season(self, season: int | str | None) -> str:
        """
        Format season to 'YYYY-YY' format expected by nba_api.

        Args:
            season: Season year (int like 2024) or string (like '2024-25')

        Returns:
            Season string in 'YYYY-YY' format
        """
        if season is None:
            return get_current_season()

        if isinstance(season, str):
            # Already in correct format
            if "-" in season:
                return season
            # Just year, convert to season format
            year = int(season)
        else:
            year = season

        return f"{year}-{str(year + 1)[-2:]}"

    def _normalize_team_abbr(self, nba_abbr: str | None) -> str:
        """Normalize NBA abbreviation to project (lowercase) form."""
        if not nba_abbr:
            return ""
        return NBA_TO_PROJECT_ABBR.get(nba_abbr.upper(), nba_abbr.lower())

    def _parse_minutes(self, value: Any) -> float | None:
        """Parse minutes in MM:SS or float form."""
        if value is None:
            return None
        try:
            if isinstance(value, str) and ":" in value:
                minutes, seconds = value.split(":")
                return float(minutes) + float(seconds) / 60.0
            return float(value)
        except (ValueError, TypeError):
            return None

    def _normalize_game_status(self, status_text: str | None) -> str:
        """Normalize nba_api game status text."""
        if not status_text:
            return "Unknown"

        status_lower = status_text.lower().strip()
        if "final" in status_lower:
            return "After Over Time" if "ot" in status_lower else "Finished"
        if "scheduled" in status_lower or "preview" in status_lower:
            return "Scheduled"
        if "postponed" in status_lower:
            return "Postponed"
        if "halftime" in status_lower or "q" in status_lower or "in progress" in status_lower:
            return "In Progress"

        return status_text

    def get_standings(self, season: int | str | None = None) -> list[dict]:
        """
        Get standings for all 30 teams.

        Single API call returns complete standings data.

        Args:
            season: Season year (e.g., 2024) or None for current season

        Returns:
            List of dicts with standings data matching StandingRecord schema:
            - team_abbr, conference, division
            - wins, losses, win_pct
            - home_wins, home_losses, away_wins, away_losses
            - last_10_wins, last_10_losses
            - streak_type, streak_length
            - rank_conference, rank_overall
            - games_behind
        """
        season_str = self._format_season(season)
        logger.info(f"Fetching standings for season {season_str}...")

        def fetch():
            standings = leaguestandings.LeagueStandings(
                league_id="00",
                season=season_str,
                season_type="Regular Season",
                headers=self.headers,
                timeout=self.timeout,
            )
            return standings.get_data_frames()[0]

        df = self._call_with_retry(fetch)
        logger.info(f"Received standings for {len(df)} teams")

        return self._transform_standings(df, season)

    def _transform_standings(self, df, season: int | str | None) -> list[dict]:
        """Transform standings DataFrame to match DB schema."""
        results = []

        for _, row in df.iterrows():
            # Parse home/away records (format: "15-5")
            home_record = str(row.get("HOME", "0-0"))
            away_record = str(row.get("ROAD", "0-0"))
            home_wins, home_losses = self._parse_record(home_record)
            away_wins, away_losses = self._parse_record(away_record)

            # Parse last 10 games (format: "7-3")
            l10 = str(row.get("L10", "0-0"))
            last_10_wins, last_10_losses = self._parse_record(l10)

            # Parse streak (format: "W5" or "L3")
            streak_str = str(row.get("strCurrentStreak", ""))
            streak_type, streak_length = self._parse_streak(streak_str)

            # Get team abbreviation (lowercase for project compatibility)
            nba_team_id = row.get("TeamID", row.get("TEAM_ID"))
            if nba_team_id:
                try:
                    team_abbr = self.team_mapper.nba_id_to_abbr(int(nba_team_id))
                except (ValueError, TypeError):
                    team_abbr = ""
            else:
                nba_abbr = row.get("TeamAbbreviation", row.get("TEAM_ABBREVIATION", ""))
                team_abbr = self._normalize_team_abbr(str(nba_abbr))

            # Determine season year
            if season is None:
                season_year = get_season_year()
            elif isinstance(season, str) and "-" in season:
                season_year = int(season.split("-")[0])
            else:
                season_year = int(season)

            results.append(
                {
                    "team_abbr": team_abbr,
                    "season": season_year,
                    "conference": row.get("Conference", ""),
                    "division": row.get("Division", ""),
                    "wins": _safe_int(row.get("WINS"), 0),
                    "losses": _safe_int(row.get("LOSSES"), 0),
                    "win_pct": _safe_float(row.get("WinPCT"), 0.0),
                    "home_wins": home_wins,
                    "home_losses": home_losses,
                    "home_record": home_record,
                    "away_wins": away_wins,
                    "away_losses": away_losses,
                    "away_record": away_record,
                    "last_10_wins": last_10_wins,
                    "last_10_losses": last_10_losses,
                    "streak_type": streak_type,
                    "streak_length": streak_length,
                    "streak": streak_str,
                    "rank_conference": _safe_int(row.get("PlayoffRank"), 0),
                    "rank_overall": _safe_int(row.get("LeagueRank"), 0),
                    "games_behind": _safe_float(row.get("ConferenceGamesBack"), 0.0),
                }
            )

        return results

    def _parse_record(self, record_str: str) -> tuple[int, int]:
        """Parse record string like '15-5' to (wins, losses)."""
        try:
            if not record_str or record_str == "-":
                return 0, 0
            parts = record_str.split("-")
            if len(parts) == 2:
                return int(parts[0]), int(parts[1])
        except (ValueError, AttributeError):
            pass
        return 0, 0

    def _parse_streak(self, streak_str: str) -> tuple[str, int]:
        """Parse streak string like 'W5' to ('W', 5)."""
        try:
            if not streak_str or len(streak_str) < 2:
                return "", 0
            streak_type = streak_str[0].upper()
            streak_length = int(streak_str[1:])
            return streak_type, streak_length
        except (ValueError, IndexError):
            return "", 0

    def get_all_player_stats(
        self,
        season: int | str | None = None,
        per_mode: str = "PerGame",
    ) -> list[dict]:
        """
        Get season stats for all players.

        Single API call returns all players' statistics.

        Args:
            season: Season year (e.g., 2024) or None for current season
            per_mode: Stats mode - 'PerGame', 'Totals', 'Per36', etc.

        Returns:
            List of dicts with player stats matching PlayerSeasonStatsRecord schema:
            - player_id, player_name, team_abbr
            - games_played, ppg, apg, rpg, mpg
            - fg_pct, three_p_pct, ft_pct
            - spg, bpg, topg
        """
        season_str = self._format_season(season)
        logger.info(f"Fetching player stats for season {season_str}...")

        def fetch():
            stats = leaguedashplayerstats.LeagueDashPlayerStats(
                season=season_str,
                season_type_all_star="Regular Season",
                per_mode_detailed=per_mode,
                headers=self.headers,
                timeout=self.timeout,
            )
            return stats.get_data_frames()[0]

        df = self._call_with_retry(fetch)
        logger.info(f"Received stats for {len(df)} players")

        return self._transform_player_stats(df, season)

    def _transform_player_stats(self, df, season: int | str | None) -> list[dict]:
        """Transform player stats DataFrame to match DB schema."""
        results = []

        # Determine season year
        if season is None:
            season_year = get_season_year()
        elif isinstance(season, str) and "-" in season:
            season_year = int(season.split("-")[0])
        else:
            season_year = int(season)

        for _, row in df.iterrows():
            player_id = row.get("PLAYER_ID")
            if not player_id:
                continue

            team_id = row.get("TEAM_ID")
            team_abbr = ""
            if team_id:
                try:
                    team_abbr = self.team_mapper.nba_id_to_abbr(int(team_id))
                except (ValueError, TypeError):
                    team_abbr = ""

            results.append(
                {
                    "player_id": str(player_id),
                    "player_name": row.get("PLAYER_NAME", ""),
                    "team_abbr": team_abbr,
                    "season": season_year,
                    "games_played": int(row.get("GP", 0)),
                    "ppg": float(row.get("PTS", 0.0)),
                    "apg": float(row.get("AST", 0.0)),
                    "rpg": float(row.get("REB", 0.0)),
                    "mpg": float(row.get("MIN", 0.0)),
                    "fg_pct": float(row.get("FG_PCT", 0.0)),
                    "three_p_pct": float(row.get("FG3_PCT", 0.0)),
                    "ft_pct": float(row.get("FT_PCT", 0.0)),
                    "spg": float(row.get("STL", 0.0)),
                    "bpg": float(row.get("BLK", 0.0)),
                    "topg": float(row.get("TOV", 0.0)),
                }
            )

        return results

    def get_team_roster(
        self,
        team_abbr: str,
        season: int | str | None = None,
    ) -> list[dict]:
        """
        Get roster for a specific team.

        Args:
            team_abbr: Team abbreviation (e.g., "atl", "ATL")
            season: Season year or None for current season

        Returns:
            List of dicts with player info matching PlayerRecord schema:
            - player_id, name, position, age, jersey_number
        """
        season_str = self._format_season(season)
        nba_team_id = self.team_mapper.abbr_to_nba_id(team_abbr)

        logger.info(f"Fetching roster for {team_abbr} (ID: {nba_team_id})...")

        def fetch():
            roster = commonteamroster.CommonTeamRoster(
                team_id=nba_team_id,
                season=season_str,
                headers=self.headers,
                timeout=self.timeout,
            )
            return roster.get_data_frames()[0]

        df = self._call_with_retry(fetch)
        logger.info(f"Received {len(df)} players for {team_abbr}")

        normalized_abbr = self.team_mapper.nba_id_to_abbr(nba_team_id)
        return self._transform_roster(df, normalized_abbr, season)

    def _transform_roster(
        self, df, team_abbr: str, season: int | str | None
    ) -> list[dict]:
        """Transform roster DataFrame to match DB schema."""
        results = []

        # Determine season year
        if season is None:
            season_year = get_season_year()
        elif isinstance(season, str) and "-" in season:
            season_year = int(season.split("-")[0])
        else:
            season_year = int(season)

        for _, row in df.iterrows():
            player_id = row.get("PLAYER_ID")
            if not player_id:
                continue

            # Parse jersey number
            jersey_num = row.get("NUM", "")
            try:
                jersey_number = int(jersey_num) if jersey_num else None
            except (ValueError, TypeError):
                jersey_number = None

            # Parse age
            age = row.get("AGE")
            try:
                age = int(age) if age else None
            except (ValueError, TypeError):
                age = None

            results.append(
                {
                    "player_id": str(player_id),
                    "name": row.get("PLAYER", ""),
                    "team_abbr": team_abbr.lower(),
                    "season": season_year,
                    "position": row.get("POSITION", ""),
                    "age": age,
                    "jersey_number": jersey_number,
                    # nba_api doesn't provide salary
                    "salary": None,
                }
            )

        return results

    def get_all_rosters(self, season: int | str | None = None) -> list[dict]:
        """
        Get rosters for all 30 teams.

        Note: This makes 30 API calls (one per team).

        Args:
            season: Season year or None for current season

        Returns:
            List of all players across all teams
        """
        all_players = []

        for team_abbr in self.team_mapper.all_abbreviations:
            try:
                roster = self.get_team_roster(team_abbr, season)
                all_players.extend(roster)
            except Exception as e:
                logger.error(f"Failed to fetch roster for {team_abbr}: {e}")

        logger.info(f"Total players fetched: {len(all_players)}")
        return all_players

    def get_games_for_date(self, game_date: datetime) -> list[dict]:
        """
        Get all games for a specific date using nba_api scoreboard.

        Args:
            game_date: Date to fetch games for

        Returns:
            List of dicts with game data:
            - game_id, home_team_id, away_team_id
            - game_date, season, status, is_completed
            - home_team_score, away_team_score, venue
        """
        date_str = game_date.strftime("%m/%d/%Y")
        logger.info(f"Fetching games for {date_str}...")

        def fetch():
            scoreboard = scoreboardv2.ScoreboardV2(
                game_date=date_str,
                headers=self.headers,
                timeout=self.timeout,
            )
            return scoreboard.get_data_frames()

        frames = self._call_with_retry(fetch)
        game_header = frames[0] if frames else None
        line_score = frames[1] if len(frames) > 1 else None

        if game_header is None or game_header.empty:
            return []

        score_map: dict[int, int] = {}
        if line_score is not None and not line_score.empty:
            for _, row in line_score.iterrows():
                try:
                    team_id = int(row.get("TEAM_ID"))
                except (TypeError, ValueError):
                    continue
                score_map[team_id] = int(row.get("PTS", 0) or 0)

        results = []
        for _, row in game_header.iterrows():
            try:
                game_id = int(row.get("GAME_ID"))
            except (TypeError, ValueError):
                continue
            home_team_id = int(row.get("HOME_TEAM_ID"))
            away_team_id = int(row.get("VISITOR_TEAM_ID"))
            status_text = row.get("GAME_STATUS_TEXT")
            status = self._normalize_game_status(status_text)
            is_completed = status in ("Finished", "After Over Time")

            results.append(
                {
                    "game_id": game_id,
                    "home_team_id": home_team_id,
                    "away_team_id": away_team_id,
                    "game_date": game_date.date(),
                    "season": get_season_year(),
                    "home_team_score": score_map.get(home_team_id),
                    "away_team_score": score_map.get(away_team_id),
                    "status": status,
                    "is_completed": is_completed,
                    "venue": row.get("ARENA_NAME"),
                }
            )

        return results

    def get_season_games(
        self,
        season: int | str,
        season_type: str = "Regular Season",
    ) -> list[dict]:
        """
        Get completed games for a season using nba_api league game finder.

        Args:
            season: Season year (e.g., 2024) or season string
            season_type: "Regular Season" or "Playoffs"

        Returns:
            List of dicts with game data (one per game_id).
        """
        season_str = self._format_season(season)
        logger.info(f"Fetching season games for {season_str} ({season_type})...")

        def fetch():
            finder = leaguegamefinder.LeagueGameFinder(
                league_id_nullable="00",
                season_nullable=season_str,
                season_type_nullable=season_type,
                headers=self.headers,
                timeout=self.timeout,
            )
            return finder.get_data_frames()[0]

        df = self._call_with_retry(fetch)
        if df is None or df.empty:
            return []

        games: dict[int, dict] = {}

        for _, row in df.iterrows():
            try:
                game_id = int(row.get("GAME_ID"))
                team_id = int(row.get("TEAM_ID"))
            except (TypeError, ValueError):
                continue

            matchup = str(row.get("MATCHUP", ""))
            is_home = "vs." in matchup
            points = row.get("PTS")

            game_date_str = row.get("GAME_DATE")
            try:
                game_date = datetime.strptime(game_date_str, "%Y-%m-%d").date()
            except (TypeError, ValueError):
                continue

            entry = games.setdefault(
                game_id,
                {
                    "game_id": game_id,
                    "home_team_id": None,
                    "away_team_id": None,
                    "game_date": game_date,
                    "season": int(season_str.split("-")[0]),
                    "home_team_score": None,
                    "away_team_score": None,
                    "status": "Finished",
                    "is_completed": True,
                    "venue": None,
                },
            )

            if is_home:
                entry["home_team_id"] = team_id
                entry["home_team_score"] = int(points) if points is not None else None
            else:
                entry["away_team_id"] = team_id
                entry["away_team_score"] = int(points) if points is not None else None

        return [game for game in games.values() if game["home_team_id"] and game["away_team_id"]]

    def get_boxscore_player_stats(self, game_id: int | str) -> list[dict]:
        """
        Get per-player boxscore stats for a game.

        Args:
            game_id: nba_api game ID

        Returns:
            List of dicts with player stat fields.
        """
        logger.info(f"Fetching boxscore for game {game_id}...")

        # nba_api expects game IDs as 10-digit zero-padded strings
        padded_game_id = str(game_id).zfill(10)

        def fetch():
            boxscore = boxscoretraditionalv2.BoxScoreTraditionalV2(
                game_id=padded_game_id,
                headers=self.headers,
                timeout=self.timeout,
            )
            return boxscore.get_data_frames()[0]

        df = self._call_with_retry(fetch)
        if df is None or df.empty:
            return []

        results = []
        for _, row in df.iterrows():
            player_id = row.get("PLAYER_ID")
            team_id = row.get("TEAM_ID")
            if not player_id or not team_id:
                continue

            results.append(
                {
                    "player_id": str(player_id),
                    "team_id": int(team_id),
                    "minutes_played": self._parse_minutes(row.get("MIN")),
                    "points": _safe_int(row.get("PTS")),
                    "rebounds": _safe_int(row.get("REB")),
                    "assists": _safe_int(row.get("AST")),
                    "steals": _safe_int(row.get("STL")),
                    "blocks": _safe_int(row.get("BLK")),
                    "turnovers": _safe_int(row.get("TO")),
                    "fouls": _safe_int(row.get("PF")),
                    "fg_made": _safe_int(row.get("FGM")),
                    "fg_attempted": _safe_int(row.get("FGA")),
                    "three_pt_made": _safe_int(row.get("FG3M")),
                    "three_pt_attempted": _safe_int(row.get("FG3A")),
                }
            )

        return results

    def get_expected_game_count(
        self,
        target_date: datetime,
        use_cache: bool = True,
    ) -> int | None:
        """
        Get expected game count for a specific date.

        Uses the scoreboard API to determine how many games are scheduled.

        Args:
            target_date: Date to check
            use_cache: Whether to use caching (default True)

        Returns:
            Number of games expected for the date, or None if lookup fails
        """
        cache_key = self._get_cache_key(
            "expected_game_count",
            {"date": target_date.strftime("%Y-%m-%d")},
        )

        if use_cache:
            cached = self._get_from_cache(cache_key)
            if cached is not None:
                return cached.get("count")

        try:
            games = self.get_games_for_date(target_date)
            count = len(games)

            if use_cache:
                self._save_to_cache(cache_key, {"count": count})

            logger.info(f"API reports {count} games for {target_date.date()}")
            return count
        except Exception as e:
            logger.warning(f"Failed to fetch expected game count: {e}")
            return None
