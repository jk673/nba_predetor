"""
Elo rating initializer for NBA seasons.

Handles season initialization and carry-over logic for team Elo ratings.
"""

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..db.schema import TeamEloRecord, TeamRecord

logger = logging.getLogger(__name__)

# Constants
DEFAULT_ELO = 1500.0
CARRYOVER_WEIGHT = 0.75


@dataclass
class InitializationResult:
    """Result of season initialization."""

    season: int
    teams_initialized: int
    teams_with_carryover: int
    teams_with_default: int
    ratings: dict[int, float]  # team_id -> elo_rating


class EloInitializer:
    """
    Handles Elo rating initialization for NBA seasons.

    Features:
    - Initialize all teams for a new season
    - Apply carry-over from previous season
    - Support for force reset and dry-run modes
    """

    def __init__(
        self,
        session: Session,
        default_elo: float = DEFAULT_ELO,
        carryover_weight: float = CARRYOVER_WEIGHT,
    ):
        """
        Initialize EloInitializer.

        Args:
            session: SQLAlchemy session
            default_elo: Default Elo rating for new teams
            carryover_weight: Weight for previous season's Elo (0.0-1.0)
        """
        self.session = session
        self.default_elo = default_elo
        self.carryover_weight = carryover_weight

    @staticmethod
    def calculate_carryover(prev_elo: float, weight: float = CARRYOVER_WEIGHT) -> float:
        """
        Calculate carry-over Elo for a new season.

        Formula: new_elo = prev_elo * weight + DEFAULT_ELO * (1 - weight)

        This regresses the rating toward the mean (1500), accounting for
        roster changes, coaching changes, and uncertainty.

        Args:
            prev_elo: Previous season's final Elo rating
            weight: Carry-over weight (default 0.75)

        Returns:
            New season's initial Elo rating
        """
        return prev_elo * weight + DEFAULT_ELO * (1 - weight)

    @staticmethod
    def get_previous_season(current_season: int) -> int:
        """
        Get the previous season year.

        Args:
            current_season: Current season year (e.g., 2024)

        Returns:
            Previous season year (e.g., 2023)
        """
        return current_season - 1

    def _fetch_all_teams(self) -> list[TeamRecord]:
        """Fetch all teams from the database."""
        return self.session.query(TeamRecord).all()

    def _get_prev_season_elos(self, prev_season: int) -> dict[int, float]:
        """
        Get Elo ratings for the previous season.

        Args:
            prev_season: Previous season year

        Returns:
            Dict mapping team_id (PK) to elo_rating
        """
        records = (
            self.session.query(TeamEloRecord)
            .filter(TeamEloRecord.season == prev_season)
            .all()
        )
        return {record.team_id: record.elo_rating for record in records}

    def get_team_elo(self, team_id: int, season: int) -> TeamEloRecord | None:
        """
        Get Elo record for a specific team and season.

        Args:
            team_id: Team's internal ID (PK)
            season: Season year

        Returns:
            TeamEloRecord or None if not found
        """
        return (
            self.session.query(TeamEloRecord)
            .filter(
                TeamEloRecord.team_id == team_id,
                TeamEloRecord.season == season,
            )
            .first()
        )

    def get_all_elos(self, season: int) -> list[TeamEloRecord]:
        """
        Get all Elo records for a season.

        Args:
            season: Season year

        Returns:
            List of TeamEloRecord objects
        """
        return (
            self.session.query(TeamEloRecord)
            .filter(TeamEloRecord.season == season)
            .all()
        )

    def initialize_season(
        self,
        season: int,
        use_carryover: bool = True,
        force_reset: bool = False,
        dry_run: bool = False,
    ) -> InitializationResult:
        """
        Initialize Elo ratings for a new season.

        Args:
            season: Season year to initialize
            use_carryover: Whether to apply carry-over from previous season
            force_reset: If True, overwrite existing records
            dry_run: If True, don't commit changes to database

        Returns:
            InitializationResult with summary statistics
        """
        teams = self._fetch_all_teams()
        if not teams:
            logger.warning("No teams found in database")
            return InitializationResult(
                season=season,
                teams_initialized=0,
                teams_with_carryover=0,
                teams_with_default=0,
                ratings={},
            )

        # Get previous season Elos if using carryover
        prev_elos: dict[int, float] = {}
        if use_carryover:
            prev_season = self.get_previous_season(season)
            prev_elos = self._get_prev_season_elos(prev_season)
            logger.info(f"Found {len(prev_elos)} teams with previous season data")

        teams_initialized = 0
        teams_with_carryover = 0
        teams_with_default = 0
        ratings: dict[int, float] = {}

        for team in teams:
            # Check if record already exists
            existing = self.get_team_elo(team.id, season)

            if existing and not force_reset:
                logger.debug(
                    f"Team {team.abbreviation} already has Elo for season {season}, skipping"
                )
                ratings[team.id] = existing.elo_rating
                continue

            # Calculate new Elo
            if use_carryover and team.id in prev_elos:
                new_elo = self.calculate_carryover(
                    prev_elos[team.id], self.carryover_weight
                )
                teams_with_carryover += 1
                logger.debug(
                    f"Team {team.abbreviation}: {prev_elos[team.id]:.1f} -> {new_elo:.1f} (carryover)"
                )
            else:
                new_elo = self.default_elo
                teams_with_default += 1
                logger.debug(f"Team {team.abbreviation}: {new_elo:.1f} (default)")

            ratings[team.id] = new_elo

            if not dry_run:
                if existing:
                    # Update existing record
                    existing.elo_rating = new_elo
                else:
                    # Create new record
                    new_record = TeamEloRecord(
                        team_id=team.id,
                        season=season,
                        elo_rating=new_elo,
                    )
                    self.session.add(new_record)

            teams_initialized += 1

        if not dry_run:
            self.session.commit()
            logger.info(
                f"Initialized {teams_initialized} teams for season {season} "
                f"({teams_with_carryover} carryover, {teams_with_default} default)"
            )
        else:
            logger.info(f"[DRY RUN] Would initialize {teams_initialized} teams")

        return InitializationResult(
            season=season,
            teams_initialized=teams_initialized,
            teams_with_carryover=teams_with_carryover,
            teams_with_default=teams_with_default,
            ratings=ratings,
        )

    def upsert_team_elo(
        self,
        team_id: int,
        season: int,
        elo_rating: float,
    ) -> TeamEloRecord:
        """
        Insert or update a team's Elo rating.

        Args:
            team_id: Team's internal ID (PK)
            season: Season year
            elo_rating: New Elo rating

        Returns:
            Updated or created TeamEloRecord
        """
        existing = self.get_team_elo(team_id, season)

        if existing:
            existing.elo_rating = elo_rating
            self.session.commit()
            return existing
        else:
            new_record = TeamEloRecord(
                team_id=team_id,
                season=season,
                elo_rating=elo_rating,
            )
            self.session.add(new_record)
            self.session.commit()
            return new_record
