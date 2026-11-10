"""
StatPal API data models using Pydantic.
"""

from datetime import datetime

from pydantic import BaseModel


class Team(BaseModel):
    """NBA Team model."""

    team_id: int
    name: str
    abbreviation: str
    city: str
    conference: str | None = None
    division: str | None = None


class Player(BaseModel):
    """NBA Player model."""

    player_id: int
    name: str
    team_id: int | None = None
    position: str | None = None
    jersey_number: int | None = None
    is_injured: bool = False
    injury_status: str | None = None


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
    home_team_score: int | None = None
    away_team_score: int | None = None
    status: str | None = None  # e.g., "Finished", "After Over Time", "Not Started"
    is_completed: bool = False
    home_team: Team | None = None
    away_team: Team | None = None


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
    team_abbreviation: str | None = None

    # Rankings
    rank_overall: int | None = None
    rank_conference: int | None = None

    # Conference and Division
    conference: str  # "East" or "West"
    division: str

    # Win/Loss records
    wins: int = 0
    losses: int = 0
    win_pct: float | None = None
    games_behind: float | None = None

    # Home/Away records
    home_wins: int = 0
    home_losses: int = 0
    away_wins: int = 0
    away_losses: int = 0

    # Form indicators
    last_10_wins: int = 0
    last_10_losses: int = 0
    streak_type: str | None = None  # "W" or "L"
    streak_length: int = 0
