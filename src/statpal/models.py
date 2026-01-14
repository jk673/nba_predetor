"""
StatPal API data models using Pydantic.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class Team(BaseModel):
    """NBA Team model."""

    team_id: int
    name: str
    abbreviation: str
    city: str
    conference: Optional[str] = None
    division: Optional[str] = None


class Player(BaseModel):
    """NBA Player model."""

    player_id: int
    name: str
    team_id: Optional[int] = None
    position: Optional[str] = None
    jersey_number: Optional[int] = None
    is_injured: bool = False
    injury_status: Optional[str] = None


class PlayerStats(BaseModel):
    """Player statistics model."""

    player_id: int
    game_id: int
    points: float = 0.0
    rebounds: float = 0.0
    assists: float = 0.0
    steals: float = 0.0
    blocks: float = 0.0
    turnovers: float = 0.0
    minutes_played: float = 0.0
    field_goals_made: int = 0
    field_goals_attempted: int = 0
    three_pointers_made: int = 0
    three_pointers_attempted: int = 0
    free_throws_made: int = 0
    free_throws_attempted: int = 0


class Game(BaseModel):
    """NBA Game model."""

    game_id: int
    home_team_id: int
    away_team_id: int
    game_date: datetime
    season: int
    home_team_score: Optional[int] = None
    away_team_score: Optional[int] = None
    status: Optional[str] = None  # e.g., "Finished", "After Over Time", "Not Started"
    is_completed: bool = False
    home_team: Optional[Team] = None
    away_team: Optional[Team] = None


class TeamStanding(BaseModel):
    """NBA Team Standing model.

    Represents a team's current standing in the league including:
    - Overall and conference rankings
    - Win/loss records (total, home, away)
    - Conference and division info
    - Form indicators (last_10, streak)
    """

    team_id: int
    team_name: str
    team_abbreviation: Optional[str] = None

    # Rankings
    rank_overall: Optional[int] = None
    rank_conference: Optional[int] = None

    # Conference and Division
    conference: str  # "East" or "West"
    division: str

    # Win/Loss records
    wins: int = 0
    losses: int = 0
    win_pct: Optional[float] = None
    games_behind: Optional[float] = None

    # Home/Away records
    home_wins: int = 0
    home_losses: int = 0
    away_wins: int = 0
    away_losses: int = 0

    # Form indicators
    last_10_wins: int = 0
    last_10_losses: int = 0
    streak_type: Optional[str] = None  # "W" or "L"
    streak_length: int = 0


