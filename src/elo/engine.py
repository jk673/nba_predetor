"""
Elo rating engine for NBA teams.
"""

import logging
import os

from dotenv import load_dotenv

from ..db.repository import DatabaseRepository
from .calculator import (
    calculate_elo_change,
    calculate_win_probability,
    margin_of_victory_multiplier,
)
from .initializer import EloInitializer

load_dotenv()

logger = logging.getLogger(__name__)


class EloEngine:
    """
    Elo rating engine for NBA teams.

    Features:
    - Team Elo rating management
    - P0 (base win probability) calculation
    - Rating updates after games
    - Margin of victory adjustments
    """

    def __init__(
        self,
        db_repo: DatabaseRepository | None = None,
        initial_rating: float = 1500.0,
        k_factor: float = 20.0,
        home_advantage: float = 100.0,
        use_mov: bool = True,
    ):
        """
        Initialize Elo engine.

        Args:
            db_repo: Database repository for persistence
            initial_rating: Initial Elo rating for new teams
            k_factor: K-factor for rating adjustments
            home_advantage: Home court advantage in Elo points
            use_mov: Whether to use margin of victory multiplier
        """
        self.db_repo = db_repo or DatabaseRepository()

        self.initial_rating = float(os.getenv("ELO_INITIAL_RATING", initial_rating))
        self.k_factor = float(os.getenv("ELO_K_FACTOR", k_factor))
        self.home_advantage = home_advantage
        self.use_mov = use_mov

        # In-memory cache of current ratings
        self._ratings_cache: dict[tuple, float] = {}

    def get_team_rating(self, team_id: int, season: int) -> float:
        """
        Get current Elo rating for a team.

        Priority order:
        1. In-memory cache
        2. team_elo table (current/canonical rating)
        3. elo_ratings table (historical, latest record)
        4. Default initial rating (1500)

        Args:
            team_id: Team ID
            season: Season year

        Returns:
            Current Elo rating
        """
        cache_key = (team_id, season)

        # Check cache first
        if cache_key in self._ratings_cache:
            return self._ratings_cache[cache_key]

        # Check team_elo table (current rating) first
        current_elo = self.db_repo.get_current_team_elo(team_id, season)
        if current_elo:
            rating = current_elo.elo_rating
            self._ratings_cache[cache_key] = rating
            return rating

        # Fall back to elo_ratings table (history)
        elo_record = self.db_repo.get_latest_elo(team_id, season)
        if elo_record:
            rating = elo_record.rating
        else:
            # New team starts at initial rating
            rating = self.initial_rating
            logger.info(f"Initializing team {team_id} with rating {rating} for season {season}")

        # Update cache
        self._ratings_cache[cache_key] = rating
        return rating

    def calculate_p0(
        self,
        home_team_id: int,
        away_team_id: int,
        season: int,
    ) -> tuple[float, float, float]:
        """
        Calculate P0 (base win probability from Elo) for a game.

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            season: Season year

        Returns:
            Tuple of (home_win_prob, home_elo, away_elo)
        """
        home_elo = self.get_team_rating(home_team_id, season)
        away_elo = self.get_team_rating(away_team_id, season)

        home_win_prob = calculate_win_probability(
            home_elo,
            away_elo,
            self.home_advantage,
        )

        logger.debug(
            f"P0 calculation: Home {home_team_id} ({home_elo:.1f}) vs "
            f"Away {away_team_id} ({away_elo:.1f}) = {home_win_prob:.3f}"
        )

        return home_win_prob, home_elo, away_elo

    def update_ratings(
        self,
        home_team_id: int,
        away_team_id: int,
        home_score: int,
        away_score: int,
        season: int,
        game_id: int | None = None,
    ) -> tuple[float, float]:
        """
        Update Elo ratings after a game.

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            home_score: Home team final score
            away_score: Away team final score
            season: Season year
            game_id: Optional game ID for tracking

        Returns:
            Tuple of (new_home_rating, new_away_rating)
        """
        # Get current ratings
        home_elo = self.get_team_rating(home_team_id, season)
        away_elo = self.get_team_rating(away_team_id, season)

        # Calculate expected scores
        home_expected = calculate_win_probability(home_elo, away_elo, self.home_advantage)
        away_expected = 1 - home_expected

        # Actual scores (1 for win, 0 for loss)
        home_actual = 1.0 if home_score > away_score else 0.0
        away_actual = 1.0 - home_actual

        # Calculate K-factor with margin of victory multiplier
        k_factor = self.k_factor
        if self.use_mov:
            point_diff = abs(home_score - away_score)
            winner_elo = home_elo if home_actual == 1.0 else away_elo
            loser_elo = away_elo if home_actual == 1.0 else home_elo
            mov_multiplier = margin_of_victory_multiplier(point_diff, winner_elo, loser_elo)
            k_factor *= mov_multiplier

        # Update ratings
        new_home_elo = calculate_elo_change(home_elo, home_actual, home_expected, k_factor)
        new_away_elo = calculate_elo_change(away_elo, away_actual, away_expected, k_factor)

        # Save to elo_ratings table (history)
        self.db_repo.save_elo_rating(home_team_id, new_home_elo, season, game_id)
        self.db_repo.save_elo_rating(away_team_id, new_away_elo, season, game_id)

        # Update team_elo table (current canonical rating)
        self.db_repo.upsert_current_team_elo(home_team_id, season, new_home_elo)
        self.db_repo.upsert_current_team_elo(away_team_id, season, new_away_elo)

        # Update cache
        self._ratings_cache[(home_team_id, season)] = new_home_elo
        self._ratings_cache[(away_team_id, season)] = new_away_elo

        logger.info(
            f"Updated ratings for game {game_id}: "
            f"Home {home_team_id} {home_elo:.1f} -> {new_home_elo:.1f} "
            f"({new_home_elo - home_elo:+.1f}), "
            f"Away {away_team_id} {away_elo:.1f} -> {new_away_elo:.1f} "
            f"({new_away_elo - away_elo:+.1f})"
        )

        return new_home_elo, new_away_elo

    def reset_season_ratings(
        self,
        season: int,
        carry_over_pct: float = 0.75,
        force_reset: bool = False,
    ) -> dict[int, float]:
        """
        Reset ratings for a new season with regression to mean.

        Uses EloInitializer to initialize the team_elo table and also
        creates entries in the elo_ratings history table.

        Args:
            season: New season year
            carry_over_pct: Percentage of previous rating to carry over (0.0-1.0)
            force_reset: If True, overwrite existing ratings

        Returns:
            Dict mapping team_id to new rating
        """
        # Use EloInitializer for team_elo table
        session = self.db_repo.get_session()
        try:
            initializer = EloInitializer(
                session=session,
                default_elo=self.initial_rating,
                carryover_weight=carry_over_pct,
            )

            result = initializer.initialize_season(
                season=season,
                use_carryover=True,
                force_reset=force_reset,
            )

            # Also save to elo_ratings history table for compatibility
            for team_id, rating in result.ratings.items():
                self.db_repo.save_elo_rating(team_id, rating, season)
                self._ratings_cache[(team_id, season)] = rating

                logger.info(
                    f"Reset team {team_id} for season {season}: rating = {rating:.1f}"
                )

            logger.info(
                f"Season {season} initialized: {result.teams_initialized} teams "
                f"({result.teams_with_carryover} carryover, {result.teams_with_default} default)"
            )

            return result.ratings

        finally:
            session.close()
