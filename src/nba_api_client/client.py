"""
NBA API Client for accessing nba_api endpoints.

Provides unified access with:
- Rate limiting
- Error handling with retries
- Response transformation to match existing DB schema
"""

import logging
import time
from datetime import datetime
from typing import Any

from nba_api.stats.endpoints import (
    commonteamroster,
    leaguedashplayerstats,
    leaguestandings,
)

from src.utils.rate_limiter import RateLimiter

from .team_mapper import TeamIdMapper, get_team_mapper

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

    def __init__(
        self,
        rate_limit_seconds: float = 0.6,
        max_retries: int = 3,
        retry_delay: float = 2.0,
    ):
        """
        Initialize NBA API client.

        Args:
            rate_limit_seconds: Minimum seconds between API calls (default 0.6)
            max_retries: Maximum retry attempts on failure (default 3)
            retry_delay: Base delay between retries in seconds (default 2.0)
        """
        self.team_mapper = get_team_mapper()
        self.rate_limiter = RateLimiter(interval_seconds=rate_limit_seconds)
        self.max_retries = max_retries
        self.retry_delay = retry_delay

    def _wait_for_rate_limit(self) -> None:
        """Wait for rate limiter before making API call."""
        wait_time = self.rate_limiter.wait()
        if wait_time > 0:
            logger.debug(f"Rate limiter waited {wait_time:.2f}s")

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
            nba_abbr = row.get("TeamAbbreviation", row.get("TEAM_ABBREVIATION", ""))
            team_abbr = nba_abbr.lower() if nba_abbr else ""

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
                    "wins": int(row.get("WINS", 0)),
                    "losses": int(row.get("LOSSES", 0)),
                    "win_pct": float(row.get("WinPCT", 0.0)),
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
                    "rank_conference": int(row.get("PlayoffRank", 0)),
                    "rank_overall": int(row.get("LeagueRank", 0)),
                    "games_behind": float(row.get("ConferenceGamesBack", 0.0)),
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

            team_abbr = str(row.get("TEAM_ABBREVIATION", "")).lower()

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
            )
            return roster.get_data_frames()[0]

        df = self._call_with_retry(fetch)
        logger.info(f"Received {len(df)} players for {team_abbr}")

        return self._transform_roster(df, team_abbr, season)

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
