"""
Database schema definitions using SQLAlchemy ORM.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship

Base = declarative_base()


class TeamRecord(Base):
    """Team records table."""

    __tablename__ = "teams"

    team_id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    abbreviation = Column(String(10), nullable=False)
    city = Column(String(100))
    conference = Column(String(20))
    division = Column(String(50))
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    home_games = relationship(
        "GameRecord", foreign_keys="GameRecord.home_team_id", back_populates="home_team"
    )
    away_games = relationship(
        "GameRecord", foreign_keys="GameRecord.away_team_id", back_populates="away_team"
    )
    elo_ratings = relationship("EloRating", back_populates="team")


class PlayerRecord(Base):
    """Player records table."""

    __tablename__ = "players"

    player_id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=True)
    position = Column(String(10))
    jersey_number = Column(Integer)
    is_injured = Column(Boolean, default=False)
    injury_status = Column(String(100))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (Index("ix_players_team_id", "team_id"),)


class GameRecord(Base):
    """Game records table."""

    __tablename__ = "games"

    game_id = Column(Integer, primary_key=True)
    home_team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=False)
    away_team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=False)
    game_date = Column(DateTime, nullable=False)
    season = Column(Integer, nullable=False)
    home_team_score = Column(Integer)
    away_team_score = Column(Integer)
    status = Column(String(50))  # "Finished", "After Over Time", "Not Started", etc.
    is_completed = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    home_team = relationship("TeamRecord", foreign_keys=[home_team_id], back_populates="home_games")
    away_team = relationship("TeamRecord", foreign_keys=[away_team_id], back_populates="away_games")
    predictions = relationship("Prediction", back_populates="game")

    __table_args__ = (
        Index("ix_games_date", "game_date"),
        Index("ix_games_season", "season"),
        Index("ix_games_home_team", "home_team_id"),
        Index("ix_games_away_team", "away_team_id"),
    )


class EloRating(Base):
    """Elo rating history table."""

    __tablename__ = "elo_ratings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=False)
    rating = Column(Float, nullable=False)
    season = Column(Integer, nullable=False)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    team = relationship("TeamRecord", back_populates="elo_ratings")

    __table_args__ = (
        Index("ix_elo_team_season", "team_id", "season"),
        Index("ix_elo_updated", "updated_at"),
    )


class Prediction(Base):
    """Prediction records table."""

    __tablename__ = "predictions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    game_id = Column(Integer, ForeignKey("games.game_id"), nullable=False)
    home_win_prob_elo = Column(Float)  # P0 from Elo
    home_win_prob_ml = Column(Float)  # Final probability with ML correction
    home_team_elo = Column(Float)
    away_team_elo = Column(Float)

    # Feature values used
    injury_impact_home = Column(Float)
    injury_impact_away = Column(Float)
    roster_power_diff = Column(Float)
    h2h_advantage = Column(Float)
    rest_advantage = Column(Float)
    is_back_to_back_home = Column(Boolean)
    is_back_to_back_away = Column(Boolean)

    # Model metadata
    model_type = Column(String(50))  # 'logistic', 'lightgbm', 'xgboost'
    prediction_date = Column(DateTime, default=datetime.utcnow)

    # Actual outcome (filled after game)
    actual_home_win = Column(Boolean, nullable=True)

    # Relationships
    game = relationship("GameRecord", back_populates="predictions")

    __table_args__ = (
        Index("ix_predictions_game", "game_id"),
        Index("ix_predictions_date", "prediction_date"),
    )
