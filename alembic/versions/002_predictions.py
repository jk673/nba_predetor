"""Restore storage for baseline predictions."""

import sqlalchemy as sa

from alembic import op

revision = "002_predictions"
down_revision = "001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
    # Repository.create_all may already have created this additive table.
    if not op.get_context().as_sql and sa.inspect(op.get_bind()).has_table("predictions"):
        return
    op.create_table(
        "predictions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.game_id"), nullable=False),
        sa.Column("model_type", sa.String(50), nullable=False),
        sa.Column("home_win_prob_elo", sa.Float(), nullable=False),
        sa.Column("home_win_prob_ml", sa.Float(), nullable=False),
        sa.Column("home_team_elo", sa.Float(), nullable=False),
        sa.Column("away_team_elo", sa.Float(), nullable=False),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.Column("actual_home_win", sa.Boolean()),
        sa.Column("created_at", sa.DateTime()),
        sa.Column("updated_at", sa.DateTime()),
        sa.UniqueConstraint("game_id", "model_type", name="uq_predictions_game_model"),
        sa.CheckConstraint("home_win_prob_elo >= 0 AND home_win_prob_elo <= 1"),
        sa.CheckConstraint("home_win_prob_ml >= 0 AND home_win_prob_ml <= 1"),
    )


def downgrade():
    op.drop_table("predictions")
