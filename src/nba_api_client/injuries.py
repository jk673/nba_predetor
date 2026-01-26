"""
Injury data client using nbainjuries package.

Provides access to NBA injury reports as an alternative to StatPal API.

Requirements:
- nbainjuries package: pip install nbainjuries
- Java 8+ runtime (required by tabula-py dependency)

Usage:
    from src.nba_api_client.injuries import InjuryClient

    client = InjuryClient()
    injuries = client.get_all_injuries()  # Get all current injuries
    team_injuries = client.get_team_injuries("bos")  # Get injuries for specific team
"""

import logging
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

# Team name to abbreviation mapping for nbainjuries
# nbainjuries uses full team names, we need to map to our abbreviations
TEAM_NAME_TO_ABBR = {
    "atlanta hawks": "atl",
    "boston celtics": "bos",
    "brooklyn nets": "bkn",
    "charlotte hornets": "cha",
    "chicago bulls": "chi",
    "cleveland cavaliers": "cle",
    "dallas mavericks": "dal",
    "denver nuggets": "den",
    "detroit pistons": "det",
    "golden state warriors": "gsw",
    "houston rockets": "hou",
    "indiana pacers": "ind",
    "los angeles clippers": "lac",
    "la clippers": "lac",
    "los angeles lakers": "lal",
    "la lakers": "lal",
    "memphis grizzlies": "mem",
    "miami heat": "mia",
    "milwaukee bucks": "mil",
    "minnesota timberwolves": "min",
    "new orleans pelicans": "nop",
    "new york knicks": "nyk",
    "oklahoma city thunder": "okc",
    "orlando magic": "orl",
    "philadelphia 76ers": "phi",
    "phoenix suns": "phx",
    "portland trail blazers": "por",
    "sacramento kings": "sac",
    "san antonio spurs": "sas",
    "toronto raptors": "tor",
    "utah jazz": "uta",
    "washington wizards": "was",
}


def _check_java_available() -> bool:
    """Check if Java is available for nbainjuries."""
    try:
        import jpype

        jpype.getDefaultJVMPath()
        return True
    except Exception:
        return False


def _normalize_team_name(team_name: str) -> str | None:
    """
    Normalize team name to lowercase abbreviation.

    Args:
        team_name: Team name from nbainjuries (e.g., "Boston Celtics")

    Returns:
        Lowercase team abbreviation (e.g., "bos") or None if not found
    """
    if not team_name:
        return None

    normalized = team_name.lower().strip()
    return TEAM_NAME_TO_ABBR.get(normalized)


def _normalize_status(status: str | None) -> str:
    """
    Normalize injury status to "Sidelined" or "GTD".

    Args:
        status: Raw status string from nbainjuries

    Returns:
        Normalized status: "Sidelined" or "GTD"
    """
    if not status:
        return "Sidelined"

    status_lower = status.lower().strip()

    # Sidelined statuses
    if any(kw in status_lower for kw in ["out", "inactive", "suspended"]):
        return "Sidelined"

    # GTD statuses
    if any(kw in status_lower for kw in ["questionable", "doubtful", "probable", "gtd", "day-to-day"]):
        return "GTD"

    return "Sidelined"  # Default


class InjuryClient:
    """
    Client for fetching NBA injury data using nbainjuries package.

    This is an alternative to StatPal API for injury data.
    Requires Java 8+ runtime for the tabula-py dependency.

    Example:
        client = InjuryClient()

        # Get all injuries
        injuries = client.get_all_injuries()

        # Get injuries for specific team
        bos_injuries = client.get_team_injuries("bos")
    """

    def __init__(self):
        """Initialize injury client."""
        self._java_checked = False
        self._java_available = None

    def _ensure_java(self) -> None:
        """
        Ensure Java is available, raise error if not.

        Raises:
            RuntimeError: If Java is not available
        """
        if not self._java_checked:
            self._java_available = _check_java_available()
            self._java_checked = True

        if not self._java_available:
            raise RuntimeError(
                "Java 8+ is required for nbainjuries package. "
                "Please install Java and set JAVA_HOME environment variable."
            )

    def get_all_injuries(
        self,
        report_datetime: datetime | None = None,
        return_raw: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Get all current NBA injuries.

        Args:
            report_datetime: Datetime for the injury report (default: now)
            return_raw: If True, return raw nbainjuries data without transformation

        Returns:
            List of injury dicts with fields:
            - player_name: Player name
            - team_abbr: Team abbreviation (lowercase)
            - status: Normalized status ("Sidelined" or "GTD")
            - description: Injury description/reason
            - injury_date: Date of report

        Raises:
            RuntimeError: If Java is not available
        """
        self._ensure_java()

        from nbainjuries import injury

        if report_datetime is None:
            report_datetime = datetime.now()

        logger.info(f"Fetching injury report for {report_datetime.strftime('%Y-%m-%d %H:%M')}")

        try:
            # Get injury data as DataFrame
            df = injury.get_reportdata(report_datetime, return_df=True)

            if df is None or df.empty:
                logger.info("No injury data returned")
                return []

            logger.info(f"Fetched {len(df)} injury records")

            if return_raw:
                return df.to_dict("records")

            return self._transform_injuries(df, report_datetime)

        except Exception as e:
            logger.error(f"Error fetching injury data: {e}")
            raise

    def _transform_injuries(self, df, report_datetime: datetime) -> list[dict[str, Any]]:
        """
        Transform nbainjuries DataFrame to our injury format.

        Args:
            df: DataFrame from nbainjuries
            report_datetime: Datetime of the report

        Returns:
            List of transformed injury dicts
        """
        results = []

        # Expected columns from nbainjuries:
        # Game Date, Game Time, Matchup, Team, Player Name, Current Status, Reason
        for _, row in df.iterrows():
            team_name = str(row.get("Team", ""))
            team_abbr = _normalize_team_name(team_name)

            if not team_abbr:
                logger.warning(f"Unknown team: {team_name}")
                continue

            player_name = str(row.get("Player Name", ""))
            if not player_name:
                continue

            raw_status = str(row.get("Current Status", ""))
            status = _normalize_status(raw_status)

            description = str(row.get("Reason", ""))
            if description:
                description = description[:255]  # Truncate to fit DB column

            results.append({
                "player_name": player_name,
                "team_abbr": team_abbr,
                "status": status,
                "description": description or None,
                "injury_date": report_datetime,
                # Note: nbainjuries doesn't provide player_id
                # The ingester will need to handle this (lookup or generate)
                "player_id": None,
            })

        logger.info(f"Transformed {len(results)} injuries")
        return results

    def get_team_injuries(
        self,
        team_abbr: str,
        report_datetime: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """
        Get injuries for a specific team.

        Args:
            team_abbr: Team abbreviation (e.g., "bos")
            report_datetime: Datetime for the injury report (default: now)

        Returns:
            List of injury dicts for the specified team
        """
        all_injuries = self.get_all_injuries(report_datetime)

        team_abbr_lower = team_abbr.lower()
        return [inj for inj in all_injuries if inj.get("team_abbr") == team_abbr_lower]


# Singleton instance
_injury_client: InjuryClient | None = None


def get_injury_client() -> InjuryClient:
    """
    Get singleton InjuryClient instance.

    Returns:
        InjuryClient instance
    """
    global _injury_client
    if _injury_client is None:
        _injury_client = InjuryClient()
    return _injury_client
