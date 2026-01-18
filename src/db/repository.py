"""
Database repository pattern for data access.
"""

import logging
import os
from datetime import datetime

from dotenv import load_dotenv
from sqlalchemy import create_engine, desc
from sqlalchemy.orm import Session, sessionmaker

from .schema import (
    Base,
    EloRating,
    GameRecord,
    InjuryRecord,
    PlayerRecord,
    PlayerSeasonStatsRecord,
    PlayerTeamHistory,
    Prediction,
    StandingRecord,
    TeamRecord,
)

load_dotenv()

logger = logging.getLogger(__name__)


class DatabaseRepository:
    """
    Repository pattern for database operations.

    Provides clean interface for CRUD operations on NBA prediction data.
    """

    def __init__(self, database_url: str | None = None):
        """
        Initialize database repository.

        Args:
            database_url: Database connection URL (defaults to DATABASE_URL env var)
        """
        self.database_url = database_url or os.getenv(
            "DATABASE_URL", "sqlite:///./nba_predictor.db"
        )

        self.engine = create_engine(self.database_url, echo=False)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)

        # Create tables if they don't exist
        Base.metadata.create_all(bind=self.engine)
        logger.info(f"Database initialized at {self.database_url}")

    def get_session(self) -> Session:
        """Get a new database session."""
        return self.SessionLocal()

    # Team operations
    def upsert_team(self, team_data: dict) -> TeamRecord:
        """Insert or update team record."""
        with self.get_session() as session:
            team = session.query(TeamRecord).filter_by(team_id=team_data["team_id"]).first()

            if team:
                for key, value in team_data.items():
                    setattr(team, key, value)
            else:
                team = TeamRecord(**team_data)
                session.add(team)

            session.commit()
            session.refresh(team)
            return team

    def get_team(self, team_id: int) -> TeamRecord | None:
        """Get team by ID."""
        with self.get_session() as session:
            return session.query(TeamRecord).filter_by(team_id=team_id).first()

    def get_all_teams(self) -> list[TeamRecord]:
        """Get all teams."""
        with self.get_session() as session:
            return session.query(TeamRecord).all()

    # Game operations
    def upsert_game(self, game_data: dict) -> GameRecord:
        """Insert or update game record."""
        with self.get_session() as session:
            game = session.query(GameRecord).filter_by(game_id=game_data["game_id"]).first()

            if game:
                for key, value in game_data.items():
                    setattr(game, key, value)
            else:
                game = GameRecord(**game_data)
                session.add(game)

            session.commit()
            session.refresh(game)
            return game

    def get_game(self, game_id: int) -> GameRecord | None:
        """Get game by ID."""
        with self.get_session() as session:
            return session.query(GameRecord).filter_by(game_id=game_id).first()

    def get_games_by_date(self, game_date: datetime) -> list[GameRecord]:
        """Get all games on a specific date."""
        with self.get_session() as session:
            return session.query(GameRecord).filter_by(game_date=game_date).all()

    def get_team_games(self, team_id: int, season: int | None = None) -> list[GameRecord]:
        """Get all games for a team, optionally filtered by season."""
        with self.get_session() as session:
            query = session.query(GameRecord).filter(
                (GameRecord.home_team_id == team_id) | (GameRecord.away_team_id == team_id)
            )

            if season:
                query = query.filter_by(season=season)

            return query.order_by(GameRecord.game_date).all()

    # Player operations
    def upsert_player(self, player_data: dict) -> PlayerRecord:
        """Insert or update player record."""
        with self.get_session() as session:
            player = (
                session.query(PlayerRecord).filter_by(player_id=player_data["player_id"]).first()
            )

            if player:
                for key, value in player_data.items():
                    setattr(player, key, value)
                player.updated_at = datetime.utcnow()
            else:
                player = PlayerRecord(**player_data)
                session.add(player)

            session.commit()
            session.refresh(player)
            return player

    def get_team_players(self, team_id: int) -> list[PlayerRecord]:
        """Get all players for a team."""
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(team_id=team_id).all()

    def get_injured_players(self, team_id: int | None = None) -> list[PlayerRecord]:
        """Get injured players, optionally filtered by team."""
        with self.get_session() as session:
            query = session.query(PlayerRecord).filter_by(is_injured=True)

            if team_id:
                query = query.filter_by(team_id=team_id)

            return query.all()

    # Elo rating operations
    def save_elo_rating(
        self, team_id: int, rating: float, season: int, game_id: int | None = None
    ) -> EloRating:
        """Save new Elo rating for a team."""
        with self.get_session() as session:
            elo = EloRating(
                team_id=team_id,
                rating=rating,
                season=season,
                game_id=game_id,
            )
            session.add(elo)
            session.commit()
            session.refresh(elo)
            return elo

    def get_latest_elo(self, team_id: int, season: int) -> EloRating | None:
        """Get the most recent Elo rating for a team in a season."""
        with self.get_session() as session:
            return (
                session.query(EloRating)
                .filter_by(team_id=team_id, season=season)
                .order_by(desc(EloRating.updated_at))
                .first()
            )

    def get_team_elo_history(self, team_id: int, season: int) -> list[EloRating]:
        """Get Elo rating history for a team in a season."""
        with self.get_session() as session:
            return (
                session.query(EloRating)
                .filter_by(team_id=team_id, season=season)
                .order_by(EloRating.updated_at)
                .all()
            )

    # Prediction operations
    def save_prediction(self, prediction_data: dict) -> Prediction:
        """Save prediction record."""
        with self.get_session() as session:
            prediction = Prediction(**prediction_data)
            session.add(prediction)
            session.commit()
            session.refresh(prediction)
            return prediction

    def get_predictions_by_game(self, game_id: int) -> list[Prediction]:
        """Get all predictions for a game."""
        with self.get_session() as session:
            return session.query(Prediction).filter_by(game_id=game_id).all()

    def get_predictions_by_date(self, prediction_date: datetime) -> list[Prediction]:
        """Get all predictions made on a specific date."""
        with self.get_session() as session:
            return session.query(Prediction).filter_by(prediction_date=prediction_date).all()

    def update_prediction_outcome(self, prediction_id: int, actual_home_win: bool) -> None:
        """Update prediction with actual game outcome."""
        with self.get_session() as session:
            prediction = session.query(Prediction).filter_by(id=prediction_id).first()
            if prediction:
                prediction.actual_home_win = actual_home_win
                session.commit()

    # Standing operations
    def upsert_standing(self, standing_data: dict) -> StandingRecord:
        """
        Insert or update standing record.

        Uses team_id + season + snapshot_date as the unique key for upsert.
        """
        with self.get_session() as session:
            standing = (
                session.query(StandingRecord)
                .filter_by(
                    team_id=standing_data["team_id"],
                    season=standing_data["season"],
                    snapshot_date=standing_data["snapshot_date"],
                )
                .first()
            )

            if standing:
                for key, value in standing_data.items():
                    setattr(standing, key, value)
                standing.updated_at = datetime.utcnow()
            else:
                standing = StandingRecord(**standing_data)
                session.add(standing)

            session.commit()
            session.refresh(standing)
            return standing

    def get_standings_by_date(
        self, snapshot_date: datetime, season: int | None = None
    ) -> list[StandingRecord]:
        """Get all standings for a specific snapshot date."""
        with self.get_session() as session:
            query = session.query(StandingRecord).filter_by(snapshot_date=snapshot_date)

            if season:
                query = query.filter_by(season=season)

            return query.all()

    def get_team_standing(
        self, team_id: int, season: int, snapshot_date: datetime | None = None
    ) -> StandingRecord | None:
        """Get standing for a specific team."""
        with self.get_session() as session:
            query = session.query(StandingRecord).filter_by(team_id=team_id, season=season)

            if snapshot_date:
                query = query.filter_by(snapshot_date=snapshot_date)
            else:
                query = query.order_by(desc(StandingRecord.snapshot_date))

            return query.first()

    def get_latest_standings(self, season: int) -> list[StandingRecord]:
        """Get the most recent standings for a season."""
        with self.get_session() as session:
            # Get the latest snapshot date for this season
            latest_date = (
                session.query(StandingRecord.snapshot_date)
                .filter_by(season=season)
                .order_by(desc(StandingRecord.snapshot_date))
                .first()
            )

            if not latest_date:
                return []

            return (
                session.query(StandingRecord)
                .filter_by(season=season, snapshot_date=latest_date[0])
                .order_by(StandingRecord.rank_overall)
                .all()
            )

    def count_standings_by_date(self, snapshot_date: datetime, season: int) -> int:
        """Count standings records for a specific date and season."""
        with self.get_session() as session:
            return (
                session.query(StandingRecord)
                .filter_by(snapshot_date=snapshot_date, season=season)
                .count()
            )

    # Player roster operations with team history tracking
    def upsert_player_roster(
        self,
        player_data: dict,
        team_abbr: str,
        season: int,
        effective_date: datetime | None = None,
    ) -> tuple:
        """
        Insert or update player record and manage team history.

        Implements KEEP HISTORY policy:
        - If player has open record for same team+season: do nothing to history
        - If player has open record for different team: close it and open new one
        - If no open record: create new one

        Args:
            player_data: Player data dict with player_id, name, position, age, salary
            team_abbr: Team abbreviation
            season: NBA season year
            effective_date: When the assignment became effective (defaults to now)

        Returns:
            Tuple of (PlayerRecord, action) where action is:
            - "inserted": new player created
            - "updated": existing player updated
            - "history_changed": team history was modified (trade/transfer)
            - "no_change": player exists, same team, no updates needed
        """
        effective_date = effective_date or datetime.utcnow()
        action = "no_change"

        with self.get_session() as session:
            # Upsert player record
            player = (
                session.query(PlayerRecord).filter_by(player_id=player_data["player_id"]).first()
            )

            if player:
                # Update existing player
                changed = False
                for key, value in player_data.items():
                    if getattr(player, key, None) != value:
                        setattr(player, key, value)
                        changed = True
                if changed:
                    player.updated_at = datetime.utcnow()
                    action = "updated"
            else:
                # Insert new player
                player = PlayerRecord(**player_data)
                session.add(player)
                session.flush()  # Get player_id
                action = "inserted"

            # Manage team history
            history_action = self._manage_team_history(
                session, player.player_id, team_abbr, season, effective_date
            )

            if history_action == "history_changed":
                action = "history_changed"
            elif history_action == "inserted" and action == "no_change":
                action = "updated"

            session.commit()
            session.refresh(player)
            return player, action

    def _manage_team_history(
        self,
        session: Session,
        player_id: int,
        team_abbr: str,
        season: int,
        effective_date: datetime,
    ) -> str:
        """
        Manage player team history within a session.

        Args:
            session: Active database session
            player_id: Player ID
            team_abbr: New team abbreviation
            season: NBA season
            effective_date: When assignment became effective

        Returns:
            Action taken: "no_change", "inserted", "history_changed"
        """
        team_abbr = team_abbr.lower()

        # Find current open record for this player+season
        current_record = (
            session.query(PlayerTeamHistory)
            .filter_by(player_id=player_id, season=season, effective_to=None)
            .first()
        )

        if current_record:
            if current_record.team_abbr == team_abbr:
                # Same team, no change needed
                return "no_change"
            else:
                # Different team - close current record and open new one
                current_record.effective_to = effective_date

                new_record = PlayerTeamHistory(
                    player_id=player_id,
                    team_abbr=team_abbr,
                    season=season,
                    effective_from=effective_date,
                    effective_to=None,
                )
                session.add(new_record)
                return "history_changed"
        else:
            # No current record - create new one
            new_record = PlayerTeamHistory(
                player_id=player_id,
                team_abbr=team_abbr,
                season=season,
                effective_from=effective_date,
                effective_to=None,
            )
            session.add(new_record)
            return "inserted"

    def get_player_current_team(self, player_id: int, season: int) -> PlayerTeamHistory | None:
        """Get the current team assignment for a player in a season."""
        with self.get_session() as session:
            return (
                session.query(PlayerTeamHistory)
                .filter_by(player_id=player_id, season=season, effective_to=None)
                .first()
            )

    def get_player_team_history(
        self, player_id: int, season: int | None = None
    ) -> list[PlayerTeamHistory]:
        """Get all team history for a player, optionally filtered by season."""
        with self.get_session() as session:
            query = session.query(PlayerTeamHistory).filter_by(player_id=player_id)

            if season:
                query = query.filter_by(season=season)

            return query.order_by(PlayerTeamHistory.effective_from).all()

    def get_team_roster_by_abbr(self, team_abbr: str, season: int) -> list[PlayerRecord]:
        """Get current roster for a team by abbreviation."""
        with self.get_session() as session:
            # Get player IDs with current assignment to this team
            player_ids = (
                session.query(PlayerTeamHistory.player_id)
                .filter_by(team_abbr=team_abbr.lower(), season=season, effective_to=None)
                .all()
            )

            if not player_ids:
                return []

            player_id_list = [p[0] for p in player_ids]
            return (
                session.query(PlayerRecord).filter(PlayerRecord.player_id.in_(player_id_list)).all()
            )

    def count_players(self) -> int:
        """Count total players in database."""
        with self.get_session() as session:
            return session.query(PlayerRecord).count()

    def count_player_team_history(self, season: int | None = None) -> int:
        """Count team history records, optionally filtered by season."""
        with self.get_session() as session:
            query = session.query(PlayerTeamHistory)
            if season:
                query = query.filter_by(season=season)
            return query.count()

    def get_player_by_id(self, player_id: int) -> PlayerRecord | None:
        """Get player by ID."""
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(player_id=player_id).first()

    # Injury operations
    def upsert_injury(
        self,
        injury_data: dict,
        detected_at: datetime | None = None,
    ) -> tuple:
        """
        Insert or update injury record.

        If an active injury exists for the same player+team, update it.
        Otherwise, create a new injury record.

        Args:
            injury_data: Dict with player_id, player_name, team_abbr, status, description
            detected_at: When injury was detected (defaults to now)

        Returns:
            Tuple of (InjuryRecord, action) where action is:
            - "inserted": new injury created
            - "updated": existing injury updated
            - "no_change": injury exists, no updates needed
        """
        detected_at = detected_at or datetime.utcnow()
        action = "no_change"

        with self.get_session() as session:
            # Find existing active injury for this player
            existing = (
                session.query(InjuryRecord)
                .filter_by(
                    player_id=injury_data["player_id"],
                    team_abbr=injury_data["team_abbr"].lower(),
                    active=True,
                )
                .first()
            )

            if existing:
                # Update existing injury if status or description changed
                changed = False
                if existing.status != injury_data.get("status"):
                    existing.status = injury_data.get("status")
                    changed = True
                if existing.description != injury_data.get("description"):
                    existing.description = injury_data.get("description")
                    changed = True
                if existing.player_name != injury_data.get("player_name"):
                    existing.player_name = injury_data.get("player_name")
                    changed = True

                if changed:
                    existing.updated_at = datetime.utcnow()
                    action = "updated"

                session.commit()
                session.refresh(existing)
                return existing, action
            else:
                # Create new injury record
                injury = InjuryRecord(
                    player_id=injury_data["player_id"],
                    player_name=injury_data["player_name"],
                    team_abbr=injury_data["team_abbr"].lower(),
                    status=injury_data["status"],
                    description=injury_data.get("description"),
                    injury_date=injury_data.get("injury_date"),
                    active=True,
                    detected_at=detected_at,
                    resolved_at=None,
                )
                session.add(injury)
                session.commit()
                session.refresh(injury)
                return injury, "inserted"

    def get_active_injuries_by_team(self, team_abbr: str) -> list[InjuryRecord]:
        """Get all active injuries for a team."""
        with self.get_session() as session:
            return (
                session.query(InjuryRecord)
                .filter_by(team_abbr=team_abbr.lower(), active=True)
                .all()
            )

    def get_all_active_injuries(self) -> list[InjuryRecord]:
        """Get all active injuries across all teams."""
        with self.get_session() as session:
            return session.query(InjuryRecord).filter_by(active=True).all()

    def resolve_missing_injuries(
        self,
        team_abbr: str,
        current_player_ids: list[int],
        resolved_at: datetime | None = None,
    ) -> int:
        """
        Mark injuries as resolved if player is no longer in the injury list.

        Args:
            team_abbr: Team abbreviation
            current_player_ids: List of player IDs currently injured for this team
            resolved_at: When to mark as resolved (defaults to now)

        Returns:
            Number of injuries resolved
        """
        resolved_at = resolved_at or datetime.utcnow()
        resolved_count = 0

        with self.get_session() as session:
            # Get all active injuries for this team
            active_injuries = (
                session.query(InjuryRecord)
                .filter_by(team_abbr=team_abbr.lower(), active=True)
                .all()
            )

            for injury in active_injuries:
                if injury.player_id not in current_player_ids:
                    injury.active = False
                    injury.resolved_at = resolved_at
                    injury.updated_at = datetime.utcnow()
                    resolved_count += 1

            session.commit()

        return resolved_count

    def count_injuries(self, active_only: bool = False) -> int:
        """Count total injuries in database."""
        with self.get_session() as session:
            query = session.query(InjuryRecord)
            if active_only:
                query = query.filter_by(active=True)
            return query.count()

    def count_active_injuries_by_team(self, team_abbr: str) -> int:
        """Count active injuries for a specific team."""
        with self.get_session() as session:
            return (
                session.query(InjuryRecord)
                .filter_by(team_abbr=team_abbr.lower(), active=True)
                .count()
            )

    # Player Season Stats operations
    def upsert_player_season_stats(
        self,
        stats_data: dict,
    ) -> tuple:
        """
        Insert or update player season stats record.

        Uses player_id + team_abbr + season as the unique key for upsert.

        Args:
            stats_data: Dict with player_id, player_name, team_abbr, season,
                       and stats fields (ppg, apg, rpg, mpg, fg_pct, three_p_pct)

        Returns:
            Tuple of (PlayerSeasonStatsRecord, action) where action is:
            - "inserted": new stats record created
            - "updated": existing stats record updated
            - "no_change": stats exist, no updates needed
        """
        action = "no_change"

        with self.get_session() as session:
            # Find existing stats for this player+team+season
            existing = (
                session.query(PlayerSeasonStatsRecord)
                .filter_by(
                    player_id=stats_data["player_id"],
                    team_abbr=stats_data["team_abbr"].lower(),
                    season=stats_data["season"],
                )
                .first()
            )

            if existing:
                # Update existing record if any stat changed
                changed = False
                for key, value in stats_data.items():
                    if key in ("player_id", "team_abbr", "season"):
                        continue
                    current_val = getattr(existing, key, None)
                    if current_val != value:
                        setattr(existing, key, value)
                        changed = True

                if changed:
                    existing.updated_at = datetime.utcnow()
                    action = "updated"

                session.commit()
                session.refresh(existing)
                return existing, action
            else:
                # Create new stats record
                stats_data["team_abbr"] = stats_data["team_abbr"].lower()
                stats = PlayerSeasonStatsRecord(**stats_data)
                session.add(stats)
                session.commit()
                session.refresh(stats)
                return stats, "inserted"

    def get_player_season_stats(
        self,
        player_id: int,
        season: int,
        team_abbr: str | None = None,
    ) -> PlayerSeasonStatsRecord | None:
        """Get season stats for a player."""
        with self.get_session() as session:
            query = session.query(PlayerSeasonStatsRecord).filter_by(
                player_id=player_id,
                season=season,
            )
            if team_abbr:
                query = query.filter_by(team_abbr=team_abbr.lower())
            return query.first()

    def get_team_season_stats(
        self,
        team_abbr: str,
        season: int,
    ) -> list[PlayerSeasonStatsRecord]:
        """Get all player stats for a team in a season, ordered by PPG."""
        with self.get_session() as session:
            return (
                session.query(PlayerSeasonStatsRecord)
                .filter_by(team_abbr=team_abbr.lower(), season=season)
                .order_by(desc(PlayerSeasonStatsRecord.ppg))
                .all()
            )

    def get_top_scorers(
        self,
        season: int,
        limit: int = 10,
    ) -> list[PlayerSeasonStatsRecord]:
        """Get top scorers in the league for a season."""
        with self.get_session() as session:
            return (
                session.query(PlayerSeasonStatsRecord)
                .filter_by(season=season)
                .filter(PlayerSeasonStatsRecord.ppg.isnot(None))
                .order_by(desc(PlayerSeasonStatsRecord.ppg))
                .limit(limit)
                .all()
            )

    def count_player_season_stats(
        self,
        season: int | None = None,
        team_abbr: str | None = None,
    ) -> int:
        """Count player season stats records."""
        with self.get_session() as session:
            query = session.query(PlayerSeasonStatsRecord)
            if season:
                query = query.filter_by(season=season)
            if team_abbr:
                query = query.filter_by(team_abbr=team_abbr.lower())
            return query.count()

    def delete_player_season_stats_by_team(
        self,
        team_abbr: str,
        season: int,
    ) -> int:
        """Delete all stats for a team in a season. Returns count deleted."""
        with self.get_session() as session:
            count = (
                session.query(PlayerSeasonStatsRecord)
                .filter_by(team_abbr=team_abbr.lower(), season=season)
                .delete()
            )
            session.commit()
            return count
