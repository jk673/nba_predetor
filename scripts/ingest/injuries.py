#!/usr/bin/env python3
"""
Daily injury report ingestion from StatPal API.

Ingests injury reports for all 30 NBA teams with:
- Rate limiting to respect API limits (~10 calls/hour)
- Diff detection to track status changes
- Status normalization (Sidelined/GTD)
- Recovery tracking (auto-resolve when player returns)

Acceptance Criteria:
- [T1] Ingest injury reports for all 30 NBA teams
- [T2] Store player_id, status, description, date for each injury
- [T3] Detect and log diffs (new injuries, status changes, recoveries)
- [T4] Normalize status: "Out"/"Suspended" → "Sidelined", "Questionable"/"GTD" → "GTD"

Usage:
    python -m scripts.ingest.injuries --season 2025
    python -m scripts.ingest.injuries --season 2025 --dry-run
    python -m scripts.ingest.injuries --season 2025 --interval-seconds 0  # fast mode
    python -m scripts.ingest.injuries --mock  # use mock data for testing

Schedule:
    Designed to run daily via cron or GitHub Actions.
    Total runtime with default interval: ~3 hours (30 teams * 6 min spacing)
"""

import argparse
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import requests
from dotenv import load_dotenv

from src.db.repository import DatabaseRepository
from src.nba_api_client import InjuryClient
from src.statpal.client import StatPalClient
from src.teams import TEAM_FULL_NAMES, get_team_abbreviations, get_team_name
from src.utils.rate_limiter import RateLimiter
from src.utils.retry import retry_with_backoff

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


# Status normalization mapping
STATUS_NORMALIZATION = {
    # → "Sidelined"
    "out": "Sidelined",
    "suspended": "Sidelined",
    "sidelined": "Sidelined",
    "injured": "Sidelined",
    "inactive": "Sidelined",
    # → "GTD"
    "gtd": "GTD",
    "game-time decision": "GTD",
    "game time decision": "GTD",
    "questionable": "GTD",
    "doubtful": "GTD",
    "probable": "GTD",
    "day-to-day": "GTD",
    "day to day": "GTD",
}


def normalize_status(raw_status: str | None) -> str:
    """
    Normalize injury status to one of two values: "Sidelined" or "GTD".

    Args:
        raw_status: Raw status string from API

    Returns:
        Normalized status: "Sidelined" or "GTD"
    """
    if not raw_status:
        return "Sidelined"  # Default to sidelined if unknown

    normalized = STATUS_NORMALIZATION.get(raw_status.lower().strip())
    if normalized:
        return normalized

    # If not in mapping, default based on keywords
    lower_status = raw_status.lower()
    if any(kw in lower_status for kw in ["out", "suspend", "inactive", "sideline"]):
        return "Sidelined"

    return "GTD"  # Default to GTD for uncertain cases


@dataclass
class TeamIngestionStats:
    """Statistics for a single team's injury ingestion."""

    team_abbr: str
    injuries_fetched: int = 0
    injuries_inserted: int = 0
    injuries_updated: int = 0
    injuries_resolved: int = 0
    errors: int = 0


@dataclass
class IngestionStats:
    """Statistics for the full ingestion run."""

    total_teams: int = 0
    total_injuries_fetched: int = 0
    total_injuries_inserted: int = 0
    total_injuries_updated: int = 0
    total_injuries_resolved: int = 0
    total_errors: int = 0
    team_stats: dict[str, TeamIngestionStats] = field(default_factory=dict)
    error_details: list[str] = field(default_factory=list)

    def add_team_stats(self, stats: TeamIngestionStats) -> None:
        """Add stats for a team."""
        self.team_stats[stats.team_abbr] = stats
        self.total_teams += 1
        self.total_injuries_fetched += stats.injuries_fetched
        self.total_injuries_inserted += stats.injuries_inserted
        self.total_injuries_updated += stats.injuries_updated
        self.total_injuries_resolved += stats.injuries_resolved
        self.total_errors += stats.errors

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_teams": self.total_teams,
            "total_injuries_fetched": self.total_injuries_fetched,
            "total_injuries_inserted": self.total_injuries_inserted,
            "total_injuries_updated": self.total_injuries_updated,
            "total_injuries_resolved": self.total_injuries_resolved,
            "total_errors": self.total_errors,
            "error_details": self.error_details[:10],
        }

    def log_summary(self) -> None:
        """Log a structured summary of ingestion stats."""
        logger.info("=" * 60)
        logger.info("INJURY REPORT INGESTION SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Teams processed:         {self.total_teams}")
        logger.info(f"Injuries fetched:        {self.total_injuries_fetched}")
        logger.info(f"Injuries inserted:       {self.total_injuries_inserted}")
        logger.info(f"Injuries updated:        {self.total_injuries_updated}")
        logger.info(f"Injuries resolved:       {self.total_injuries_resolved}")
        logger.info(f"Errors:                  {self.total_errors}")
        if self.error_details:
            logger.info("-" * 60)
            logger.info("Error details:")
            for error in self.error_details[:5]:
                logger.info(f"  - {error}")
        logger.info("=" * 60)
        logger.info(f"STATS_JSON: {json.dumps(self.to_dict())}")


def get_current_season() -> int:
    """Determine the current NBA season year."""
    today = date.today()
    # NBA season starts in October
    if today.month >= 10:
        return today.year
    else:
        return today.year - 1


def parse_injury_data(raw: dict[str, Any]) -> dict[str, Any] | None:
    """
    Parse raw API response into injury data dict.

    Tolerant parsing that handles various field naming conventions.

    Args:
        raw: Raw injury data from API

    Returns:
        Parsed injury data dict or None if essential fields missing
    """
    # Extract player_id (required)
    player_id = raw.get("player_id") or raw.get("id")
    if not player_id:  # Handle None, empty string, etc.
        return None

    try:
        player_id = int(player_id)
    except (ValueError, TypeError):
        return None

    # Extract player name (required)
    player_name = raw.get("player_name") or raw.get("name") or raw.get("full_name")
    if not player_name:
        first = raw.get("first_name", "")
        last = raw.get("last_name", "")
        player_name = f"{first} {last}".strip()
    if not player_name:
        return None

    # Extract and normalize status (required)
    raw_status = raw.get("status") or raw.get("injury_status")
    status = normalize_status(raw_status)

    # Extract optional fields
    description = raw.get("description") or raw.get("injury") or raw.get("injury_type")
    if description:
        description = str(description)[:255]  # Truncate to fit column

    # Parse injury date if available
    injury_date = None
    date_str = raw.get("date") or raw.get("injury_date") or raw.get("updated_at")
    if date_str:
        try:
            if isinstance(date_str, str):
                # Try common date formats
                for fmt in ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"]:
                    try:
                        injury_date = datetime.strptime(date_str[:19], fmt)
                        break
                    except ValueError:
                        continue
        except Exception:
            pass

    return {
        "player_id": player_id,
        "player_name": player_name,
        "status": status,
        "description": description,
        "injury_date": injury_date,
    }


def generate_mock_injuries(team_abbr: str) -> dict[str, Any]:
    """
    Generate mock injury data for testing.

    Args:
        team_abbr: Team abbreviation

    Returns:
        Mock injury response
    """
    # Generate 2-4 mock injuries per team
    team_idx = list(TEAM_FULL_NAMES.keys()).index(team_abbr) if team_abbr in TEAM_FULL_NAMES else 0
    base_id = team_idx * 100 + 500  # Offset from players

    statuses = ["Out", "Questionable", "GTD", "Doubtful"]
    descriptions = ["Knee", "Ankle", "Back", "Hamstring", "Rest"]

    injuries = []
    num_injuries = (team_idx % 3) + 2  # 2-4 injuries per team

    for i in range(num_injuries):
        injuries.append(
            {
                "player_id": base_id + i + 1,
                "player_name": f"Injured Player {base_id + i + 1}",
                "status": statuses[i % len(statuses)],
                "description": descriptions[i % len(descriptions)],
                "date": datetime.now().strftime("%Y-%m-%d"),
            }
        )

    return {"injuries": injuries}


class InjuryIngester:
    """Handles ingestion of injury reports for all NBA teams."""

    def __init__(
        self,
        season: int,
        dry_run: bool = False,
        interval_seconds: float = 360.0,
        use_mock: bool = False,
        notify_webhook: str | None = None,
        rate_limiter: RateLimiter | None = None,
        source: str = "statpal",
    ):
        """
        Initialize injury ingester.

        Args:
            season: NBA season year
            dry_run: If True, don't write to database
            interval_seconds: Seconds between API calls (default 360 = 6 min)
            use_mock: If True, use mock data instead of API
            notify_webhook: Webhook URL for failure notifications
            rate_limiter: Optional rate limiter
            source: Data source - "statpal" or "nba_api"
        """
        self.season = season
        self.dry_run = dry_run
        self.use_mock = use_mock
        self.interval_seconds = interval_seconds
        self.source = source

        # Initialize appropriate client based on source
        if source == "nba_api":
            self.injury_client = InjuryClient()
            self.client = None  # StatPalClient not needed
        else:
            self.client = StatPalClient()
            self.injury_client = None

        self.repo = DatabaseRepository() if not dry_run else None
        self.rate_limiter = rate_limiter or RateLimiter(interval_seconds=interval_seconds)
        self.interval_seconds = self.rate_limiter.interval_seconds
        self.notify_webhook = notify_webhook or os.getenv("SLACK_WEBHOOK_URL")

        self.stats = IngestionStats()
        self._notification_sent = False

    def _fetch_injuries(self, team_abbr: str) -> list[dict[str, Any]]:
        """
        Fetch injuries for a team.

        Args:
            team_abbr: Team abbreviation

        Returns:
            List of raw injury dicts
        """
        if self.use_mock:
            response = generate_mock_injuries(team_abbr)
        elif self.source == "nba_api":
            # Use nbainjuries package via InjuryClient
            return self._fetch_injuries_nba_api(team_abbr)
        else:
            response = retry_with_backoff(
                self.client.get_injuries_by_abbr,
                args=(team_abbr,),
                kwargs={"use_cache": False},
                logger=logger,
            )

        # Extract injuries from various response formats
        # Primary format: {"team": {"report": [...]}} - StatPal API structure
        if "team" in response and isinstance(response["team"], dict):
            team_data = response["team"]
            report = team_data.get("report", [])
            if report:
                # Handle both single object and list of objects
                # API returns dict when 1 injury, list when multiple
                if isinstance(report, dict):
                    return [report]
                elif isinstance(report, list):
                    return report
                return []

        # Fallback formats for backward compatibility
        injuries = response.get("injuries") or response.get("players") or []
        # Also handle single object case for fallback formats
        if isinstance(injuries, dict):
            return [injuries]
        return injuries

    def _fetch_injuries_nba_api(self, team_abbr: str) -> list[dict[str, Any]]:
        """
        Fetch injuries for a team using nbainjuries package.

        Args:
            team_abbr: Team abbreviation

        Returns:
            List of injury dicts ready for parsing

        Note:
            nbainjuries doesn't provide player_id, only player_name.
            The parser needs to handle this (generate ID from name hash).
        """
        injuries = retry_with_backoff(
            self.injury_client.get_team_injuries,
            args=(team_abbr,),
            logger=logger,
        )

        # Transform nbainjuries format to match expected format for parse_injury_data
        result = []
        for inj in injuries:
            # nbainjuries returns: player_name, team_abbr, status, description, injury_date, player_id (None)
            # We need to handle the missing player_id
            player_name = inj.get("player_name", "")
            if not player_name:
                continue

            # Generate a stable player_id from player_name hash if not provided
            player_id = inj.get("player_id")
            if player_id is None:
                # Create deterministic ID from player name hash
                player_id = abs(hash(player_name.lower().strip())) % 1_000_000_000

            result.append({
                "player_id": player_id,
                "player_name": player_name,
                "status": inj.get("status", "Sidelined"),
                "description": inj.get("description"),
                "date": inj.get("injury_date").strftime("%Y-%m-%d") if inj.get("injury_date") else None,
            })

        return result

    def _ingest_team(self, team_abbr: str) -> TeamIngestionStats:
        """
        Ingest injuries for a single team.

        Args:
            team_abbr: Team abbreviation

        Returns:
            Statistics for this team's ingestion
        """
        stats = TeamIngestionStats(team_abbr=team_abbr)
        team_name = get_team_name(team_abbr)
        detected_at = datetime.utcnow()

        logger.info(f"Processing {team_name} ({team_abbr})...")

        try:
            raw_injuries = self._fetch_injuries(team_abbr)
            stats.injuries_fetched = len(raw_injuries)

            logger.info(f"  Fetched {len(raw_injuries)} injuries")

            current_player_ids = []

            for raw in raw_injuries:
                injury_data = parse_injury_data(raw)
                if not injury_data:
                    logger.warning(f"  Skipping invalid injury data: {raw}")
                    stats.errors += 1
                    continue

                injury_data["team_abbr"] = team_abbr
                current_player_ids.append(injury_data["player_id"])

                if not self.dry_run and self.repo:
                    try:
                        _, action = retry_with_backoff(
                            self.repo.upsert_injury,
                            kwargs={
                                "injury_data": injury_data,
                                "detected_at": detected_at,
                            },
                            logger=logger,
                        )

                        if action == "inserted":
                            stats.injuries_inserted += 1
                            logger.info(
                                f"  NEW: {injury_data['player_name']} - "
                                f"{injury_data['status']} ({injury_data.get('description', 'N/A')})"
                            )
                        elif action == "updated":
                            stats.injuries_updated += 1
                            logger.info(
                                f"  UPDATED: {injury_data['player_name']} - {injury_data['status']}"
                            )

                    except Exception as e:
                        logger.error(
                            f"  Error upserting injury for player {injury_data['player_id']}: {e}"
                        )
                        stats.errors += 1
                        self.stats.error_details.append(f"{team_abbr}: {str(e)[:100]}")
                else:
                    # Dry run - count as would-be-inserted
                    stats.injuries_inserted += 1

            # Resolve injuries for players no longer in the list
            if not self.dry_run and self.repo:
                resolved = retry_with_backoff(
                    self.repo.resolve_missing_injuries,
                    kwargs={
                        "team_abbr": team_abbr,
                        "current_player_ids": current_player_ids,
                        "resolved_at": detected_at,
                    },
                    logger=logger,
                )
                stats.injuries_resolved = resolved
                if resolved > 0:
                    logger.info(f"  RESOLVED: {resolved} player(s) returned from injury")

        except Exception as e:
            logger.error(f"  Error fetching injuries for {team_abbr}: {e}")
            stats.errors += 1
            self.stats.error_details.append(f"{team_abbr}: {str(e)[:100]}")

        logger.info(
            f"  Completed: {stats.injuries_fetched} fetched, "
            f"{stats.injuries_inserted} inserted, {stats.injuries_updated} updated, "
            f"{stats.injuries_resolved} resolved"
        )

        return stats

    def ingest_all(self) -> IngestionStats:
        """
        Ingest injuries for all 30 NBA teams.

        Respects rate limiting between API calls.

        Returns:
            IngestionStats with summary of the run
        """
        teams = get_team_abbreviations()

        logger.info(f"Starting injury report ingestion for season {self.season}")
        logger.info(f"Processing {len(teams)} teams")
        logger.info(f"Rate limit interval: {self.interval_seconds}s between calls")

        if self.dry_run:
            logger.info("[DRY-RUN MODE] No database changes will be made")

        if self.use_mock:
            logger.info("[MOCK MODE] Using mock data instead of API")

        estimated_time = self.rate_limiter.estimated_total_time(len(teams))
        logger.info(f"Estimated total time: {estimated_time / 60:.1f} minutes")

        for i, team_abbr in enumerate(teams):
            # Rate limit (wait before call)
            wait_time = self.rate_limiter.wait()
            if wait_time > 0:
                logger.info(f"Rate limiter waited {wait_time:.1f}s")

            team_stats = self._ingest_team(team_abbr)
            self.stats.add_team_stats(team_stats)

            # Progress update every 5 teams
            if (i + 1) % 5 == 0:
                progress_pct = (i + 1) / len(teams) * 100
                logger.info(f"Progress: {i + 1}/{len(teams)} teams processed ({progress_pct:.0f}%)")

        self.stats.log_summary()
        return self.stats

    def send_failure_notification(self, error_message: str) -> bool:
        """Send failure notification via webhook (once only)."""
        if self._notification_sent:
            return False

        if not self.notify_webhook:
            logger.warning("No webhook URL configured for notifications")
            return False

        try:
            payload = {
                "text": f":warning: *Injury Report Ingestion Failed*\n"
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
    """Main entry point for injury ingestion CLI."""
    parser = argparse.ArgumentParser(description="Ingest NBA injury reports from StatPal API or nba_api")
    parser.add_argument(
        "--season",
        type=int,
        default=get_current_season(),
        help="NBA season year (default: current season)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run without making database changes",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use mock data instead of calling API (for testing)",
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=360.0,
        help="Seconds between API calls (default: 360 = 6 minutes)",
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
        help="Data source (default: statpal). nba_api uses nbainjuries package (requires Java 8+)",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info("=" * 60)
    logger.info("NBA INJURY REPORT INGESTION")
    logger.info(f"Timestamp: {datetime.now().isoformat()}")
    logger.info(f"Season: {args.season}")
    logger.info(f"Source: {args.source}")
    logger.info("=" * 60)

    ingester = InjuryIngester(
        season=args.season,
        dry_run=args.dry_run,
        interval_seconds=args.interval_seconds,
        use_mock=args.mock,
        source=args.source,
    )

    try:
        stats = ingester.ingest_all()

        if stats.total_errors > 0:
            logger.warning(f"Ingestion completed with {stats.total_errors} errors")
            if args.notify_on_failure:
                ingester.send_failure_notification(
                    f"Ingestion completed with {stats.total_errors} errors"
                )
            sys.exit(1)

        logger.info("Ingestion completed successfully")
        sys.exit(0)

    except Exception as e:
        logger.error(f"Ingestion failed: {e}")
        if args.notify_on_failure:
            ingester.send_failure_notification(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
