"""Database repository pattern for data access."""

import logging
import os
from datetime import date, datetime

from dotenv import load_dotenv
from sqlalchemy import create_engine, desc
from sqlalchemy.orm import Session, sessionmaker

from .schema import (
    Base,
    EloRatingRecord,
    GameRecord,
    InjuryRecord,
    PlayerRecord,
    PlayerSeasonStatsRecord,
    PlayerStatRecord,
    RosterHistoryRecord,
    StandingRecord,
    TeamEloRecord,
    TeamRecord,
)

load_dotenv()

logger = logging.getLogger(__name__)


def _normalize_game_data(game_data: dict) -> dict:
    """Normalize legacy game field names to current schema."""
    data = dict(game_data)

    # game_date -> date (legacy field overrides if present)
    if "game_date" in data:
        data["date"] = data.pop("game_date")

    # home_team_score -> home_score (legacy field overrides if present)
    if "home_team_score" in data:
        data["home_score"] = data.pop("home_team_score")

    # away_team_score -> away_score (legacy field overrides if present)
    if "away_team_score" in data:
        data["away_score"] = data.pop("away_team_score")

    # is_completed -> status (only if status not already present)
    if "is_completed" in data:
        is_completed = data.pop("is_completed")
        if "status" not in data:
            if is_completed:
                data["status"] = "Finished"
            elif is_completed is False:
                data["status"] = "Scheduled"

    return data


def _normalize_standing_data(standing_data: dict) -> dict:
    """Normalize standing data, handling snapshot_date."""
    data = dict(standing_data)

    # Ensure snapshot_date is mirrored to date if not present
    if "snapshot_date" in data and "date" not in data:
        data["date"] = data["snapshot_date"]

    # Mirror date to snapshot_date if snapshot_date not set
    if "date" in data and "snapshot_date" not in data:
        data["snapshot_date"] = data["date"]

    return data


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
        """Insert or update a team by API team_id.

        Note: team_id is stored as lowercase string for consistency.
        """
        with self.get_session() as session:
            team_id = team_data["team_id"]
            # Normalize to lowercase string for consistent storage
            team_id = str(team_id).lower().strip()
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
        # Normalize to lowercase string for lookup
        team_id = str(team_id).lower().strip()
        with self.get_session() as session:
            return session.query(TeamRecord).filter_by(team_id=team_id).first()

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
        """Insert or update player by API player_id.

        Note: player_id is stored as string for consistency.
        """
        with self.get_session() as session:
            player_id = player_data["player_id"]
            # Normalize to string for consistent storage
            player_id = str(player_id).strip()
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
        # Normalize to string for lookup
        player_id = str(player_id).strip()
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(player_id=player_id).first()

    def get_player_by_id(self, player_id: int | str) -> PlayerRecord | None:
        """Get player by external player_id (API ID).

        Note: This method searches by the external player_id field,
        not the internal database primary key.
        """
        # Normalize to string for lookup
        player_id = str(player_id).strip()
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(player_id=player_id).first()

    def get_team_players(self, team_id: int) -> list[PlayerRecord]:
        """Get all players for a team (by internal team id)."""
        with self.get_session() as session:
            return session.query(PlayerRecord).filter_by(team_id=team_id).all()

    def count_players(self) -> int:
        """Count total number of players in the database."""
        with self.get_session() as session:
            return session.query(PlayerRecord).count()

    def upsert_player_roster(
        self, player_data: dict, team_abbr: str, season: int, effective_date: datetime | None = None
    ) -> tuple[PlayerRecord, str]:
        """Insert or update player roster with team history tracking."""
        effective_date = effective_date or datetime.utcnow()

        # Get or create team
        team = self.get_team_by_abbreviation(team_abbr)
        if not team:
            team = self.upsert_team(
                {
                    "team_id": team_abbr.lower(),
                    "name": team_abbr.upper(),
                    "abbreviation": team_abbr.upper(),
                }
            )

        player_data = dict(player_data)
        player_data["team_id"] = team.id

        existing = self.get_player(player_data["player_id"])
        action = "inserted" if existing is None else "updated"

        player = self.upsert_player(player_data)

        # Handle roster history
        with self.get_session() as session:
            # Check current open roster history for this player and season
            current_history = (
                session.query(RosterHistoryRecord)
                .filter_by(
                    player_id=player.id,
                    season=season,
                )
                .filter(RosterHistoryRecord.effective_to.is_(None))
                .first()
            )

            if current_history:
                if current_history.team_abbr.lower() == team_abbr.lower():
                    # Same team, no change needed
                    if existing is not None:
                        action = "no_change"
                else:
                    # Different team - close old record and create new one
                    current_history.effective_to = effective_date
                    session.add(current_history)

                    new_history = RosterHistoryRecord(
                        player_id=player.id,
                        team_id=team.id,
                        team_abbr=team_abbr.lower(),
                        season=season,
                        effective_from=effective_date,
                    )
                    session.add(new_history)
            else:
                # No existing history - create new record
                new_history = RosterHistoryRecord(
                    player_id=player.id,
                    team_id=team.id,
                    team_abbr=team_abbr.lower(),
                    season=season,
                    effective_from=effective_date,
                )
                session.add(new_history)

            session.commit()

        return player, action

    def get_player_team_history(
        self, player_id: int | str, season: int
    ) -> list[RosterHistoryRecord]:
        """Get team history for a player in a specific season."""
        player = self.get_player_by_id(player_id)
        if not player:
            return []

        with self.get_session() as session:
            return (
                session.query(RosterHistoryRecord)
                .filter_by(player_id=player.id, season=season)
                .order_by(RosterHistoryRecord.effective_from)
                .all()
            )

    def get_player_current_team(
        self, player_id: int | str, season: int
    ) -> RosterHistoryRecord | None:
        """Get current team assignment for a player in a specific season."""
        player = self.get_player_by_id(player_id)
        if not player:
            return None

        with self.get_session() as session:
            return (
                session.query(RosterHistoryRecord)
                .filter_by(player_id=player.id, season=season)
                .filter(RosterHistoryRecord.effective_to.is_(None))
                .first()
            )

    def get_team_roster_by_abbr(self, team_abbr: str, season: int) -> list[PlayerRecord]:
        """Get current roster for a team by abbreviation."""
        team = self.get_team_by_abbreviation(team_abbr)
        if not team:
            return []

        with self.get_session() as session:
            # Get all players with open roster history for this team and season
            history_records = (
                session.query(RosterHistoryRecord)
                .filter_by(team_id=team.id, season=season)
                .filter(RosterHistoryRecord.effective_to.is_(None))
                .all()
            )

            player_ids = [h.player_id for h in history_records]
            if not player_ids:
                return []

            return session.query(PlayerRecord).filter(PlayerRecord.id.in_(player_ids)).all()

    # ===== Games =====
    def upsert_game(self, game_data: dict) -> GameRecord:
        """Insert or update game by API game_id.

        Note: game_id should be an integer. Non-numeric strings will be
        rejected - callers should use generate_game_id() from src.utils.hashing
        to create deterministic integer IDs.
        """
        game_data = _normalize_game_data(game_data)

        # Ensure game_id is an integer
        game_id = game_data.get("game_id")
        if isinstance(game_id, str):
            if game_id.isdigit():
                game_data["game_id"] = int(game_id)
            else:
                raise ValueError(
                    f"game_id must be numeric, got '{game_id}'. "
                    "Use generate_game_id() to create deterministic IDs."
                )

        # Remove any hybrid property aliases that can't be set directly
        readonly_props = {"game_date", "home_team_score", "away_team_score", "is_completed"}
        clean_data = {k: v for k, v in game_data.items() if k not in readonly_props}

        with self.get_session() as session:
            game = session.query(GameRecord).filter_by(game_id=clean_data["game_id"]).first()

            if game:
                for key, value in clean_data.items():
                    setattr(game, key, value)
            else:
                game = GameRecord(**clean_data)
                session.add(game)

            session.commit()
            session.refresh(game)
            return game

    def get_game(self, game_id: str | int) -> GameRecord | None:
        """Get game by API game_id."""
        # Convert string to int if numeric
        if isinstance(game_id, str) and game_id.isdigit():
            game_id = int(game_id)
        with self.get_session() as session:
            return session.query(GameRecord).filter_by(game_id=game_id).first()

    def get_games_by_date(self, game_date: date | datetime) -> list[GameRecord]:
        """Get all games on a specific date."""
        # Convert datetime to date if needed
        if isinstance(game_date, datetime):
            game_date = game_date.date()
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
        """Insert or update injury record.

        Note: player_id and team_id in injuries table store the external IDs directly,
        not FK references to players.id or teams.id.
        """
        detected_at = detected_at or datetime.utcnow()
        player_id = injury_data.get("player_id")
        team_id = injury_data.get("team_id")

        # Convert string player_id to int if numeric
        if isinstance(player_id, str) and player_id.isdigit():
            player_id = int(player_id)

        # Convert string team_id to int if numeric
        if isinstance(team_id, str) and team_id.isdigit():
            team_id = int(team_id)

        # Handle team_id resolution from team_abbr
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
            # Store the external team_id, not internal PK
            team_id = team.team_id

        if player_id is None or team_id is None:
            raise ValueError("injury_data must include player_id and team_id or team_abbr")

        payload = dict(injury_data)
        if not payload.get("injury_type"):
            payload["injury_type"] = "injury"
        payload["player_id"] = player_id
        payload["team_id"] = team_id
        payload["detected_at"] = detected_at

        # Set active flag if not present
        if "active" not in payload:
            payload["active"] = True

        # Mirror start_date to injury_date if needed
        if "start_date" in payload and "injury_date" not in payload:
            payload["injury_date"] = payload["start_date"]

        with self.get_session() as session:
            # Check for existing active injury with same type
            existing = (
                session.query(InjuryRecord)
                .filter_by(
                    player_id=player_id,
                    team_id=team_id,
                    injury_type=payload.get("injury_type"),
                    active=True,
                )
                .first()
            )

            if existing:
                # Check if any data actually changed
                # Exclude metadata fields that always change from comparison
                skip_fields = {"player_id", "team_id", "detected_at", "created_at", "updated_at"}
                changed = False
                for key, value in payload.items():
                    if key in skip_fields:
                        continue
                    if hasattr(existing, key) and getattr(existing, key) != value:
                        setattr(existing, key, value)
                        changed = True

                session.commit()
                session.refresh(existing)
                return existing, "updated" if changed else "no_change"

            record = InjuryRecord(**payload)
            session.add(record)
            session.commit()
            session.refresh(record)
            return record, "inserted"

    def get_active_injuries_by_team(self, team_abbr: str) -> list[InjuryRecord]:
        """Get all active injuries for a team by abbreviation."""
        with self.get_session() as session:
            return (
                session.query(InjuryRecord)
                .filter(InjuryRecord.team_abbr.ilike(team_abbr))
                .filter_by(active=True)
                .all()
            )

    def get_all_active_injuries(self) -> list[InjuryRecord]:
        """Get all active injuries across all teams."""
        with self.get_session() as session:
            return session.query(InjuryRecord).filter_by(active=True).all()

    def count_injuries(self, active_only: bool = False) -> int:
        """Count injuries, optionally only active ones."""
        with self.get_session() as session:
            query = session.query(InjuryRecord)
            if active_only:
                query = query.filter_by(active=True)
            return query.count()

    def resolve_missing_injuries(
        self,
        team_abbr: str,
        current_player_ids: list[int | str],
        resolved_at: datetime | None = None,
    ) -> int:
        """Mark injuries as resolved for players no longer in current list.

        Note: Injuries store external player_ids, so we compare directly.
        """
        resolved_at = resolved_at or datetime.utcnow()

        # Convert player_ids to integers for comparison
        current_ids: set[int] = set()
        for pid in current_player_ids:
            if isinstance(pid, str) and pid.isdigit():
                current_ids.add(int(pid))
            elif isinstance(pid, int):
                current_ids.add(pid)

        with self.get_session() as session:
            # Filter by team_abbr since injuries store team_abbr directly
            injuries = (
                session.query(InjuryRecord)
                .filter(InjuryRecord.team_abbr.ilike(team_abbr))
                .filter_by(active=True)
                .all()
            )

            resolved_count = 0
            for injury in injuries:
                if injury.player_id not in current_ids:
                    injury.active = False
                    injury.resolved_at = resolved_at
                    injury.end_date = resolved_at.date()
                    injury.updated_at = resolved_at
                    resolved_count += 1

            if resolved_count > 0:
                session.commit()

            return resolved_count

    # ===== Standings =====
    def upsert_standing(self, standing_data: dict) -> StandingRecord:
        """Insert or update standing by (team_id, season, date)."""
        standing_data = _normalize_standing_data(standing_data)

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
            query = session.query(StandingRecord).filter(
                (StandingRecord.date == snapshot_date)
                | (StandingRecord.snapshot_date == snapshot_date)
            )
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
                query = query.filter(
                    (StandingRecord.date == snapshot_date)
                    | (StandingRecord.snapshot_date == snapshot_date)
                )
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
                session.query(StandingRecord)
                .filter(
                    (StandingRecord.date == snapshot_date)
                    | (StandingRecord.snapshot_date == snapshot_date)
                )
                .filter_by(season=season)
                .count()
            )

    # ===== Elo Ratings =====
    def save_elo_rating(
        self, team_id: int, rating: float, season: int, game_id: int | None = None
    ) -> EloRatingRecord:
        """Save a new Elo rating for a team."""
        with self.get_session() as session:
            record = EloRatingRecord(
                team_id=team_id,
                rating=rating,
                season=season,
                game_id=game_id,
                calculated_at=datetime.utcnow(),
            )
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def get_latest_elo(self, team_id: int, season: int) -> EloRatingRecord | None:
        """Get the most recent Elo rating for a team in a season."""
        with self.get_session() as session:
            return (
                session.query(EloRatingRecord)
                .filter_by(team_id=team_id, season=season)
                .order_by(desc(EloRatingRecord.calculated_at))
                .first()
            )

    def get_team_elo_history(self, team_id: int, season: int) -> list[EloRatingRecord]:
        """Get all Elo ratings for a team in a season."""
        with self.get_session() as session:
            return (
                session.query(EloRatingRecord)
                .filter_by(team_id=team_id, season=season)
                .order_by(EloRatingRecord.calculated_at)
                .all()
            )

    # ===== Team Elo (Current Ratings) =====
    def get_current_team_elo(self, team_id: int, season: int) -> TeamEloRecord | None:
        """Get current Elo rating for a team in a season from team_elo table."""
        with self.get_session() as session:
            return (
                session.query(TeamEloRecord)
                .filter_by(team_id=team_id, season=season)
                .first()
            )

    def upsert_current_team_elo(
        self, team_id: int, season: int, elo_rating: float
    ) -> TeamEloRecord:
        """Insert or update current Elo rating in team_elo table.

        This is the primary method for updating a team's current Elo rating.
        Unlike save_elo_rating (which appends to history), this updates the
        single canonical rating for the team/season combination.
        """
        with self.get_session() as session:
            existing = (
                session.query(TeamEloRecord)
                .filter_by(team_id=team_id, season=season)
                .first()
            )

            if existing:
                existing.elo_rating = elo_rating
                existing.updated_at = datetime.utcnow()
                session.commit()
                session.refresh(existing)
                return existing

            record = TeamEloRecord(
                team_id=team_id,
                season=season,
                elo_rating=elo_rating,
            )
            session.add(record)
            session.commit()
            session.refresh(record)
            return record

    def get_all_current_team_elos(self, season: int) -> list[TeamEloRecord]:
        """Get all team Elo ratings for a season from team_elo table."""
        with self.get_session() as session:
            return (
                session.query(TeamEloRecord)
                .filter_by(season=season)
                .all()
            )

    # ===== Player Season Stats =====
    def upsert_player_season_stats(self, stats_data: dict) -> tuple[PlayerSeasonStatsRecord, str]:
        """Insert or update player season stats by (player_id, team_abbr, season)."""
        data = dict(stats_data)

        # Normalize team_abbr to lowercase
        if "team_abbr" in data:
            data["team_abbr"] = data["team_abbr"].lower()

        with self.get_session() as session:
            existing = (
                session.query(PlayerSeasonStatsRecord)
                .filter_by(
                    player_id=data["player_id"],
                    team_abbr=data["team_abbr"],
                    season=data["season"],
                )
                .first()
            )

            if existing:
                # Check if any data actually changed
                changed = False
                for key, value in data.items():
                    if hasattr(existing, key) and getattr(existing, key) != value:
                        setattr(existing, key, value)
                        changed = True

                session.commit()
                session.refresh(existing)
                return existing, "updated" if changed else "no_change"

            record = PlayerSeasonStatsRecord(**data)
            session.add(record)
            session.commit()
            session.refresh(record)
            return record, "inserted"

    def get_player_season_stats(
        self, player_id: int, season: int, team_abbr: str | None = None
    ) -> PlayerSeasonStatsRecord | None:
        """Get player season stats, optionally filtered by team."""
        with self.get_session() as session:
            query = session.query(PlayerSeasonStatsRecord).filter_by(
                player_id=player_id, season=season
            )

            if team_abbr:
                query = query.filter(PlayerSeasonStatsRecord.team_abbr.ilike(team_abbr))

            return query.first()

    def get_team_season_stats(self, team_abbr: str, season: int) -> list[PlayerSeasonStatsRecord]:
        """Get all player season stats for a team, ordered by PPG descending."""
        with self.get_session() as session:
            return (
                session.query(PlayerSeasonStatsRecord)
                .filter(PlayerSeasonStatsRecord.team_abbr.ilike(team_abbr))
                .filter_by(season=season)
                .order_by(desc(PlayerSeasonStatsRecord.ppg))
                .all()
            )

    def get_top_scorers(self, season: int, limit: int = 10) -> list[PlayerSeasonStatsRecord]:
        """Get top scorers for a season by PPG."""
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
        self, season: int | None = None, team_abbr: str | None = None
    ) -> int:
        """Count player season stats records with optional filters."""
        with self.get_session() as session:
            query = session.query(PlayerSeasonStatsRecord)

            if season is not None:
                query = query.filter_by(season=season)

            if team_abbr is not None:
                query = query.filter(PlayerSeasonStatsRecord.team_abbr.ilike(team_abbr))

            return query.count()

    # ===== Deprecated APIs =====
    def save_prediction(self, prediction_data: dict):
        raise NotImplementedError("predictions table was removed in core schema.")

    def get_predictions_by_game(self, game_id: int):
        raise NotImplementedError("predictions table was removed in core schema.")

    def get_predictions_by_date(self, prediction_date: datetime):
        raise NotImplementedError("predictions table was removed in core schema.")

    def update_prediction_outcome(self, prediction_id: int, actual_home_win: bool) -> None:
        raise NotImplementedError("predictions table was removed in core schema.")
