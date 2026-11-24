"""Database repository pattern for data access."""

import logging
import os
from datetime import UTC, date, datetime, timedelta

from dotenv import load_dotenv
from sqlalchemy import create_engine, desc, func
from sqlalchemy.orm import Session, sessionmaker

from src.teams import get_team_name, resolve_team_abbr

from .schema import (
    Base,
    EloRatingRecord,
    GameRecord,
    InjuryRecord,
    PlayerRecord,
    PlayerSeasonStatsRecord,
    PlayerStatRecord,
    PredictionRecord,
    ProtoLineRecord,
    ProtoOddsSnapshotRecord,
    RosterHistoryRecord,
    StandingRecord,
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

    def get_or_create_team(
        self,
        abbr: str | None = None,
        name: str | None = None,
        api_id: str | int | None = None,
    ) -> TeamRecord:
        """Return the single team row for a team, creating it if needed.

        All ingestion paths must create teams through this method so that one
        NBA team never ends up with more than one row. NBA teams are keyed by
        their canonical StatPal abbreviation (see ``src.teams.resolve_team_abbr``),
        whichever of abbreviation, alias or full name the caller has. Teams that
        are not one of the 30 NBA teams are keyed by ``api_id``, else by name.

        Args:
            abbr: Team abbreviation or alias (e.g. "ny", "NYK")
            name: Full team name (e.g. "New York Knicks")
            api_id: Team ID from the API, used only for non-NBA teams

        Raises:
            ValueError: If no identifier is given
        """
        canonical = resolve_team_abbr(abbr) or resolve_team_abbr(name)

        if canonical:
            team = self.get_team(canonical)
            if team:
                return team
            # Rows written before canonical keys existed (e.g. abbreviation "NYK")
            for existing in self.get_all_teams():
                if canonical in (
                    resolve_team_abbr(existing.abbreviation),
                    resolve_team_abbr(existing.name),
                ):
                    return existing
            return self.upsert_team(
                {
                    "team_id": canonical,
                    "name": get_team_name(canonical),
                    "abbreviation": canonical.upper(),
                }
            )

        label = (name or abbr or "").strip()
        if api_id is not None and str(api_id).strip():
            team_id = str(api_id)
        elif label:
            team_id = "-".join(label.lower().split())
        else:
            raise ValueError("get_or_create_team requires abbr, name or api_id")

        team = self.get_team(team_id)
        if team:
            return team
        logger.warning(f"Unknown team (not one of the 30 NBA teams): {label or team_id}")
        return self.upsert_team(
            {
                "team_id": team_id,
                "name": label or team_id,
                "abbreviation": abbr.strip().upper() if abbr and abbr.strip() else None,
            }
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
        team = self.get_or_create_team(abbr=team_abbr)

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

    def get_team_games(
        self, team_id: int, season: int | None = None, before_date: date | datetime | None = None
    ) -> list[GameRecord]:
        """Get all games for a team, optionally filtered by season."""
        with self.get_session() as session:
            query = session.query(GameRecord).filter(
                (GameRecord.home_team_id == team_id) | (GameRecord.away_team_id == team_id)
            )

            if season:
                query = query.filter_by(season=season)

            if before_date is not None:
                cutoff = before_date.date() if isinstance(before_date, datetime) else before_date
                query = query.filter(GameRecord.date < cutoff)
            return query.order_by(GameRecord.date, GameRecord.game_id).all()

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
            team = self.get_or_create_team(abbr=injury_data["team_abbr"])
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

    # ===== Validation Helper Methods =====
    def count_games_by_date(self, game_date: date) -> int:
        """Count games on a specific date."""
        with self.get_session() as session:
            return session.query(GameRecord).filter_by(date=game_date).count()

    def find_duplicate_game_ids(
        self, date_range: tuple[date, date] | None = None
    ) -> list[tuple[int, int]]:
        """
        Find duplicate game_ids in the database.

        Args:
            date_range: Optional (start_date, end_date) tuple to limit search

        Returns:
            List of (game_id, count) tuples for game_ids appearing more than once
        """
        from sqlalchemy import func

        with self.get_session() as session:
            query = (
                session.query(
                    GameRecord.game_id,
                    func.count(GameRecord.game_id).label("count"),
                )
                .group_by(GameRecord.game_id)
                .having(func.count(GameRecord.game_id) > 1)
            )

            if date_range:
                start_date, end_date = date_range
                query = query.filter(GameRecord.date.between(start_date, end_date))

            return [(row.game_id, row.count) for row in query.all()]

    def find_incomplete_games(
        self, date_range: tuple[date, date] | None = None
    ) -> list[GameRecord]:
        """
        Find finished games with missing scores.

        Args:
            date_range: Optional (start_date, end_date) tuple to limit search

        Returns:
            List of GameRecord objects with incomplete score data
        """
        from sqlalchemy import or_

        completed_statuses = ("Finished", "After Over Time")

        with self.get_session() as session:
            query = session.query(GameRecord).filter(
                GameRecord.status.in_(completed_statuses),
                or_(
                    GameRecord.home_score.is_(None),
                    GameRecord.away_score.is_(None),
                ),
            )

            if date_range:
                start_date, end_date = date_range
                query = query.filter(GameRecord.date.between(start_date, end_date))

            return query.all()

    def get_games_date_range_summary(self, start_date: date, end_date: date) -> dict[date, int]:
        """
        Get count of games for each date in range.

        Args:
            start_date: Start of date range
            end_date: End of date range

        Returns:
            Dict mapping date to game count
        """
        from sqlalchemy import func

        with self.get_session() as session:
            results = (
                session.query(
                    GameRecord.date,
                    func.count(GameRecord.id).label("count"),
                )
                .filter(GameRecord.date.between(start_date, end_date))
                .group_by(GameRecord.date)
                .all()
            )

            return {row.date: row.count for row in results}

    # ===== Predictions =====
    def get_season_games(self, season: int, before_date: date) -> list[GameRecord]:
        with self.get_session() as session:
            return (
                session.query(GameRecord)
                .filter(GameRecord.season == season, GameRecord.date < before_date)
                .order_by(GameRecord.date, GameRecord.game_id)
                .all()
            )

    def save_prediction(self, prediction_data: dict) -> PredictionRecord:
        data = dict(prediction_data)
        with self.get_session() as session:
            if not session.query(GameRecord).filter_by(game_id=data["game_id"]).first():
                raise ValueError("Cannot save prediction for an unknown game")
            record = (
                session.query(PredictionRecord)
                .filter_by(game_id=data["game_id"], model_type=data["model_type"])
                .first()
            )
            if record is None:
                record = PredictionRecord(**data)
                session.add(record)
            else:
                for key, value in data.items():
                    setattr(record, key, value)
            session.commit()
            session.refresh(record)
            return record

    def get_predictions_by_game(self, game_id: int) -> list[PredictionRecord]:
        with self.get_session() as session:
            return session.query(PredictionRecord).filter_by(game_id=game_id).all()

    def get_collection_status(self, day: date) -> dict:
        """Last stored row updates (UTC) and odds coverage for the selected game date."""
        with self.get_session() as session:
            last_game, schedule_end = session.query(
                func.max(GameRecord.updated_at), func.max(GameRecord.date)
            ).one()
            last_odds, last_tipoff = session.query(
                func.max(ProtoLineRecord.updated_at), func.max(ProtoLineRecord.tipoff_utc)
            ).one()
            priced_games = (
                session.query(ProtoLineRecord.game_id)
                .join(GameRecord, GameRecord.game_id == ProtoLineRecord.game_id)
                .filter(GameRecord.date == day)
                .distinct()
                .count()
            )
            return dict(
                last_game=last_game,
                schedule_end=schedule_end,
                last_odds=last_odds,
                last_tipoff=last_tipoff,
                priced_games=priced_games,
            )

    def get_predictions_by_date(self, prediction_date: date | datetime) -> list[PredictionRecord]:
        day = prediction_date.date() if isinstance(prediction_date, datetime) else prediction_date
        with self.get_session() as session:
            return (
                session.query(PredictionRecord)
                .join(GameRecord, GameRecord.game_id == PredictionRecord.game_id)
                .filter(GameRecord.date == day)
                .order_by(PredictionRecord.game_id)
                .all()
            )

    def update_prediction_outcome(self, prediction_id: int, actual_home_win: bool) -> None:
        with self.get_session() as session:
            record = session.get(PredictionRecord, prediction_id)
            if record is None:
                raise ValueError(f"Unknown prediction: {prediction_id}")
            record.actual_home_win = actual_home_win
            session.commit()

    # ===== Betman Proto odds =====
    def find_game_by_teams(
        self, game_date: date, home_team_id: int, away_team_id: int
    ) -> GameRecord | None:
        """Game played on this date (US Eastern, as stored) with exactly this home and away team."""
        with self.get_session() as session:
            return (
                session.query(GameRecord)
                .filter_by(date=game_date, home_team_id=home_team_id, away_team_id=away_team_id)
                .order_by(GameRecord.game_id)
                .first()
            )

    def upsert_proto_line(self, data: dict) -> ProtoLineRecord:
        """Insert or update a Proto line, keyed by round (gm_ts) and match number."""
        with self.get_session() as session:
            record = (
                session.query(ProtoLineRecord)
                .filter_by(gm_ts=data["gm_ts"], match_seq=data["match_seq"])
                .first()
            )
            if record is None:
                record = ProtoLineRecord(**data)
                session.add(record)
            else:
                for key, value in data.items():
                    setattr(record, key, value)
            session.commit()
            session.refresh(record)
            return record

    def add_proto_snapshot(
        self,
        proto_line_id: int,
        observed_at: datetime,
        home_odds: float,
        away_odds: float,
        source: str,
    ) -> bool:
        """Record the odds of a line at one moment. Returns False if already recorded."""
        with self.get_session() as session:
            exists = (
                session.query(ProtoOddsSnapshotRecord.id)
                .filter_by(proto_line_id=proto_line_id, observed_at=observed_at, source=source)
                .first()
            )
            if exists:
                return False
            session.add(
                ProtoOddsSnapshotRecord(
                    proto_line_id=proto_line_id,
                    observed_at=observed_at,
                    home_odds=home_odds,
                    away_odds=away_odds,
                    source=source,
                )
            )
            session.commit()
            return True

    def get_proto_lines(self, gm_ts: int | None = None) -> list[ProtoLineRecord]:
        """Proto lines of one round, or of every round, ordered by round and match number."""
        with self.get_session() as session:
            query = session.query(ProtoLineRecord)
            if gm_ts is not None:
                query = query.filter_by(gm_ts=gm_ts)
            return query.order_by(ProtoLineRecord.gm_ts, ProtoLineRecord.match_seq).all()

    def get_proto_snapshots(self, proto_line_id: int) -> list[ProtoOddsSnapshotRecord]:
        """Odds history of one line, oldest first."""
        with self.get_session() as session:
            return (
                session.query(ProtoOddsSnapshotRecord)
                .filter_by(proto_line_id=proto_line_id)
                .order_by(ProtoOddsSnapshotRecord.observed_at, ProtoOddsSnapshotRecord.id)
                .all()
            )

    def get_proto_snapshots_by_line(self) -> dict[int, list[ProtoOddsSnapshotRecord]]:
        """Odds history of every line, keyed by line id, oldest first."""
        history: dict[int, list[ProtoOddsSnapshotRecord]] = {}
        with self.get_session() as session:
            query = session.query(ProtoOddsSnapshotRecord).order_by(
                ProtoOddsSnapshotRecord.observed_at, ProtoOddsSnapshotRecord.id
            )
            for snapshot in query:
                history.setdefault(snapshot.proto_line_id, []).append(snapshot)
        return history

    def get_proto_line_seasons(self) -> list[int]:
        """Seasons that have at least one Proto line linked to a game."""
        with self.get_session() as session:
            rows = (
                session.query(GameRecord.season)
                .join(ProtoLineRecord, ProtoLineRecord.game_id == GameRecord.game_id)
                .distinct()
            )
            return sorted(row[0] for row in rows)

    def get_unsettled_proto_rounds(
        self, now: datetime, max_age: timedelta | None = None
    ) -> list[int]:
        """Rounds that have a line whose game has started but has no result yet.

        Args:
            now: Current time
            max_age: Ignore lines whose game started longer ago than this (a game
                that never gets a result, e.g. a postponement, would otherwise
                keep its round unsettled for ever)
        """
        cutoff = now.astimezone(UTC).replace(tzinfo=None) if now.tzinfo else now
        with self.get_session() as session:
            query = session.query(ProtoLineRecord.gm_ts).filter(
                ProtoLineRecord.result.is_(None), ProtoLineRecord.tipoff_utc < cutoff
            )
            if max_age is not None:
                query = query.filter(ProtoLineRecord.tipoff_utc >= cutoff - max_age)
            rows = query.distinct().order_by(ProtoLineRecord.gm_ts).all()
            return [row[0] for row in rows]

    def void_proto_line(self, gm_ts: int, match_seq: int) -> bool:
        """Mark a stored line as void. Returns True if a line was changed."""
        with self.get_session() as session:
            record = (
                session.query(ProtoLineRecord).filter_by(gm_ts=gm_ts, match_seq=match_seq).first()
            )
            if record is None or record.result == "void":
                return False
            record.result = "void"
            session.commit()
            return True

    def void_missing_proto_lines(self, gm_ts: int, keep_seqs: set[int]) -> int:
        """Mark as void every unsettled line of a round that is not in keep_seqs."""
        with self.get_session() as session:
            records = (
                session.query(ProtoLineRecord)
                .filter(ProtoLineRecord.gm_ts == gm_ts, ProtoLineRecord.result.is_(None))
                .all()
            )
            missing = [record for record in records if record.match_seq not in keep_seqs]
            for record in missing:
                record.result = "void"
            session.commit()
            return len(missing)
