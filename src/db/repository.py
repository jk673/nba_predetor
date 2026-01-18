"""Database repository pattern for data access."""

import logging
import os
from datetime import date, datetime

from dotenv import load_dotenv
from sqlalchemy import create_engine, desc
from sqlalchemy.orm import Session, sessionmaker

from .schema import (
    Base,
    GameRecord,
    InjuryRecord,
    PlayerRecord,
    PlayerStatRecord,
    StandingRecord,
    TeamRecord,
)

load_dotenv()

logger = logging.getLogger(__name__)


class DatabaseRepository:
    """Repository pattern for core NBA schema operations."""

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or os.getenv(
            "DATABASE_URL", "sqlite:///./nba_predictor.db"
        )

        self.engine = create_engine(self.database_url, echo=False)
        self.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=self.engine)

        Base.metadata.create_all(bind=self.engine)
        logger.info(f"Database initialized at {self.database_url}")

    def get_session(self) -> Session:
        return self.SessionLocal()

    # ===== Teams =====
    def upsert_team(self, team_data: dict) -> TeamRecord:
        """Insert or update a team by API team_id."""
        with self.get_session() as session:
            team_id = str(team_data["team_id"])
            team_data = dict(team_data)
            team_data["team_id"] = team_id

            team = session.query(TeamRecord).filter_by(team_id=team_id).first()

            if team:
                for key, value in team_data.items():
                    setattr(team, key, value)
            else:
                team = TeamRecord(**team_data)
                session.add(team)

            session.commit()
            session.refresh(team)
            return team

    def get_team(self, team_id: str | int) -> TeamRecord | None:
        """Get team by API team_id."""
        with self.get_session() as session:
            return session.query(TeamRecord).filter_by(team_id=str(team_id)).first()

    def get_team_by_id(self, team_pk: int) -> TeamRecord | None:
        """Get team by internal primary key id."""
        with self.get_session() as session:
            return session.query(TeamRecord).filter_by(id=team_pk).first()

    def get_team_by_abbreviation(self, abbreviation: str) -> TeamRecord | None:
        """Get team by abbreviation (case-insensitive)."""
        with self.get_session() as session:
            return (
                session.query(TeamRecord)
                .filter(TeamRecord.abbreviation.ilike(abbreviation))
                .first()
            )

    def get_all_teams(self) -> list[TeamRecord]:
        """Get all teams."""
        with self.get_session() as session:
            return session.query(TeamRecord).all()

    # ===== Players =====
    def upsert_player(self, player_data: dict) -> PlayerRecord:
        """Insert or update player by API player_id."""
        with self.get_session() as session:
            player_id = str(player_data["player_id"])
            player_data = dict(player_data)
            player_data["player_id"] = player_id

            player = session.query(PlayerRecord).filter_by(player_id=player_id).first()

            if player:
                for key, value in player_data.items():
                    setattr(player, key, value)
            else:
                player = PlayerRecord(**player_data)
                session.add(player)

            session.commit()
            session.refresh(player)
            return player

    def get_player(self, player_id: str | int) -> PlayerRecord | None:
        """Get player by API player_id."""
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(player_id=str(player_id)).first()

    def get_player_by_id(self, player_pk: int) -> PlayerRecord | None:
        """Get player by internal primary key id."""
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(id=player_pk).first()

    def get_team_players(self, team_id: int) -> list[PlayerRecord]:
        """Get all players for a team (by internal team id)."""
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(team_id=team_id).all()

    def upsert_player_roster(
        self, player_data: dict, team_abbr: str, season: int, effective_date: datetime | None = None
    ) -> tuple[PlayerRecord, str]:
        """Simplified roster upsert (no team history tracking)."""
        team = self.get_team_by_abbreviation(team_abbr)
        if team:
            player_data = dict(player_data)
            player_data["team_id"] = team.id

        existing = self.get_player(player_data["player_id"])
        action = "inserted" if existing is None else "updated"

        player = self.upsert_player(player_data)
        return player, action

    # ===== Games =====
    def upsert_game(self, game_data: dict) -> GameRecord:
        """Insert or update game by API game_id."""
        with self.get_session() as session:
            game = session.query(GameRecord).filter_by(game_id=str(game_data["game_id"])).first()

            if game:
                for key, value in game_data.items():
                    setattr(game, key, value)
            else:
                game = GameRecord(**game_data)
                session.add(game)

            session.commit()
            session.refresh(game)
            return game

    def get_game(self, game_id: str | int) -> GameRecord | None:
        """Get game by API game_id."""
        with self.get_session() as session:
            return session.query(GameRecord).filter_by(game_id=str(game_id)).first()

    def get_games_by_date(self, game_date: date) -> list[GameRecord]:
        """Get all games on a specific date."""
        with self.get_session() as session:
            return session.query(GameRecord).filter_by(date=game_date).all()

    def get_team_games(self, team_id: int, season: int | None = None) -> list[GameRecord]:
        """Get all games for a team, optionally filtered by season."""
        with self.get_session() as session:
            query = session.query(GameRecord).filter(
                (GameRecord.home_team_id == team_id) | (GameRecord.away_team_id == team_id)
            )

            if season:
                query = query.filter_by(season=season)

            return query.order_by(GameRecord.date).all()

    # ===== Player Stats =====
    def upsert_player_stats(self, stats_data: dict) -> tuple[PlayerStatRecord, str]:
        """Insert or update player_stats by (player_id, game_id)."""
        with self.get_session() as session:
            existing = (
                session.query(PlayerStatRecord)
                .filter_by(
                    player_id=stats_data["player_id"],
                    game_id=stats_data["game_id"],
                )
                .first()
            )

            if existing:
                for key, value in stats_data.items():
                    setattr(existing, key, value)
                session.commit()
                session.refresh(existing)
                return existing, "updated"

            record = PlayerStatRecord(**stats_data)
            session.add(record)
            session.commit()
            session.refresh(record)
            return record, "inserted"

    # ===== Injuries =====
    def upsert_injury(self, injury_data: dict, detected_at: datetime | None = None) -> tuple:
        """Insert or update injury record (best-effort mapping)."""
        player_id = injury_data.get("player_id")
        team_id = injury_data.get("team_id")

        if isinstance(player_id, str):
            player = self.get_player(player_id)
            if not player:
                player_name = injury_data.get("player_name") or "Unknown Player"
                player = self.upsert_player({"player_id": player_id, "name": player_name})
            player_id = player.id

        if isinstance(player_id, int):
            existing_player = self.get_player_by_id(player_id)
            if not existing_player and injury_data.get("player_name"):
                player = self.upsert_player(
                    {
                        "player_id": str(player_id),
                        "name": injury_data.get("player_name"),
                    }
                )
                player_id = player.id

        if team_id is None and injury_data.get("team_abbr"):
            team = self.get_team_by_abbreviation(injury_data["team_abbr"])
            if not team:
                team = self.upsert_team(
                    {
                        "team_id": injury_data["team_abbr"].lower(),
                        "name": injury_data["team_abbr"].upper(),
                        "abbreviation": injury_data["team_abbr"].upper(),
                    }
                )
            team_id = team.id

        if player_id is None or team_id is None:
            raise ValueError("injury_data must include player_id and team_id or team_abbr")

        payload = dict(injury_data)
        if not payload.get("injury_type"):
            payload["injury_type"] = "injury"
        payload["player_id"] = player_id
        payload["team_id"] = team_id

        with self.get_session() as session:
            existing = (
                session.query(InjuryRecord)
                .filter_by(
                    player_id=player_id,
                    team_id=team_id,
                    injury_type=payload.get("injury_type"),
                    start_date=payload.get("start_date"),
                    end_date=None,
                )
                .first()
            )

            if existing:
                for key, value in payload.items():
                    setattr(existing, key, value)
                session.commit()
                session.refresh(existing)
                return existing, "updated"

            record = InjuryRecord(**payload)
            session.add(record)
            session.commit()
            session.refresh(record)
            return record, "inserted"

    def resolve_missing_injuries(
        self,
        team_abbr: str,
        current_player_ids: list[int | str],
        resolved_at: datetime | None = None,
    ) -> int:
        """Mark injuries as resolved for players no longer in current list."""
        resolved_at = resolved_at or datetime.utcnow()
        team = self.get_team_by_abbreviation(team_abbr)
        if not team:
            return 0

        internal_ids: set[int] = set()
        for pid in current_player_ids:
            if isinstance(pid, str):
                player = self.get_player(pid)
                if player:
                    internal_ids.add(player.id)
            else:
                internal_ids.add(pid)

        with self.get_session() as session:
            injuries = (
                session.query(InjuryRecord)
                .filter_by(team_id=team.id)
                .filter(InjuryRecord.end_date.is_(None))
                .all()
            )

            resolved_count = 0
            for injury in injuries:
                if injury.player_id not in internal_ids:
                    injury.end_date = resolved_at.date()
                    injury.updated_at = resolved_at
                    resolved_count += 1

            if resolved_count > 0:
                session.commit()

            return resolved_count

    # ===== Standings =====
    def upsert_standing(self, standing_data: dict) -> StandingRecord:
        """Insert or update standing by (team_id, season, date)."""
        with self.get_session() as session:
            standing = (
                session.query(StandingRecord)
                .filter_by(
                    team_id=standing_data["team_id"],
                    season=standing_data["season"],
                    date=standing_data["date"],
                )
                .first()
            )

            if standing:
                for key, value in standing_data.items():
                    setattr(standing, key, value)
            else:
                standing = StandingRecord(**standing_data)
                session.add(standing)

            session.commit()
            session.refresh(standing)
            return standing

    def get_standings_by_date(
        self, snapshot_date: date, season: int | None = None
    ) -> list[StandingRecord]:
        """Get all standings for a specific date."""
        with self.get_session() as session:
            query = session.query(StandingRecord).filter_by(date=snapshot_date)
            if season:
                query = query.filter_by(season=season)
            return query.all()

    def get_team_standing(
        self, team_id: int, season: int, snapshot_date: date | None = None
    ) -> StandingRecord | None:
        """Get standing for a specific team."""
        with self.get_session() as session:
            query = session.query(StandingRecord).filter_by(team_id=team_id, season=season)

            if snapshot_date:
                query = query.filter_by(date=snapshot_date)
            else:
                query = query.order_by(desc(StandingRecord.date))

            return query.first()

    def get_latest_standings(self, season: int) -> list[StandingRecord]:
        """Get the most recent standings for a season."""
        with self.get_session() as session:
            latest_date = (
                session.query(StandingRecord.date)
                .filter_by(season=season)
                .order_by(desc(StandingRecord.date))
                .first()
            )

            if not latest_date:
                return []

            return session.query(StandingRecord).filter_by(season=season, date=latest_date[0]).all()

    def count_standings_by_date(self, snapshot_date: date, season: int) -> int:
        """Count standings records for a specific date and season."""
        with self.get_session() as session:
            return (
                session.query(StandingRecord).filter_by(date=snapshot_date, season=season).count()
            )

    # ===== Deprecated APIs (removed tables) =====
    def upsert_player_season_stats(self, stats_data: dict) -> tuple:
        raise NotImplementedError(
            "player_season_stats table was removed in core schema. "
            "Use player_stats with per-game data instead."
        )

    def get_player_season_stats(self, player_id: int, season: int) -> list:
        raise NotImplementedError("player_season_stats table was removed in core schema.")

    def count_player_season_stats(self, season: int) -> int:
        raise NotImplementedError("player_season_stats table was removed in core schema.")

    def save_prediction(self, prediction_data: dict):
        raise NotImplementedError("predictions table was removed in core schema.")

    def get_predictions_by_game(self, game_id: int):
        raise NotImplementedError("predictions table was removed in core schema.")

    def get_predictions_by_date(self, prediction_date: datetime):
        raise NotImplementedError("predictions table was removed in core schema.")

    def update_prediction_outcome(self, prediction_id: int, actual_home_win: bool) -> None:
        raise NotImplementedError("predictions table was removed in core schema.")

    def save_elo_rating(self, team_id: int, rating: float, season: int, game_id: int | None = None):
        raise NotImplementedError("elo_ratings table was removed in core schema.")

    def get_latest_elo(self, team_id: int, season: int):
        raise NotImplementedError("elo_ratings table was removed in core schema.")

    def get_team_elo_history(self, team_id: int, season: int):
        raise NotImplementedError("elo_ratings table was removed in core schema.")
