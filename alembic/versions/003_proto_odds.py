"""Add Betman Proto odds storage."""

import sqlalchemy as sa

from alembic import op

revision = "003_proto_odds"
down_revision = "002_predictions"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    # Repository.create_all may already have created these additive tables.
    return not op.get_context().as_sql and sa.inspect(op.get_bind()).has_table(name)


def upgrade():
    if not _has_table("proto_lines"):
        op.create_table(
            "proto_lines",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("gm_ts", sa.Integer(), nullable=False),
            sa.Column("match_seq", sa.Integer(), nullable=False),
            sa.Column("game_id", sa.Integer(), sa.ForeignKey("games.game_id"), nullable=True),
            sa.Column("tipoff_utc", sa.DateTime(), nullable=False),
            sa.Column("sale_end_utc", sa.DateTime(), nullable=False),
            sa.Column("home_team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
            sa.Column("away_team_id", sa.Integer(), sa.ForeignKey("teams.id"), nullable=False),
            sa.Column("home_odds", sa.Float(), nullable=False),
            sa.Column("away_odds", sa.Float(), nullable=False),
            sa.Column("single_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("result", sa.String(10)),
            sa.Column("home_score", sa.Integer()),
            sa.Column("away_score", sa.Integer()),
            sa.Column("created_at", sa.DateTime()),
            sa.Column("updated_at", sa.DateTime()),
            sa.UniqueConstraint("gm_ts", "match_seq", name="uq_proto_lines_round_match"),
        )
        op.create_index("ix_proto_lines_game_id", "proto_lines", ["game_id"])
        op.create_index("ix_proto_lines_tipoff", "proto_lines", ["tipoff_utc"])
    if not _has_table("proto_odds_snapshots"):
        op.create_table(
            "proto_odds_snapshots",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "proto_line_id", sa.Integer(), sa.ForeignKey("proto_lines.id"), nullable=False
            ),
            sa.Column("observed_at", sa.DateTime(), nullable=False),
            sa.Column("home_odds", sa.Float(), nullable=False),
            sa.Column("away_odds", sa.Float(), nullable=False),
            sa.Column("source", sa.String(20), nullable=False),
            sa.UniqueConstraint(
                "proto_line_id",
                "observed_at",
                "source",
                name="uq_proto_snapshots_line_time_source",
            ),
        )


def downgrade():
    op.drop_table("proto_odds_snapshots")
    op.drop_table("proto_lines")
