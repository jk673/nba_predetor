"""Initial schema creation

Revision ID: 001_initial_schema
Revises:
Create Date: 2026-01-18

This migration creates the core NBA schema per NBA11-13 prompt.
Tables created:
- teams
- players
- games
- player_stats
- injuries
- standings
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create all tables, indexes, and constraints."""
    op.create_table(
        "teams",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("team_id", sa.String(), nullable=False, unique=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("abbreviation", sa.String()),
        sa.Column("conference", sa.String()),
        sa.Column("division", sa.String()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_teams_team_id", "teams", ["team_id"])

    op.create_table(
        "players",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.String(), nullable=False, unique=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id")),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("position", sa.String()),
        sa.Column("jersey_number", sa.String()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_players_player_id", "players", ["player_id"])
    op.create_index("ix_players_team_id", "players", ["team_id"])

    op.create_table(
        "games",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("game_id", sa.String(), nullable=False, unique=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("home_team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("away_team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("home_score", sa.Integer()),
        sa.Column("away_score", sa.Integer()),
        sa.Column("status", sa.String()),
        sa.Column("venue", sa.String()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_games_game_id", "games", ["game_id"])
    op.create_index("ix_games_date", "games", ["date"])
    op.create_index("ix_games_season_date", "games", ["season", "date"])
    op.create_index("ix_games_home_team", "games", ["home_team_id"])
    op.create_index("ix_games_away_team", "games", ["away_team_id"])

    op.create_table(
        "player_stats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("minutes_played", sa.Float()),
        sa.Column("points", sa.Integer()),
        sa.Column("rebounds", sa.Integer()),
        sa.Column("assists", sa.Integer()),
        sa.Column("steals", sa.Integer()),
        sa.Column("blocks", sa.Integer()),
        sa.Column("turnovers", sa.Integer()),
        sa.Column("fouls", sa.Integer()),
        sa.Column("fg_made", sa.Integer()),
        sa.Column("fg_attempted", sa.Integer()),
        sa.Column("three_pt_made", sa.Integer()),
        sa.Column("three_pt_attempted", sa.Integer()),
        sa.Column("ft_made", sa.Integer()),
        sa.Column("ft_attempted", sa.Integer()),
        sa.Column("plus_minus", sa.Integer()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("player_id", "game_id", name="uq_player_stats_player_game"),
    )
    op.create_index("ix_player_stats_player_id", "player_stats", ["player_id"])
    op.create_index("ix_player_stats_game_id", "player_stats", ["game_id"])
    op.create_index("ix_player_stats_team_id", "player_stats", ["team_id"])
    op.create_index("ix_player_stats_player_game", "player_stats", ["player_id", "game_id"])

    op.create_table(
        "injuries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("injury_type", sa.String(), nullable=False),
        sa.Column("description", sa.String()),
        sa.Column("status", sa.String()),
        sa.Column("start_date", sa.Date()),
        sa.Column("expected_return_date", sa.Date()),
        sa.Column("end_date", sa.Date()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_injuries_player_id", "injuries", ["player_id"])
    op.create_index("ix_injuries_team_id", "injuries", ["team_id"])
    op.create_index("ix_injuries_start_date", "injuries", ["start_date"])

    op.create_table(
        "standings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("wins", sa.Integer(), server_default="0"),
        sa.Column("losses", sa.Integer(), server_default="0"),
        sa.Column("win_pct", sa.Float()),
        sa.Column("games_behind", sa.Float()),
        sa.Column("home_record", sa.String()),
        sa.Column("away_record", sa.String()),
        sa.Column("conference_record", sa.String()),
        sa.Column("division_record", sa.String()),
        sa.Column("streak", sa.String()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("team_id", "season", "date", name="uq_standings_team_season_date"),
    )
    op.create_index(
        "ix_standings_team_season_date", "standings", ["team_id", "season", "date"], unique=True
    )
    op.create_index("ix_standings_team_id", "standings", ["team_id"])
    op.create_index("ix_standings_date", "standings", ["date"])


def downgrade() -> None:
    """Drop all tables and indexes."""
    op.drop_index("ix_standings_date", "standings")
    op.drop_index("ix_standings_team_id", "standings")
    op.drop_index("ix_standings_team_season_date", "standings")
    op.drop_table("standings")

    op.drop_index("ix_injuries_start_date", "injuries")
    op.drop_index("ix_injuries_team_id", "injuries")
    op.drop_index("ix_injuries_player_id", "injuries")
    op.drop_table("injuries")

    op.drop_index("ix_player_stats_player_game", "player_stats")
    op.drop_index("ix_player_stats_team_id", "player_stats")
    op.drop_index("ix_player_stats_game_id", "player_stats")
    op.drop_index("ix_player_stats_player_id", "player_stats")
    op.drop_table("player_stats")

    op.drop_index("ix_games_away_team", "games")
    op.drop_index("ix_games_home_team", "games")
    op.drop_index("ix_games_season_date", "games")
    op.drop_index("ix_games_date", "games")
    op.drop_index("ix_games_game_id", "games")
    op.drop_table("games")

    op.drop_index("ix_players_team_id", "players")
    op.drop_index("ix_players_player_id", "players")
    op.drop_table("players")

    op.drop_index("ix_teams_team_id", "teams")
    op.drop_table("teams")
