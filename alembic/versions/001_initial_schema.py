"""Initial schema creation

Revision ID: 001_initial_schema
Revises:
Create Date: 2026-01-18

This migration creates the core NBA schema per NBA11-13 prompt with legacy compatibility.
Tables created:
- teams
- players
- games
- player_stats
- injuries
- standings
- elo_ratings (legacy)
- player_season_stats (legacy)
- roster_history (legacy)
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
    # Teams table
    op.create_table(
        "teams",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("team_id", sa.String(), nullable=False, unique=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("abbreviation", sa.String()),
        sa.Column("city", sa.String()),
        sa.Column("conference", sa.String()),
        sa.Column("division", sa.String()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_teams_team_id", "teams", ["team_id"])

    # Players table
    op.create_table(
        "players",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.String(), nullable=False, unique=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id")),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("position", sa.String()),
        sa.Column("jersey_number", sa.String()),
        sa.Column("age", sa.Integer()),
        sa.Column("salary", sa.Integer()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_players_player_id", "players", ["player_id"])
    op.create_index("ix_players_team_id", "players", ["team_id"])

    # Games table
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

    # Player stats table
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

    # Injuries table
    op.create_table(
        "injuries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("player_name", sa.String()),
        sa.Column("team_abbr", sa.String()),
        sa.Column("injury_type", sa.String(), nullable=False),
        sa.Column("description", sa.String()),
        sa.Column("status", sa.String()),
        sa.Column("start_date", sa.Date()),
        sa.Column("expected_return_date", sa.Date()),
        sa.Column("end_date", sa.Date()),
        sa.Column("injury_date", sa.Date()),
        sa.Column("detected_at", sa.DateTime()),
        sa.Column("active", sa.Boolean(), server_default="1"),
        sa.Column("resolved_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_injuries_player_id", "injuries", ["player_id"])
    op.create_index("ix_injuries_team_id", "injuries", ["team_id"])
    op.create_index("ix_injuries_start_date", "injuries", ["start_date"])
    op.create_index("ix_injuries_active", "injuries", ["active"])
    op.create_index("ix_injuries_team_abbr", "injuries", ["team_abbr"])

    # Standings table
    op.create_table(
        "standings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("snapshot_date", sa.Date()),
        sa.Column("wins", sa.Integer(), server_default="0"),
        sa.Column("losses", sa.Integer(), server_default="0"),
        sa.Column("win_pct", sa.Float()),
        sa.Column("games_behind", sa.Float()),
        sa.Column("home_record", sa.String()),
        sa.Column("away_record", sa.String()),
        sa.Column("home_wins", sa.Integer(), server_default="0"),
        sa.Column("home_losses", sa.Integer(), server_default="0"),
        sa.Column("away_wins", sa.Integer(), server_default="0"),
        sa.Column("away_losses", sa.Integer(), server_default="0"),
        sa.Column("conference_record", sa.String()),
        sa.Column("division_record", sa.String()),
        sa.Column("conference", sa.String()),
        sa.Column("division", sa.String()),
        sa.Column("rank_overall", sa.Integer()),
        sa.Column("rank_conference", sa.Integer()),
        sa.Column("streak", sa.String()),
        sa.Column("streak_type", sa.String()),
        sa.Column("streak_length", sa.Integer(), server_default="0"),
        sa.Column("last_10_wins", sa.Integer(), server_default="0"),
        sa.Column("last_10_losses", sa.Integer(), server_default="0"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("team_id", "season", "date", name="uq_standings_team_season_date"),
    )
    op.create_index(
        "ix_standings_team_season_date", "standings", ["team_id", "season", "date"], unique=True
    )
    op.create_index("ix_standings_team_id", "standings", ["team_id"])
    op.create_index("ix_standings_date", "standings", ["date"])
    op.create_index("ix_standings_snapshot_date", "standings", ["snapshot_date"])

    # Elo ratings table (legacy compatibility)
    op.create_table(
        "elo_ratings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("rating", sa.Float(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.id")),
        sa.Column("calculated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_elo_ratings_team_id", "elo_ratings", ["team_id"])
    op.create_index("ix_elo_ratings_season", "elo_ratings", ["season"])
    op.create_index("ix_elo_ratings_team_season", "elo_ratings", ["team_id", "season"])

    # Player season stats table (legacy compatibility)
    op.create_table(
        "player_season_stats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.Integer(), nullable=False),
        sa.Column("player_name", sa.String()),
        sa.Column("team_abbr", sa.String(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("ppg", sa.Float()),
        sa.Column("apg", sa.Float()),
        sa.Column("rpg", sa.Float()),
        sa.Column("mpg", sa.Float()),
        sa.Column("games_played", sa.Integer()),
        sa.Column("fg_pct", sa.Float()),
        sa.Column("three_p_pct", sa.Float()),
        sa.Column("ft_pct", sa.Float()),
        sa.Column("spg", sa.Float()),
        sa.Column("bpg", sa.Float()),
        sa.Column("topg", sa.Float()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint(
            "player_id", "team_abbr", "season", name="uq_player_season_stats_player_team_season"
        ),
    )
    op.create_index("ix_player_season_stats_player_id", "player_season_stats", ["player_id"])
    op.create_index("ix_player_season_stats_team_abbr", "player_season_stats", ["team_abbr"])
    op.create_index("ix_player_season_stats_season", "player_season_stats", ["season"])
    op.create_index(
        "ix_player_season_stats_player_team_season",
        "player_season_stats",
        ["player_id", "team_abbr", "season"],
        unique=True,
    )

    # Roster history table (legacy compatibility)
    op.create_table(
        "roster_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_id", sa.Integer(), sa.ForeignKey("players.id"), nullable=False),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("team_abbr", sa.String(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("effective_from", sa.DateTime(), nullable=False),
        sa.Column("effective_to", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("ix_roster_history_player_id", "roster_history", ["player_id"])
    op.create_index("ix_roster_history_team_id", "roster_history", ["team_id"])
    op.create_index("ix_roster_history_season", "roster_history", ["season"])
    op.create_index("ix_roster_history_player_season", "roster_history", ["player_id", "season"])


def downgrade() -> None:
    """Drop all tables and indexes."""
    # Roster history
    op.drop_index("ix_roster_history_player_season", "roster_history")
    op.drop_index("ix_roster_history_season", "roster_history")
    op.drop_index("ix_roster_history_team_id", "roster_history")
    op.drop_index("ix_roster_history_player_id", "roster_history")
    op.drop_table("roster_history")

    # Player season stats
    op.drop_index("ix_player_season_stats_player_team_season", "player_season_stats")
    op.drop_index("ix_player_season_stats_season", "player_season_stats")
    op.drop_index("ix_player_season_stats_team_abbr", "player_season_stats")
    op.drop_index("ix_player_season_stats_player_id", "player_season_stats")
    op.drop_table("player_season_stats")

    # Elo ratings
    op.drop_index("ix_elo_ratings_team_season", "elo_ratings")
    op.drop_index("ix_elo_ratings_season", "elo_ratings")
    op.drop_index("ix_elo_ratings_team_id", "elo_ratings")
    op.drop_table("elo_ratings")

    # Standings
    op.drop_index("ix_standings_snapshot_date", "standings")
    op.drop_index("ix_standings_date", "standings")
    op.drop_index("ix_standings_team_id", "standings")
    op.drop_index("ix_standings_team_season_date", "standings")
    op.drop_table("standings")

    # Injuries
    op.drop_index("ix_injuries_team_abbr", "injuries")
    op.drop_index("ix_injuries_active", "injuries")
    op.drop_index("ix_injuries_start_date", "injuries")
    op.drop_index("ix_injuries_team_id", "injuries")
    op.drop_index("ix_injuries_player_id", "injuries")
    op.drop_table("injuries")

    # Player stats
    op.drop_index("ix_player_stats_player_game", "player_stats")
    op.drop_index("ix_player_stats_team_id", "player_stats")
    op.drop_index("ix_player_stats_game_id", "player_stats")
    op.drop_index("ix_player_stats_player_id", "player_stats")
    op.drop_table("player_stats")

    # Games
    op.drop_index("ix_games_away_team", "games")
    op.drop_index("ix_games_home_team", "games")
    op.drop_index("ix_games_season_date", "games")
    op.drop_index("ix_games_date", "games")
    op.drop_index("ix_games_game_id", "games")
    op.drop_table("games")

    # Players
    op.drop_index("ix_players_team_id", "players")
    op.drop_index("ix_players_player_id", "players")
    op.drop_table("players")

    # Teams
    op.drop_index("ix_teams_team_id", "teams")
    op.drop_table("teams")
