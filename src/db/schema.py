"""
Database schema definitions using SQLAlchemy ORM.
"""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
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
    """Player records table.

    Stores player information including biographical data and current status.
    Team assignment history is tracked separately in PlayerTeamHistory.
    """

    __tablename__ = "players"

    player_id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=True)
    position = Column(String(10))
    jersey_number = Column(Integer)
    age = Column(Integer, nullable=True)  # Player's age
    salary = Column(Integer, nullable=True)  # Player's salary (nullable per spec)
    is_injured = Column(Boolean, default=False)
    injury_status = Column(String(100))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    team_history = relationship("PlayerTeamHistory", back_populates="player")

    __table_args__ = (Index("ix_players_team_id", "team_id"),)


class PlayerTeamHistory(Base):
    """Player team assignment history table.

    Tracks team changes over time (trades, free agent signings, etc.)
    with effective_from/effective_to dates.

    Policy: KEEP HISTORY - never overwrite, always create new records.

    Rules:
    - When a player appears for team X and there is an open-ended record
      (effective_to IS NULL) for the same player+season:
        - If same team, do nothing.
        - If different team, close previous record by setting effective_to = now,
          then insert new record with effective_from = now, effective_to = NULL.
    """

    __tablename__ = "player_team_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    team_abbr = Column(String(10), nullable=False)  # Team abbreviation (e.g., "bos", "lal")
    season = Column(Integer, nullable=False)  # NBA season year (e.g., 2025)
    effective_from = Column(DateTime, nullable=False)
    effective_to = Column(DateTime, nullable=True)  # NULL means current assignment
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    player = relationship("PlayerRecord", back_populates="team_history")

    __table_args__ = (
        # Unique constraint: one open record per player per season per team
        Index(
            "ix_player_team_history_lookup",
            "player_id",
            "season",
            "team_abbr",
            "effective_from",
            unique=True,
        ),
        Index("ix_player_team_history_player", "player_id"),
        Index("ix_player_team_history_team", "team_abbr"),
        Index("ix_player_team_history_season", "season"),
        # Index for finding current assignments (effective_to IS NULL)
        Index("ix_player_team_history_current", "player_id", "season", "effective_to"),
    )


class InjuryRecord(Base):
    """Injury records table.

    Event-based schema for tracking player injuries.

    Policy:
    - Each injury is a distinct event with detected_at timestamp
    - Active injuries have active=True and resolved_at=NULL
    - When a player is no longer in the injuries response, mark active=False
      and set resolved_at to the detection time
    - Status is normalized: "Out", "Suspended" → "Sidelined"; "Questionable", "GTD" → "GTD"
    """

    __tablename__ = "injuries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    player_id = Column(Integer, nullable=False)
    player_name = Column(String(100), nullable=False)  # Denormalized for convenience
    team_abbr = Column(String(10), nullable=False)
    status = Column(String(20), nullable=False)  # "Sidelined" or "GTD"
    description = Column(String(255), nullable=True)  # Injury description
    injury_date = Column(DateTime, nullable=True)  # When injury occurred (if available)
    active = Column(Boolean, nullable=False, default=True)  # Currently injured
    detected_at = Column(DateTime, nullable=False)  # When we first saw this injury
    resolved_at = Column(DateTime, nullable=True)  # When player was no longer injured
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        # Index for finding active injuries by team
        Index("ix_injuries_team_active", "team_abbr", "active"),
        # Index for finding active injuries by player
        Index("ix_injuries_player_active", "player_id", "active"),
        # Index for finding injuries by date
        Index("ix_injuries_detected_at", "detected_at"),
    )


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


class StandingRecord(Base):
    """Team standings table.

    Stores daily snapshots of team standings including:
    - Overall and conference rankings
    - Win/loss records (total, home, away)
    - Conference and division info
    - Form indicators (last_10, streak)
    """

    __tablename__ = "standings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    team_id = Column(Integer, ForeignKey("teams.team_id"), nullable=False)
    season = Column(Integer, nullable=False)
    snapshot_date = Column(DateTime, nullable=False)

    # Rankings
    rank_overall = Column(Integer)  # League-wide rank (1-30)
    rank_conference = Column(Integer)  # Conference rank (1-15)

    # Conference and Division
    conference = Column(String(10), nullable=False)  # "East" or "West"
    division = Column(String(50), nullable=False)  # e.g., "Atlantic", "Pacific"

    # Win/Loss records
    wins = Column(Integer, nullable=False, default=0)
    losses = Column(Integer, nullable=False, default=0)
    win_pct = Column(Float)  # Calculated win percentage
    games_behind = Column(Float)  # Games behind conference leader

    # Home/Away records
    home_wins = Column(Integer, default=0)
    home_losses = Column(Integer, default=0)
    away_wins = Column(Integer, default=0)
    away_losses = Column(Integer, default=0)

    # Form indicators
    last_10_wins = Column(Integer, default=0)  # Wins in last 10 games
    last_10_losses = Column(Integer, default=0)  # Losses in last 10 games
    streak_type = Column(String(1))  # "W" for win streak, "L" for loss streak
    streak_length = Column(Integer, default=0)  # Length of current streak

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        # Unique constraint: one record per team per season per date
        Index(
            "ix_standings_team_season_date",
            "team_id",
            "season",
            "snapshot_date",
            unique=True,
        ),
        Index("ix_standings_season", "season"),
        Index("ix_standings_conference", "conference"),
        Index("ix_standings_snapshot_date", "snapshot_date"),
    )


class PlayerSeasonStatsRecord(Base):
    """Player season statistics table.

    Stores cumulative season stats for each player including:
    - Game stats: PPG, APG, RPG, MPG
    - Shooting stats: FG%, 3P%
    """

    __tablename__ = "player_season_stats"

    id = Column(Integer, primary_key=True, autoincrement=True)
    player_id = Column(Integer, ForeignKey("players.player_id"), nullable=False)
    player_name = Column(String(100), nullable=False)  # Denormalized for convenience
    team_id = Column(Integer, nullable=True)  # Team at time of stats
    team_abbr = Column(String(10), nullable=False)  # Team abbreviation
    season = Column(Integer, nullable=False)

    # Game stats (per game averages)
    ppg = Column(Float, nullable=True)  # Points Per Game
    apg = Column(Float, nullable=True)  # Assists Per Game
    rpg = Column(Float, nullable=True)  # Rebounds Per Game
    mpg = Column(Float, nullable=True)  # Minutes Per Game
    games_played = Column(Integer, nullable=True)  # Number of games played

    # Shooting stats (percentages)
    fg_pct = Column(Float, nullable=True)  # Field Goal Percentage
    three_p_pct = Column(Float, nullable=True)  # 3-Point Percentage

    # Additional useful stats
    spg = Column(Float, nullable=True)  # Steals Per Game
    bpg = Column(Float, nullable=True)  # Blocks Per Game
    topg = Column(Float, nullable=True)  # Turnovers Per Game
    ft_pct = Column(Float, nullable=True)  # Free Throw Percentage

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        # Unique constraint: one record per player per team per season
        Index(
            "ix_player_season_stats_unique",
            "player_id",
            "team_abbr",
            "season",
            unique=True,
        ),
        Index("ix_player_season_stats_player_id", "player_id"),  # For player lookups
        Index("ix_player_season_stats_team", "team_abbr"),
        Index("ix_player_season_stats_season", "season"),
        Index("ix_player_season_stats_ppg", "ppg"),  # For sorting by points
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
