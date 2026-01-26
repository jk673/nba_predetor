"""add team_elo table

Revision ID: 4b740f97ed1d
Revises: 001_initial_schema
Create Date: 2026-01-26

This migration adds the team_elo table for storing current Elo ratings
per team per season (one row per team/season combination).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4b740f97ed1d"
down_revision: str | None = "001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create team_elo table."""
    op.create_table(
        "team_elo",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("elo_rating", sa.Float(), nullable=False, server_default="1500.0"),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("team_id", "season", name="uq_team_elo_team_season"),
    )
    op.create_index("ix_team_elo_team_id", "team_elo", ["team_id"])
    op.create_index("ix_team_elo_season", "team_elo", ["season"])
    op.create_index("ix_team_elo_team_season", "team_elo", ["team_id", "season"], unique=True)


def downgrade() -> None:
    """Drop team_elo table."""
    op.drop_index("ix_team_elo_team_season", "team_elo")
    op.drop_index("ix_team_elo_season", "team_elo")
    op.drop_index("ix_team_elo_team_id", "team_elo")
    op.drop_table("team_elo")
