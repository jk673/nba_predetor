"""
Database schema definitions using SQLAlchemy ORM.
"""

from datetime import datetime

from sqlalchemy import (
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
from sqlalchemy.orm import relationship

Base = declarative_base()


class TeamRecord(Base):
    """Teams table."""

    __tablename__ = "teams"

    id = Column(Integer, primary_key=True)
    team_id = Column(String(50), nullable=False, unique=True)
    name = Column(String(100), nullable=False)
    abbreviation = Column(String(10))
    conference = Column(String(20))
    division = Column(String(50))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    home_games = relationship("GameRecord", foreign_keys="GameRecord.home_team_id")
    away_games = relationship("GameRecord", foreign_keys="GameRecord.away_team_id")
    players = relationship("PlayerRecord", back_populates="team")

    __table_args__ = (Index("ix_teams_team_id", "team_id"),)


class PlayerRecord(Base):
    """Players table."""

    __tablename__ = "players"

    id = Column(Integer, primary_key=True)
    player_id = Column(String(50), nullable=False, unique=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    name = Column(String(100), nullable=False)
    position = Column(String(20))
    jersey_number = Column(String(10))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    team = relationship("TeamRecord", back_populates="players")
    stats = relationship("PlayerStatRecord", back_populates="player")
    injuries = relationship("InjuryRecord", back_populates="player")

    __table_args__ = (
        Index("ix_players_player_id", "player_id"),
        Index("ix_players_team_id", "team_id"),
    )


class GameRecord(Base):
    """Games table."""

    __tablename__ = "games"

    id = Column(Integer, primary_key=True)
    game_id = Column(String(50), nullable=False, unique=True)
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
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    injury_type = Column(String(50), nullable=False)
    description = Column(String(255))
    status = Column(String(50))
    start_date = Column(Date)
    expected_return_date = Column(Date)
    end_date = Column(Date)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    player = relationship("PlayerRecord", back_populates="injuries")
    team = relationship("TeamRecord")

    __table_args__ = (
        Index("ix_injuries_player_id", "player_id"),
        Index("ix_injuries_team_id", "team_id"),
        Index("ix_injuries_start_date", "start_date"),
    )


class StandingRecord(Base):
    """Standings table."""

    __tablename__ = "standings"

    id = Column(Integer, primary_key=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=False)
    season = Column(Integer, nullable=False)
    date = Column(Date, nullable=False)
    wins = Column(Integer, default=0)
    losses = Column(Integer, default=0)
    win_pct = Column(Float)
    games_behind = Column(Float)
    home_record = Column(String(20))
    away_record = Column(String(20))
    conference_record = Column(String(20))
    division_record = Column(String(20))
    streak = Column(String(20))
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("team_id", "season", "date", name="uq_standings_team_season_date"),
        Index("ix_standings_team_season_date", "team_id", "season", "date", unique=True),
        Index("ix_standings_team_id", "team_id"),
        Index("ix_standings_date", "date"),
    )
