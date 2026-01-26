#!/usr/bin/env python3
"""
Team standings and performance collection from StatPal API or nba_api.

This script collects current NBA team standings including:
- Overall and conference rankings
- Win/loss records (total, home, away)
- Conference and division info
- Form indicators (last_10, streak)

Acceptance Criteria:
- [T1] 30 teams' standings stored in standings table
- [T2] Conference (East/West) and division info stored
- [T3] last_10 and streak form indicators stored
- [T4] standings table DDL with proper constraints
- [T5] Safe parsing with validation for missing/abnormal values
- [T6] Daily upsert without duplicate inserts

Usage:
    python -m scripts.collect_standings [--dry-run] [--notify-on-failure] [--source {statpal,nba_api}]

Schedule:
    Designed to run daily once via GitHub Actions cron job.
"""

import argparse
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.nba_api_client import NbaApiClient
from src.statpal.client import StatPalClient
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


# Expected number of NBA teams
EXPECTED_TEAM_COUNT = 30

# Valid conferences
VALID_CONFERENCES = frozenset({"East", "West", "Eastern", "Western"})

# Conference normalization mapping
CONFERENCE_MAP = {
    "East": "East",
    "Eastern": "East",
    "West": "West",
    "Western": "West",
}

# Valid divisions by conference
VALID_DIVISIONS = {
    "East": frozenset({"Atlantic", "Central", "Southeast"}),
    "West": frozenset({"Northwest", "Pacific", "Southwest"}),
}

# Mapping from StatPal API team_id to team abbreviation
# This is needed because the standings API doesn't return team abbreviation
API_TEAM_ID_TO_ABBR = {
    2565: "lal",   # Los Angeles Lakers
    2566: "bos",   # Boston Celtics
    2620: "phx",   # Phoenix Suns
    2626: "orl",   # Orlando Magic
    2670: "lac",   # Los Angeles Clippers
    2676: "gs",    # Golden State Warriors
    2679: "utah",  # Utah Jazz
    2681: "atl",   # Atlanta Hawks
    2682: "cle",   # Cleveland Cavaliers
    2683: "mil",   # Milwaukee Bucks
    2684: "cha",   # Charlotte Hornets
    2685: "chi",   # Chicago Bulls
    2688: "dal",   # Dallas Mavericks
    2689: "sa",    # San Antonio Spurs
    2692: "hou",   # Houston Rockets
    2693: "no",    # New Orleans Pelicans
    2696: "mia",   # Miami Heat
    2701: "min",   # Minnesota Timberwolves
    2702: "det",   # Detroit Pistons
    2704: "okc",   # Oklahoma City Thunder
    2705: "mem",   # Memphis Grizzlies
    2707: "phi",   # Philadelphia 76ers
    2711: "tor",   # Toronto Raptors
    2712: "ny",    # New York Knicks
    2717: "wsh",   # Washington Wizards
    2718: "ind",   # Indiana Pacers
    2724: "sac",   # Sacramento Kings
    2727: "den",   # Denver Nuggets
    3049: "por",   # Portland Trail Blazers
    9554: "nj",    # Brooklyn Nets
}


@dataclass
class CollectionStats:
    """Statistics for a standings collection run."""

    teams_fetched: int = 0
    teams_inserted: int = 0
    teams_updated: int = 0
    teams_skipped: int = 0
    validation_errors: int = 0
    errors: int = 0
    error_details: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert stats to dictionary for logging."""
        return {
            "teams_fetched": self.teams_fetched,
            "teams_inserted": self.teams_inserted,
            "teams_updated": self.teams_updated,
            "teams_skipped": self.teams_skipped,
            "validation_errors": self.validation_errors,
            "errors": self.errors,
            "error_details": self.error_details[:10],  # Limit to first 10 errors
        }

    def log_summary(self) -> None:
        """Log a structured summary of collection stats."""
        logger.info("=" * 60)
        logger.info("STANDINGS COLLECTION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Teams fetched:           {self.teams_fetched}")
        logger.info(f"Teams inserted:          {self.teams_inserted}")
        logger.info(f"Teams updated:           {self.teams_updated}")
        logger.info(f"Teams skipped:           {self.teams_skipped}")
        logger.info(f"Validation errors:       {self.validation_errors}")
        logger.info(f"Errors:                  {self.errors}")
        if self.error_details:
            logger.info("-" * 60)
            logger.info("Error details:")
            for error in self.error_details[:5]:
                logger.info(f"  - {error}")
        logger.info("=" * 60)

        # Structured JSON log for machine parsing
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


def normalize_conference(raw_conference: str | None) -> str | None:
    """Normalize conference name to 'East' or 'West'."""
    if not raw_conference:
        return None

    # Try direct lookup
    normalized = CONFERENCE_MAP.get(raw_conference)
    if normalized:
        return normalized

    # Try case-insensitive lookup
    raw_lower = raw_conference.lower()
    if "east" in raw_lower:
        return "East"
    if "west" in raw_lower:
        return "West"

    return None


def parse_record(record_str: str | None) -> tuple[int, int]:
    """
    Parse a record string like '15-10' into wins and losses.

    Returns (0, 0) if parsing fails.
    """
    if not record_str:
        return 0, 0

    # Try various formats
    patterns = [
        r"(\d+)-(\d+)",  # "15-10"
        r"(\d+)W-(\d+)L",  # "15W-10L"
    ]

    for pattern in patterns:
        match = re.match(pattern, str(record_str).strip())
        if match:
            return int(match.group(1)), int(match.group(2))

    return 0, 0


def parse_streak(streak_str: str | None) -> tuple[str | None, int]:
    """
    Parse streak string like 'W5' or 'L3' into type and length.

    Returns (None, 0) if parsing fails.
    """
    if not streak_str:
        return None, 0

    # Common patterns: "W5", "L3", "Won 5", "Lost 3"
    patterns = [
        r"^([WL])(\d+)$",  # "W5" or "L3"
        r"^Won (\d+)$",  # "Won 5"
        r"^Lost (\d+)$",  # "Lost 3"
    ]

    streak_str = str(streak_str).strip()

    match = re.match(patterns[0], streak_str)
    if match:
        return match.group(1), int(match.group(2))

    match = re.match(patterns[1], streak_str, re.IGNORECASE)
    if match:
        return "W", int(match.group(1))

    match = re.match(patterns[2], streak_str, re.IGNORECASE)
    if match:
        return "L", int(match.group(1))

    return None, 0


def parse_games_behind(gb_str: str | None) -> float | None:
    """Parse games behind value."""
    if not gb_str:
        return None

    gb_str = str(gb_str).strip()

    # Handle "-" or "0" as 0.0 (conference leader)
    if gb_str in ("-", "0", "0.0", "--"):
        return 0.0

    try:
        return float(gb_str)
    except (ValueError, TypeError):
        return None


def get_current_season() -> int:
    """Determine the current NBA season year."""
    today = date.today()
    # NBA season starts in October
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


def generate_mock_standings() -> dict[str, Any]:
    """Generate mock standings data for testing without API access."""
    teams_data = [
        # Eastern Conference
        ("Boston Celtics", "BOS", "East", "Atlantic"),
        ("New York Knicks", "NYK", "East", "Atlantic"),
        ("Philadelphia 76ers", "PHI", "East", "Atlantic"),
        ("Brooklyn Nets", "BKN", "East", "Atlantic"),
        ("Toronto Raptors", "TOR", "East", "Atlantic"),
        ("Cleveland Cavaliers", "CLE", "East", "Central"),
        ("Milwaukee Bucks", "MIL", "East", "Central"),
        ("Indiana Pacers", "IND", "East", "Central"),
        ("Detroit Pistons", "DET", "East", "Central"),
        ("Chicago Bulls", "CHI", "East", "Central"),
        ("Miami Heat", "MIA", "East", "Southeast"),
        ("Orlando Magic", "ORL", "East", "Southeast"),
        ("Atlanta Hawks", "ATL", "East", "Southeast"),
        ("Charlotte Hornets", "CHA", "East", "Southeast"),
        ("Washington Wizards", "WAS", "East", "Southeast"),
        # Western Conference
        ("Oklahoma City Thunder", "OKC", "West", "Northwest"),
        ("Denver Nuggets", "DEN", "West", "Northwest"),
        ("Minnesota Timberwolves", "MIN", "West", "Northwest"),
        ("Utah Jazz", "UTA", "West", "Northwest"),
        ("Portland Trail Blazers", "POR", "West", "Northwest"),
        ("Golden State Warriors", "GSW", "West", "Pacific"),
        ("Los Angeles Lakers", "LAL", "West", "Pacific"),
        ("Los Angeles Clippers", "LAC", "West", "Pacific"),
        ("Phoenix Suns", "PHX", "West", "Pacific"),
        ("Sacramento Kings", "SAC", "West", "Pacific"),
        ("Houston Rockets", "HOU", "West", "Southwest"),
        ("Dallas Mavericks", "DAL", "West", "Southwest"),
        ("Memphis Grizzlies", "MEM", "West", "Southwest"),
        ("New Orleans Pelicans", "NOP", "West", "Southwest"),
        ("San Antonio Spurs", "SAS", "West", "Southwest"),
    ]

    standings = []
    for i, (name, abbr, conf, div) in enumerate(teams_data):
        wins = max(1, 30 - i)
        losses = max(1, 10 + i)
        standings.append(
            {
                "team_id": i + 1,
                "name": name,
                "abbreviation": abbr,
                "conference": conf,
                "division": div,
                "wins": wins,
                "losses": losses,
                "home": f"{wins // 2 + 2}-{losses // 2}",
                "away": f"{wins // 2 - 2}-{losses // 2}",
                "last_10": f"{min(7, 10 - i // 3)}-{max(3, i // 3)}",
                "streak": "W3" if i % 3 == 0 else "L2",
                "gb": "-" if i == 0 else str(i * 0.5),
                "rank_conference": (i % 15) + 1,
            }
        )

    return {"standings": standings}


class StandingsCollector:
    """Handles collection of NBA team standings."""

    def __init__(
        self,
        dry_run: bool = False,
        notify_webhook: str | None = None,
        use_mock: bool = False,
        rate_limiter: RateLimiter | None = None,
        source: str = "statpal",
    ):
        """
        Initialize the standings collector.

        Args:
            dry_run: If True, don't write to database
            notify_webhook: Webhook URL for failure notifications
            use_mock: If True, use mock data instead of API (for testing)
            rate_limiter: Optional rate limiter for API calls
            source: Data source - "statpal" or "nba_api"
        """
        self.source = source.lower()
        if self.source == "nba_api":
            self.client = NbaApiClient(rate_limit_seconds=0.6)
        else:
            self.client = StatPalClient()
        self.repo = DatabaseRepository() if not dry_run else None
        self.dry_run = dry_run
        self.use_mock = use_mock
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")
        self.rate_limiter = rate_limiter

        self.stats = CollectionStats()
        self._notification_sent = False  # Prevent duplicate notifications

        # Snapshot date is always today's date
        self.snapshot_date = date.today()
        self.season = get_current_season()

        # Cache for team abbreviation -> internal id mapping
        self._team_id_cache: dict[str, int] = {}

    def _resolve_team_id(self, abbreviation: str) -> int | None:
        """
        Resolve team abbreviation to internal database team ID.

        Args:
            abbreviation: Team abbreviation (e.g., 'bos', 'lal')

        Returns:
            Internal team ID (teams.id) or None if not found
        """
        abbr_lower = abbreviation.lower().strip()

        # Check cache first
        if abbr_lower in self._team_id_cache:
            return self._team_id_cache[abbr_lower]

        # Look up in database
        if self.repo:
            team = self.repo.get_team_by_abbreviation(abbr_lower)
            if team:
                self._team_id_cache[abbr_lower] = team.id
                return team.id

        return None

    def _validate_team_data(self, team_data: dict) -> list[str]:
        """
        Validate team standing data.

        Returns list of validation error messages (empty if valid).
        """
        errors = []

        # Required fields
        required_fields = ["team_id", "season", "date", "wins", "losses"]
        for field_name in required_fields:
            if field_name not in team_data or team_data[field_name] is None:
                errors.append(f"Missing required field: {field_name}")

        # Numeric validations
        wins = team_data.get("wins", 0)
        losses = team_data.get("losses", 0)
        if wins < 0 or losses < 0:
            errors.append(f"Invalid record: {wins}-{losses}")

        # Conference validation (must be East or West if provided)
        conference = team_data.get("conference")
        if conference is None:
            errors.append("Missing or invalid conference")
        elif conference not in ("East", "West"):
            errors.append(f"Invalid conference: {conference}")

        return errors

    def _parse_team_standing(self, team: dict, rank: int) -> dict | None:
        """
        Parse a team standing from API response into database format.

        Args:
            team: Raw team standing data from API
            rank: Position in the standings list (1-indexed)

        Returns:
            Parsed standing data dict or None if invalid
        """
        try:
            # Extract team identification
            team_api_id = team.get("team_id") or team.get("id")
            team_name = team.get("name", "")
            team_abbr = team.get("abbreviation") or team.get("abbr") or team.get("short_name")

            if not team_api_id and not team_name and not team_abbr:
                logger.warning(f"Could not determine team identity: {team}")
                return None

            # If abbreviation not in API response, look up from our mapping
            if not team_abbr and team_api_id:
                try:
                    api_id_int = int(team_api_id)
                    team_abbr = API_TEAM_ID_TO_ABBR.get(api_id_int)
                except (ValueError, TypeError):
                    pass

            # Resolve internal team ID from abbreviation
            internal_team_id = None
            if team_abbr:
                internal_team_id = self._resolve_team_id(team_abbr)

            if internal_team_id is None:
                logger.warning(
                    f"Could not resolve internal team ID for {team_name} "
                    f"(abbr={team_abbr}, api_id={team_api_id})"
                )
                return None

            # Parse conference
            raw_conference = team.get("conference") or team.get("conf")
            conference = normalize_conference(raw_conference)
            if not conference:
                logger.warning(f"Invalid conference for team {team_name}: {raw_conference}")
                return None

            # Parse division
            division = team.get("division") or team.get("div")

            # Parse overall record - support various field naming conventions
            wins = team.get("wins") or team.get("won") or team.get("w") or 0
            losses = team.get("losses") or team.get("lost") or team.get("l") or 0
            try:
                wins = int(wins) if wins is not None else 0
                losses = int(losses) if losses is not None else 0
            except (ValueError, TypeError):
                wins, losses = 0, 0

            # Calculate win percentage
            total_games = wins + losses
            win_pct = wins / total_games if total_games > 0 else 0.0

            # Parse home/away records
            home_record = team.get("home", team.get("home_record", ""))
            away_record = team.get("away", team.get("road", team.get("away_record", "")))

            # Parse home/away records into wins/losses
            home_wins, home_losses = parse_record(home_record)
            away_wins, away_losses = parse_record(away_record)

            # Parse conference/division records (string)
            conference_record = team.get("conference_record", team.get("conf_record", ""))
            division_record = team.get("division_record", team.get("div_record", ""))

            # Parse streak into type and length
            streak_str = team.get("streak", team.get("strk", ""))
            streak_type, streak_length = parse_streak(streak_str)

            # Parse last_10 record
            last_10_str = team.get("last_10", team.get("l10", ""))
            last_10_wins, last_10_losses = parse_record(last_10_str)

            # Parse games behind
            gb = parse_games_behind(team.get("gb", team.get("games_behind")))

            # Get rank_conference from API data
            rank_conference = team.get("rank_conference", team.get("conf_rank"))
            if rank_conference is not None:
                try:
                    rank_conference = int(rank_conference)
                except (ValueError, TypeError):
                    rank_conference = None

            return {
                "team_id": internal_team_id,  # Use internal DB team ID, not API ID
                "season": self.season,
                "date": self.snapshot_date,
                "snapshot_date": self.snapshot_date,
                "rank_overall": rank,
                "rank_conference": rank_conference,
                "conference": conference,
                "division": division,
                "wins": wins,
                "losses": losses,
                "win_pct": round(win_pct, 3),
                "games_behind": gb,
                "home_record": home_record or None,
                "away_record": away_record or None,
                "home_wins": home_wins,
                "home_losses": home_losses,
                "away_wins": away_wins,
                "away_losses": away_losses,
                "conference_record": conference_record or None,
                "division_record": division_record or None,
                "streak": streak_str or None,
                "streak_type": streak_type,
                "streak_length": streak_length,
                "last_10_wins": last_10_wins,
                "last_10_losses": last_10_losses,
            }

        except Exception as e:
            logger.error(f"Error parsing team standing: {e}")
            self.stats.errors += 1
            self.stats.error_details.append(f"Parse error: {str(e)[:100]}")
            return None

    def _extract_teams_from_response(self, response: dict) -> list[dict]:
        """
        Extract team standings from various API response formats.

        Returns list of team dicts.
        """
        teams = []

        # Try various response structures
        # Format 1: { "standings": {...} } - may be nested or flat
        if "standings" in response:
            data = response["standings"]

            # Format 1a: Nested structure - standings.tournament.league[].division[].team[]
            # This is the primary StatPal API response format
            if isinstance(data, dict):
                tournament = data.get("tournament", {})
                leagues = tournament.get("league", [])

                if leagues:
                    # Parse nested league -> division -> team structure
                    for league in leagues:
                        conference_name = league.get("name", "")  # e.g., "Eastern Conference"
                        for division in league.get("division", []):
                            division_name = division.get("name", "")
                            for team in division.get("team", []):
                                # Add conference/division info from parent structure
                                if "east" in conference_name.lower():
                                    team["conference"] = "East"
                                elif "west" in conference_name.lower():
                                    team["conference"] = "West"
                                team["division"] = division_name
                                teams.append(team)
                else:
                    # Format 1b: May be keyed by conference (fallback)
                    for conf_key in ["East", "West", "Eastern", "Western"]:
                        if conf_key in data:
                            conf_teams = data[conf_key]
                            if isinstance(conf_teams, list):
                                for t in conf_teams:
                                    t["conference"] = conf_key
                                teams.extend(conf_teams)

            # Format 1c: Flat list - { "standings": [...] }
            elif isinstance(data, list):
                teams.extend(data)

        # Format 2: { "teams": [...] }
        if not teams and "teams" in response and isinstance(response["teams"], list):
            teams.extend(response["teams"])

        # Format 3: Direct list at root
        if not teams and isinstance(response, list):
            teams.extend(response)

        # Format 4: Nested in data key
        if not teams and "data" in response:
            data = response["data"]
            if isinstance(data, list):
                teams.extend(data)
            elif isinstance(data, dict) and "standings" in data:
                teams.extend(data["standings"])

        return teams

    def _process_nba_api_standings(self, standings: list[dict]) -> list[dict]:
        """
        Process standings data from nba_api into database format.

        Args:
            standings: List of standings dicts from NbaApiClient.get_standings()

        Returns:
            List of dicts ready for database upsert
        """
        results = []

        for rank, standing in enumerate(standings, start=1):
            # Get team abbreviation and resolve to internal team ID
            team_abbr = standing.get("team_abbr", "")
            internal_team_id = self._resolve_team_id(team_abbr)

            if internal_team_id is None:
                logger.warning(f"Could not resolve internal team ID for abbr={team_abbr}")
                self.stats.validation_errors += 1
                continue

            # Normalize conference
            conference = standing.get("conference", "")
            if conference not in ("East", "West"):
                conference = normalize_conference(conference)

            results.append({
                "team_id": internal_team_id,
                "season": standing.get("season", self.season),
                "date": self.snapshot_date,
                "snapshot_date": self.snapshot_date,
                "rank_overall": standing.get("rank_overall", rank),
                "rank_conference": standing.get("rank_conference"),
                "conference": conference,
                "division": standing.get("division"),
                "wins": standing.get("wins", 0),
                "losses": standing.get("losses", 0),
                "win_pct": standing.get("win_pct", 0.0),
                "games_behind": standing.get("games_behind"),
                "home_record": standing.get("home_record"),
                "away_record": standing.get("away_record"),
                "home_wins": standing.get("home_wins", 0),
                "home_losses": standing.get("home_losses", 0),
                "away_wins": standing.get("away_wins", 0),
                "away_losses": standing.get("away_losses", 0),
                "conference_record": None,  # Not provided by nba_api
                "division_record": None,  # Not provided by nba_api
                "streak": standing.get("streak"),
                "streak_type": standing.get("streak_type"),
                "streak_length": standing.get("streak_length", 0),
                "last_10_wins": standing.get("last_10_wins", 0),
                "last_10_losses": standing.get("last_10_losses", 0),
            })

        return results

    def _should_upsert(self, standing_data: dict) -> tuple[bool, str]:
        """
        Determine if a standing should be upserted.

        Returns:
            Tuple of (should_upsert, action) where action is "insert", "update", or "skip"
        """
        if self.dry_run or not self.repo:
            return True, "insert"  # Assume insert in dry-run

        existing = self.repo.get_team_standing(
            team_id=standing_data["team_id"],
            season=standing_data["season"],
            snapshot_date=standing_data["date"],
        )

        if existing is None:
            return True, "insert"

        # Check if data has changed
        fields_to_check = [
            "wins",
            "losses",
            "win_pct",
            "games_behind",
            "home_record",
            "away_record",
            "home_wins",
            "home_losses",
            "away_wins",
            "away_losses",
            "conference_record",
            "division_record",
            "streak",
            "streak_type",
            "streak_length",
            "last_10_wins",
            "last_10_losses",
            "rank_overall",
            "rank_conference",
            "conference",
            "division",
        ]

        for field_name in fields_to_check:
            if getattr(existing, field_name, None) != standing_data.get(field_name):
                return True, "update"

        return False, "skip"

    def _upsert_standings(self, processed_standings: list[dict]) -> CollectionStats:
        """
        Upsert processed standings data to the database.

        Args:
            processed_standings: List of standing dicts ready for DB upsert

        Returns:
            CollectionStats with summary
        """
        # Validate team count
        if len(processed_standings) != EXPECTED_TEAM_COUNT:
            logger.warning(
                f"Team count mismatch: expected {EXPECTED_TEAM_COUNT}, got {len(processed_standings)}"
            )
            if len(processed_standings) == 0:
                raise ValueError("No teams to process")

        for standing_data in processed_standings:
            # Validate (T5)
            validation_errors = self._validate_team_data(standing_data)
            if validation_errors:
                for error in validation_errors:
                    logger.warning(
                        f"Validation error for team {standing_data.get('team_id')}: {error}"
                    )
                    self.stats.error_details.append(error)
                self.stats.validation_errors += 1
                continue

            # Determine action
            should_upsert, action = self._should_upsert(standing_data)

            if not should_upsert:
                self.stats.teams_skipped += 1
                continue

            # Perform upsert (T6)
            if not self.dry_run and self.repo:
                try:
                    retry_with_backoff(
                        self.repo.upsert_standing,
                        args=(standing_data,),
                        logger=logger,
                    )
                except Exception as e:
                    logger.error(
                        f"Failed to upsert standing for team {standing_data['team_id']}: {e}"
                    )
                    self.stats.errors += 1
                    self.stats.error_details.append(f"Upsert error: {str(e)[:100]}")
                    continue

            if action == "insert":
                self.stats.teams_inserted += 1
                logger.debug(f"INSERT: team_id={standing_data['team_id']}")
            elif action == "update":
                self.stats.teams_updated += 1
                logger.debug(f"UPDATE: team_id={standing_data['team_id']}")

        self.stats.log_summary()
        return self.stats

    def collect(self) -> CollectionStats:
        """
        Collect and store current NBA standings.

        Returns:
            CollectionStats with summary of the run
        """
        logger.info(f"Starting standings collection for season {self.season}")
        logger.info(f"Snapshot date: {self.snapshot_date}")
        logger.info(f"Data source: {self.source}")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        if self.use_mock:
            logger.info("[MOCK MODE] Using mock data instead of API")

        try:
            # Fetch standings from API or use mock data
            if self.use_mock:
                logger.info("Generating mock standings data...")
                response = generate_mock_standings()
                # Extract teams from mock response
                teams = self._extract_teams_from_response(response)
                self.stats.teams_fetched = len(teams)
            elif self.source == "nba_api":
                logger.info("Fetching standings from nba_api...")
                # NbaApiClient.get_standings() returns list of dicts directly
                nba_api_standings = retry_with_backoff(
                    self.client.get_standings,
                    kwargs={"season": self.season},
                    logger=logger,
                )
                self.stats.teams_fetched = len(nba_api_standings)
                logger.info(f"Found {len(nba_api_standings)} teams from nba_api")

                # Process nba_api data directly (different flow)
                processed_standings = self._process_nba_api_standings(nba_api_standings)
                return self._upsert_standings(processed_standings)
            else:
                logger.info("Fetching standings from StatPal API...")
                if self.rate_limiter:
                    wait_time = self.rate_limiter.wait()
                    if wait_time > 0:
                        logger.info(f"Rate limiter waited {wait_time:.1f}s")

                response = retry_with_backoff(
                    self.client.get_standings,
                    kwargs={"use_cache": False},
                    logger=logger,
                )
                # Extract teams from StatPal response
                teams = self._extract_teams_from_response(response)
                self.stats.teams_fetched = len(teams)

            logger.info(f"Found {len(teams)} teams in response")

            # Validate team count (T5)
            if len(teams) != EXPECTED_TEAM_COUNT:
                logger.warning(
                    f"Team count mismatch: expected {EXPECTED_TEAM_COUNT}, got {len(teams)}"
                )
                if len(teams) == 0:
                    raise ValueError("No teams found in API response")

            # Process each team
            rank = 0
            for team in teams:
                rank += 1
                standing_data = self._parse_team_standing(team, rank)

                if not standing_data:
                    self.stats.validation_errors += 1
                    continue

                # Validate (T5)
                validation_errors = self._validate_team_data(standing_data)
                if validation_errors:
                    for error in validation_errors:
                        logger.warning(
                            f"Validation error for team {standing_data.get('team_id')}: {error}"
                        )
                        self.stats.error_details.append(error)
                    self.stats.validation_errors += 1
                    continue

                # Determine action
                should_upsert, action = self._should_upsert(standing_data)

                if not should_upsert:
                    self.stats.teams_skipped += 1
                    continue

                # Perform upsert (T6)
                if not self.dry_run and self.repo:
                    try:
                        retry_with_backoff(
                            self.repo.upsert_standing,
                            args=(standing_data,),
                            logger=logger,
                        )
                    except Exception as e:
                        logger.error(
                            f"Failed to upsert standing for team {standing_data['team_id']}: {e}"
                        )
                        self.stats.errors += 1
                        self.stats.error_details.append(f"Upsert error: {str(e)[:100]}")
                        continue

                if action == "insert":
                    self.stats.teams_inserted += 1
                    logger.debug(f"INSERT: team_id={standing_data['team_id']}")
                elif action == "update":
                    self.stats.teams_updated += 1
                    logger.debug(f"UPDATE: team_id={standing_data['team_id']}")

        except Exception as e:
            logger.error(f"Collection failed: {e}")
            self.stats.errors += 1
            self.stats.error_details.append(f"Collection error: {str(e)[:200]}")
            raise

        self.stats.log_summary()
        return self.stats

    def send_failure_notification(self, error_message: str) -> bool:
        """
        Send failure notification via webhook (once only).

        Args:
            error_message: Error message to include

        Returns:
            True if notification was sent, False otherwise
        """
        # Prevent duplicate notifications
        if self._notification_sent:
            logger.info("Notification already sent, skipping duplicate")
            return False

        if not self.notify_webhook:
            logger.warning("No webhook URL configured for notifications")
            return False

        try:
            payload = {
                "text": f":warning: *NBA Standings Collection Failed*\n"
                f"```\n{error_message}\n```\n"
                f"Stats: {json.dumps(self.stats.to_dict(), indent=2)}",
            }

            response = requests.post(
                self.notify_webhook,
                json=payload,
                timeout=10,
            )
            response.raise_for_status()

            self._notification_sent = True
            logger.info("Failure notification sent successfully")
            return True

        except Exception as e:
            logger.error(f"Failed to send notification: {e}")
            return False


def main():
    """Main entry point for standings collection script."""
    parser = argparse.ArgumentParser(
        description="Collect NBA team standings from StatPal API or nba_api"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without making database changes",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock data instead of calling API (for local testing)",
    )
    parser.add_argument(
        "--notify-on-failure",
        action="store_true",
        help="Send notification on failure",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose logging",
    )
    parser.add_argument(
        "--source",
        choices=["statpal", "nba_api"],
        default="statpal",
        help="Data source to use: 'statpal' (default) or 'nba_api'",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info("=" * 60)
    logger.info("NBA STANDINGS COLLECTION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Data source: {args.source}")
    logger.info("=" * 60)

    collector = StandingsCollector(
        dry_run=args.dry_run,
        use_mock=args.mock,
        source=args.source,
    )

    try:
        stats = collector.collect()

        if stats.errors > 0 or stats.validation_errors > 0:
            logger.warning(
                f"Collection completed with {stats.errors} errors, "
                f"{stats.validation_errors} validation errors"
            )
            if args.notify_on_failure:
                collector.send_failure_notification(
                    f"Collection completed with {stats.errors} errors"
                )
            sys.exit(1)

        # Verify expected team count (T1)
        if stats.teams_fetched != EXPECTED_TEAM_COUNT:
            logger.warning(f"Expected {EXPECTED_TEAM_COUNT} teams, got {stats.teams_fetched}")

        logger.info("Collection completed successfully")
        sys.exit(0)

    except Exception as e:
        logger.error(f"Collection failed: {e}")
        if args.notify_on_failure:
            collector.send_failure_notification(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
