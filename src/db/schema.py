"""
Database schema definitions using SQLAlchemy ORM.

Includes core NBA schema per NBA11-13 prompt with legacy compatibility.
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import relationship

Base = declarative_base()


class TeamRecord(Base):
    """Teams table.

    Note: team_id is stored as TEXT to support both numeric API IDs
    and string abbreviations consistently.
    """

    __tablename__ = "teams"

    id = Column(Integer, primary_key=True)
    team_id = Column(String(50), nullable=False, unique=True)
    name = Column(String(100), nullable=False)
    abbreviation = Column(String(10))
    city = Column(String(100))
    conference = Column(String(20))
    division = Column(String(50))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    home_games = relationship("GameRecord", foreign_keys="GameRecord.home_team_id")
    away_games = relationship("GameRecord", foreign_keys="GameRecord.away_team_id")
    players = relationship("PlayerRecord", back_populates="team")

    __table_args__ = (Index("ix_teams_team_id", "team_id"),)


class PlayerRecord(Base):
    """Players table.

    Note: player_id is stored as TEXT to support both numeric API IDs
    and string identifiers consistently.
    """

    __tablename__ = "players"

    id = Column(Integer, primary_key=True)
    player_id = Column(String(50), nullable=False, unique=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    name = Column(String(100), nullable=False)
    position = Column(String(20))
    jersey_number = Column(String(10))
    age = Column(Integer)
    salary = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    team = relationship("TeamRecord", back_populates="players")
    stats = relationship("PlayerStatRecord", back_populates="player")
    roster_history = relationship("RosterHistoryRecord", back_populates="player")

    __table_args__ = (
        Index("ix_players_player_id", "player_id"),
        Index("ix_players_team_id", "team_id"),
    )


class GameRecord(Base):
    """Games table."""

    __tablename__ = "games"

    id = Column(Integer, primary_key=True)
    game_id = Column(Integer, nullable=False, unique=True)
    date = Column(Date, nullable=False)
    season = Column(Integer, nullable=False)
    home_team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    away_team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    home_score = Column(Integer)
    away_score = Column(Integer)
    status = Column(String(50))
    venue = Column(String(100))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    home_team = relationship("TeamRecord", foreign_keys=[home_team_id])
    away_team = relationship("TeamRecord", foreign_keys=[away_team_id])
    player_stats = relationship("PlayerStatRecord", back_populates="game")

    # Legacy property aliases for backward compatibility
    @hybrid_property
    def game_date(self):
        """Legacy alias for date field."""
        return self.date

    @hybrid_property
    def home_team_score(self):
        """Legacy alias for home_score field."""
        return self.home_score

    @hybrid_property
    def away_team_score(self):
        """Legacy alias for away_score field."""
        return self.away_score

    @hybrid_property
    def is_completed(self):
        """Legacy computed property - returns True if status indicates game is finished."""
        if self.status is None:
            return False
        status_lower = self.status.lower()
        return status_lower in ("finished", "ft", "final", "after over time", "aot", "completed")

    __table_args__ = (
        Index("ix_games_game_id", "game_id"),
        Index("ix_games_date", "date"),
        Index("ix_games_season_date", "season", "date"),
        Index("ix_games_home_team", "home_team_id"),
        Index("ix_games_away_team", "away_team_id"),
    )


class PlayerStatRecord(Base):
    """Per-game player statistics table."""

    __tablename__ = "player_stats"

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"), nullable=False)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    minutes_played = Column(Float)
    points = Column(Integer)
    rebounds = Column(Integer)
    assists = Column(Integer)
    steals = Column(Integer)
    blocks = Column(Integer)
    turnovers = Column(Integer)
    fouls = Column(Integer)
    fg_made = Column(Integer)
    fg_attempted = Column(Integer)
    three_pt_made = Column(Integer)
    three_pt_attempted = Column(Integer)
    ft_made = Column(Integer)
    ft_attempted = Column(Integer)
    plus_minus = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)

    player = relationship("PlayerRecord", back_populates="stats")
    game = relationship("GameRecord", back_populates="player_stats")
    team = relationship("TeamRecord")

    __table_args__ = (
        UniqueConstraint("player_id", "game_id", name="uq_player_stats_player_game"),
        Index("ix_player_stats_player_id", "player_id"),
        Index("ix_player_stats_game_id", "game_id"),
        Index("ix_player_stats_team_id", "team_id"),
        Index("ix_player_stats_player_game", "player_id", "game_id"),
    )


class InjuryRecord(Base):
    """Injuries table."""

    __tablename__ = "injuries"

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, nullable=False)  # External player_id, not FK
    team_id = Column(Integer, nullable=False)  # External team_id, not FK
    player_name = Column(String(100))
    team_abbr = Column(String(10))
    injury_type = Column(String(50), nullable=False)
    description = Column(String(255))
    status = Column(String(50))
    start_date = Column(Date)
    expected_return_date = Column(Date)
    end_date = Column(Date)
    injury_date = Column(DateTime)  # Stored as DateTime to match test expectations
    detected_at = Column(DateTime)
    active = Column(Boolean, default=True)
    resolved_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Note: No FK relationships - player_id and team_id store external IDs

    __table_args__ = (
        Index("ix_injuries_player_id", "player_id"),
        Index("ix_injuries_team_id", "team_id"),
        Index("ix_injuries_start_date", "start_date"),
        Index("ix_injuries_active", "active"),
        Index("ix_injuries_team_abbr", "team_abbr"),
    )


class StandingRecord(Base):
    """Standings table."""

    __tablename__ = "standings"

    id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    season = Column(Integer, nullable=False)
    date = Column(Date, nullable=False)
    snapshot_date = Column(Date)
    wins = Column(Integer, default=0)
    losses = Column(Integer, default=0)
    win_pct = Column(Float)
    games_behind = Column(Float)
    home_record = Column(String(20))
    away_record = Column(String(20))
    home_wins = Column(Integer, default=0)
    home_losses = Column(Integer, default=0)
    away_wins = Column(Integer, default=0)
    away_losses = Column(Integer, default=0)
    conference_record = Column(String(20))
    division_record = Column(String(20))
    conference = Column(String(20))
    division = Column(String(50))
    rank_overall = Column(Integer)
    rank_conference = Column(Integer)
    streak = Column(String(20))
    streak_type = Column(String(5))
    streak_length = Column(Integer, default=0)
    last_10_wins = Column(Integer, default=0)
    last_10_losses = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("team_id", "season", "date", name="uq_standings_team_season_date"),
        Index("ix_standings_team_season_date", "team_id", "season", "date", unique=True),
        Index(
            "ix_standings_team_season_snapshot", "team_id", "season", "snapshot_date", unique=True
        ),
        Index("ix_standings_team_id", "team_id"),
        Index("ix_standings_date", "date"),
        Index("ix_standings_snapshot_date", "snapshot_date"),
    )


class EloRatingRecord(Base):
    """Elo ratings table (legacy compatibility)."""

    __tablename__ = "elo_ratings"

    id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    rating = Column(Float, nullable=False)
    season = Column(Integer, nullable=False)
    game_id = Column(Integer, ForeignKey("games.id"))
    calculated_at = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)

    team = relationship("TeamRecord")
    game = relationship("GameRecord")

    __table_args__ = (
        Index("ix_elo_ratings_team_id", "team_id"),
        Index("ix_elo_ratings_season", "season"),
        Index("ix_elo_ratings_team_season", "team_id", "season"),
    )


class PlayerSeasonStatsRecord(Base):
    """Player season stats table (legacy compatibility)."""

    __tablename__ = "player_season_stats"

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, nullable=False)
    player_name = Column(String(100))
    team_abbr = Column(String(10), nullable=False)
    season = Column(Integer, nullable=False)
    ppg = Column(Float)
    apg = Column(Float)
    rpg = Column(Float)
    mpg = Column(Float)
    games_played = Column(Integer)
    fg_pct = Column(Float)
    three_p_pct = Column(Float)
    ft_pct = Column(Float)
    spg = Column(Float)
    bpg = Column(Float)
    topg = Column(Float)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint(
            "player_id", "team_abbr", "season", name="uq_player_season_stats_player_team_season"
        ),
        Index("ix_player_season_stats_player_id", "player_id"),
        Index("ix_player_season_stats_team_abbr", "team_abbr"),
        Index("ix_player_season_stats_season", "season"),
        Index(
            "ix_player_season_stats_player_team_season",
            "player_id",
            "team_abbr",
            "season",
            unique=True,
        ),
    )


class RosterHistoryRecord(Base):
    """Roster history table (legacy compatibility)."""

    __tablename__ = "roster_history"

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    team_abbr = Column(String(10), nullable=False)
    season = Column(Integer, nullable=False)
    effective_from = Column(DateTime, nullable=False)
    effective_to = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)

    player = relationship("PlayerRecord", back_populates="roster_history")
    team = relationship("TeamRecord")

    __table_args__ = (
        Index("ix_roster_history_player_id", "player_id"),
        Index("ix_roster_history_team_id", "team_id"),
        Index("ix_roster_history_season", "season"),
        Index("ix_roster_history_player_season", "player_id", "season"),
    )


class PredictionRecord(Base):
    """Latest baseline prediction per external game ID and model version."""

    __tablename__ = "predictions"

    id = Column(Integer, primary_key=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    model_type = Column(String(50), nullable=False)
    home_win_prob_elo = Column(Float, nullable=False)
    home_win_prob_ml = Column(Float, nullable=False)
    home_team_elo = Column(Float, nullable=False)
    away_team_elo = Column(Float, nullable=False)
    features = Column(JSON, nullable=False, default=dict)
    actual_home_win = Column(Boolean)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("game_id", "model_type", name="uq_predictions_game_model"),
        CheckConstraint("home_win_prob_elo >= 0 AND home_win_prob_elo <= 1"),
        CheckConstraint("home_win_prob_ml >= 0 AND home_win_prob_ml <= 1"),
    )


class ProtoLineRecord(Base):
    """One NBA win/loss line of a Betman Proto round (latest known state).

    Datetimes are naive UTC. ``game_id`` links to ``games.game_id`` and is NULL
    until the matching game is stored. See docs/data_sources/betman.md.
    """

    __tablename__ = "proto_lines"

    id = Column(Integer, primary_key=True)
    gm_ts = Column(Integer, nullable=False)
    match_seq = Column(Integer, nullable=False)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=True)
    tipoff_utc = Column(DateTime, nullable=False)
    sale_end_utc = Column(DateTime, nullable=False)
    home_team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    away_team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    home_odds = Column(Float, nullable=False)
    away_odds = Column(Float, nullable=False)
    single_allowed = Column(Boolean, nullable=False, default=False)
    result = Column(String(10))
    home_score = Column(Integer)
    away_score = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("gm_ts", "match_seq", name="uq_proto_lines_round_match"),
        Index("ix_proto_lines_game_id", "game_id"),
        Index("ix_proto_lines_tipoff", "tipoff_utc"),
    )


class ProtoOddsSnapshotRecord(Base):
    """Odds of a Proto line at one moment (naive UTC).

    source: "opening" (odds when the round went on sale), "change_notice"
    (a change Betman announced) or "poll" (odds seen by our own collection).
    """

    __tablename__ = "proto_odds_snapshots"

    id = Column(Integer, primary_key=True)
    proto_line_id = Column(Integer, ForeignKey("proto_lines.id"), nullable=False)
    observed_at = Column(DateTime, nullable=False)
    home_odds = Column(Float, nullable=False)
    away_odds = Column(Float, nullable=False)
    source = Column(String(20), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "proto_line_id", "observed_at", "source", name="uq_proto_snapshots_line_time_source"
        ),
    )
