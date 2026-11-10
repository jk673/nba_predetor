"""
ESPN scoreboard client and event parsing.

ESPN's site API is public but unofficial: no key, no documentation, no SLA.
Raw responses are therefore cached to disk so games can be re-parsed if the
response format changes. See docs/data_sources/espn.md for the data semantics.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from src.teams import resolve_team_abbr
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff

logger = logging.getLogger(__name__)

ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
DEFAULT_CACHE_DIR = Path("data/raw/espn/scoreboard")

# NBA game dates follow the US Eastern calendar day of tip-off.
GAME_DATE_TZ = ZoneInfo("America/New_York")

# ESPN season types stored in the games table. Preseason (1) is excluded.
SEASON_TYPE_REGULAR = 2
SEASON_TYPE_POSTSEASON = 3
SEASON_TYPE_PLAY_IN = 5
INCLUDED_SEASON_TYPES: frozenset[int] = frozenset(
    {SEASON_TYPE_REGULAR, SEASON_TYPE_POSTSEASON, SEASON_TYPE_PLAY_IN}
)

# ESPN status name -> status vocabulary already used in the games table
STATUS_MAP: dict[str, str] = {
    "STATUS_FINAL": "Finished",
    "STATUS_SCHEDULED": "Scheduled",
    "STATUS_IN_PROGRESS": "In Progress",
    "STATUS_HALFTIME": "In Progress",
    "STATUS_END_PERIOD": "In Progress",
    "STATUS_DELAYED": "In Progress",
    "STATUS_POSTPONED": "Postponed",
    "STATUS_CANCELED": "Cancelled",
    "STATUS_SUSPENDED": "Suspended",
}
REGULATION_PERIODS = 4
STATUSES_WITH_SCORE: frozenset[str] = frozenset({"Finished", "After Over Time", "In Progress"})


def eastern_today() -> date:
    """Current calendar date in US Eastern time."""
    return datetime.now(GAME_DATE_TZ).date()


def normalize_espn_status(status: dict[str, Any]) -> str:
    """
    Map an ESPN competition status to the games-table status vocabulary.

    A final game that went past four periods is "After Over Time", matching the
    existing convention.
    """
    name = (status.get("type") or {}).get("name", "")
    normalized = STATUS_MAP.get(name)
    if normalized is None:
        logger.warning(f"Unknown ESPN status: {name!r}")
        return name or "Unknown"
    if normalized == "Finished" and int(status.get("period") or 0) > REGULATION_PERIODS:
        return "After Over Time"
    return normalized


def _parse_score(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def event_skip_reason(event: dict[str, Any]) -> str | None:
    """
    Return why an ESPN event is not stored as a game, or None if it should be.

    Skipped: preseason, All-Star events, and anything not played between two
    of the 30 NBA teams.
    """
    season_type = (event.get("season") or {}).get("type")
    if season_type not in INCLUDED_SEASON_TYPES:
        return f"season_type_{season_type}"

    competitions = event.get("competitions") or []
    if not competitions:
        return "no_competition"
    competition = competitions[0]

    if (competition.get("type") or {}).get("abbreviation") == "ALLSTAR":
        return "all_star"

    sides = {c.get("homeAway"): c for c in competition.get("competitors") or []}
    if set(sides) != {"home", "away"}:
        return "missing_competitor"
    for side in sides.values():
        team = side.get("team") or {}
        if resolve_team_abbr(team.get("abbreviation")) is None:
            return "non_nba_team"
    return None


def parse_event(event: dict[str, Any]) -> dict[str, Any] | None:
    """
    Convert one ESPN scoreboard event into a game dict, or None if it is skipped.

    Returned keys: game_id, date, season, status, venue, home_abbr, away_abbr,
    home_score, away_score. Teams are canonical abbreviations (src.teams);
    the caller maps them to team primary keys.

    - season is the start year (2025 for 2025-26); ESPN reports the end year.
    - date is the US Eastern calendar day of tip-off.
    - scores are None unless the game has started.
    """
    if event_skip_reason(event) is not None:
        return None

    competition = event["competitions"][0]
    sides = {c["homeAway"]: c for c in competition["competitors"]}
    status = normalize_espn_status(competition.get("status") or {})
    has_score = status in STATUSES_WITH_SCORE

    tipoff_utc = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))

    return {
        "game_id": int(event["id"]),
        "date": tipoff_utc.astimezone(GAME_DATE_TZ).date(),
        "season": int(event["season"]["year"]) - 1,
        "status": status,
        "venue": (competition.get("venue") or {}).get("fullName"),
        "home_abbr": resolve_team_abbr(sides["home"]["team"]["abbreviation"]),
        "away_abbr": resolve_team_abbr(sides["away"]["team"]["abbreviation"]),
        "home_score": _parse_score(sides["home"].get("score")) if has_score else None,
        "away_score": _parse_score(sides["away"].get("score")) if has_score else None,
    }


def is_settled(scoreboard: dict[str, Any]) -> bool:
    """True if no event on the scoreboard can still change (none upcoming or live)."""
    for event in scoreboard.get("events") or []:
        for competition in event.get("competitions") or []:
            state = ((competition.get("status") or {}).get("type") or {}).get("state")
            if state != "post":
                return False
    return True


class ESPNClient:
    """Fetches daily NBA scoreboards from ESPN with retry, pacing and a raw cache."""

    def __init__(
        self,
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
        interval_seconds: float = 0.3,
        timeout: float = 30.0,
        session: requests.Session | None = None,
        rate_limiter: RateLimiter | None = None,
    ):
        """
        Args:
            cache_dir: Directory for raw JSON responses; None disables caching
            interval_seconds: Minimum seconds between network requests
            timeout: Per-request timeout in seconds
            session: HTTP session (injectable for tests)
            rate_limiter: Custom rate limiter (injectable for tests)
        """
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.timeout = timeout
        self.session = session or requests.Session()
        self.rate_limiter = rate_limiter or RateLimiter(interval_seconds=interval_seconds)

    def _cache_path(self, day: date) -> Path | None:
        if self.cache_dir is None:
            return None
        return self.cache_dir / f"{day:%Y%m%d}.json"

    def _fetch(self, day: date) -> dict[str, Any]:
        response = self.session.get(
            ESPN_SCOREBOARD_URL, params={"dates": f"{day:%Y%m%d}"}, timeout=self.timeout
        )
        response.raise_for_status()
        return response.json()

    def get_scoreboard(self, day: date, today: date | None = None) -> dict[str, Any]:
        """
        Return ESPN's scoreboard for one US Eastern calendar day.

        A cached response is used when present. Responses are cached only for
        past days whose games are all settled, so live or upcoming days are
        always re-fetched.

        Args:
            day: Game date (US Eastern)
            today: Override for the current Eastern date (for tests)
        """
        path = self._cache_path(day)
        if path is not None and path.exists():
            return json.loads(path.read_text(encoding="utf-8"))

        self.rate_limiter.wait()
        scoreboard = retry_with_backoff(self._fetch, args=(day,), logger=logger)

        today = today or eastern_today()
        if path is not None and day < today and is_settled(scoreboard):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(scoreboard), encoding="utf-8")
        return scoreboard
