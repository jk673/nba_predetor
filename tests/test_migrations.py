"""
Tests for Alembic migration system.

Tests verify:
- Alembic configuration loads correctly
- Migrations can be applied (upgrade)
- Migrations can be rolled back (downgrade)
- Migration history is tracked
- Migrations are idempotent
"""

import os
import sqlite3
from pathlib import Path

import pytest

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory


@pytest.fixture
def alembic_config(tmp_path):
    """Create Alembic config pointing to a temporary test database."""
    project_root = Path(__file__).parent.parent

    # Create config
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("script_location", str(project_root / "alembic"))

    # Use temporary database
    db_path = tmp_path / "test_migrations.db"
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    yield config

    # Cleanup
    if db_path.exists():
        os.remove(db_path)


@pytest.fixture
def test_db_path(tmp_path):
    """Get path to temporary test database."""
    db_path = tmp_path / "test_migrations.db"
    yield str(db_path)
    if db_path.exists():
        os.remove(db_path)


class TestAlembicConfigLoads:
    """Tests for Alembic configuration."""

    def test_alembic_config_loads(self, alembic_config):
        """Test that Alembic configuration loads without error."""
        assert alembic_config is not None
        assert alembic_config.get_main_option("script_location") is not None

    def test_script_directory_exists(self, alembic_config):
        """Test that migration scripts directory exists."""
        script_dir = ScriptDirectory.from_config(alembic_config)
        assert script_dir is not None

    def test_initial_migration_exists(self, alembic_config):
        """Test that initial migration file exists."""
        script_dir = ScriptDirectory.from_config(alembic_config)
        revisions = list(script_dir.walk_revisions())
        assert len(revisions) >= 1

        # Check that 001_initial_schema exists
        revision_ids = [r.revision for r in revisions]
        assert "001_initial_schema" in revision_ids


class TestUpgradeMigration:
    """Tests for upgrade migrations."""

    def test_upgrade_migration(self, alembic_config, test_db_path):
        """Test that upgrade migration applies successfully."""
        # Run upgrade
        command.upgrade(alembic_config, "head")

        # Verify database was created with tables
        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cursor.fetchall()}

        conn.close()

        expected_tables = {
            "teams",
            "players",
            "games",
            "player_stats",
            "injuries",
            "standings",
            "alembic_version",  # Alembic's tracking table
        }

        assert expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}"

    def test_upgrade_creates_indexes(self, alembic_config, test_db_path):
        """Test that upgrade creates all expected indexes."""
        command.upgrade(alembic_config, "head")

        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type='index' AND name NOT LIKE 'sqlite_autoindex_%'
            """
        )
        indexes = {row[0] for row in cursor.fetchall()}

        conn.close()

        expected_indexes = {
            "ix_teams_team_id",
            "ix_players_player_id",
            "ix_players_team_id",
            "ix_games_game_id",
            "ix_games_date",
            "ix_games_season_date",
            "ix_player_stats_player_id",
            "ix_standings_team_season_date",
        }

        assert expected_indexes.issubset(indexes), f"Missing indexes: {expected_indexes - indexes}"


class TestDowngradeMigration:
    """Tests for downgrade migrations."""

    def test_downgrade_migration(self, alembic_config, test_db_path):
        """Test that downgrade migration works."""
        # First upgrade
        command.upgrade(alembic_config, "head")

        # Verify tables exist
        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables_before = {row[0] for row in cursor.fetchall()}
        conn.close()

        assert "teams" in tables_before

        # Downgrade to base
        command.downgrade(alembic_config, "base")

        # Verify tables are dropped (except alembic_version)
        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables_after = {row[0] for row in cursor.fetchall()}
        conn.close()

        # Only alembic_version should remain
        core_tables = {"teams", "players", "games"}
        for table in core_tables:
            assert table not in tables_after, f"Table {table} should be dropped after downgrade"


class TestMigrationHistory:
    """Tests for migration history tracking."""

    def test_migration_history(self, alembic_config, test_db_path):
        """Test that migration history is tracked correctly."""
        # Upgrade
        command.upgrade(alembic_config, "head")

        # Check alembic_version table
        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()

        cursor.execute("SELECT version_num FROM alembic_version")
        versions = [row[0] for row in cursor.fetchall()]

        conn.close()

        assert len(versions) == 1
        assert versions[0] == "003_proto_odds"

    def test_current_shows_revision(self, alembic_config, test_db_path):
        """Test that current revision is tracked."""
        # Upgrade
        command.upgrade(alembic_config, "head")

        # Get current
        script_dir = ScriptDirectory.from_config(alembic_config)
        head = script_dir.get_current_head()

        assert head == "003_proto_odds"


class TestMigrationIdempotency:
    """Tests for migration idempotency."""

    def test_migration_idempotency(self, alembic_config, test_db_path):
        """Test that migrations can be run multiple times safely."""
        # Run upgrade twice
        command.upgrade(alembic_config, "head")
        command.upgrade(alembic_config, "head")

        # Should still work
        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cursor.fetchall()}

        conn.close()

        assert "teams" in tables
        assert "players" in tables

    def test_upgrade_downgrade_upgrade(self, alembic_config, test_db_path):
        """Test upgrade -> downgrade -> upgrade cycle."""
        # Upgrade
        command.upgrade(alembic_config, "head")

        # Downgrade
        command.downgrade(alembic_config, "base")

        # Upgrade again
        command.upgrade(alembic_config, "head")

        # Verify tables exist
        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cursor.fetchall()}

        conn.close()

        expected_tables = {"teams", "players", "games", "standings", "injuries"}
        assert expected_tables.issubset(tables)


class TestMigrationScripts:
    """Tests for migration script structure."""

    def test_can_generate_migration(self, alembic_config):
        """Test that migration generation config is valid."""
        script_dir = ScriptDirectory.from_config(alembic_config)

        # Script directory should be configured
        assert script_dir.dir is not None

        # Version locations should exist
        assert script_dir.versions is not None

    def test_migration_has_upgrade_and_downgrade(self, alembic_config):
        """Test that migrations have both upgrade and downgrade functions."""
        script_dir = ScriptDirectory.from_config(alembic_config)
        revisions = list(script_dir.walk_revisions())

        for rev in revisions:
            module = rev.module

            # Check upgrade function exists
            assert hasattr(module, "upgrade"), f"Migration {rev.revision} missing upgrade()"

            # Check downgrade function exists
            assert hasattr(module, "downgrade"), f"Migration {rev.revision} missing downgrade()"


class TestMigrationCLI:
    """Tests for migration CLI tool."""

    def test_migrate_module_imports(self):
        """Test that migrate module can be imported."""
        from scripts.db import migrate

        assert hasattr(migrate, "upgrade")
        assert hasattr(migrate, "downgrade")
        assert hasattr(migrate, "current")
        assert hasattr(migrate, "history")
        assert hasattr(migrate, "main")

    def test_get_alembic_config(self):
        """Test that get_alembic_config returns valid config."""
        from scripts.db.migrate import get_alembic_config

        config = get_alembic_config()
        assert config is not None
        assert config.get_main_option("script_location") is not None


class TestDataIntegrityAfterMigration:
    """Tests for data integrity after migration."""

    def test_can_insert_data_after_migration(self, alembic_config, test_db_path):
        """Test that data can be inserted after migration."""
        command.upgrade(alembic_config, "head")

        conn = sqlite3.connect(test_db_path)
        cursor = conn.cursor()

        # Insert team
        cursor.execute(
            """
            INSERT INTO teams (id, team_id, name, abbreviation, conference, division)
            VALUES (1, 'team_bos', 'Boston Celtics', 'BOS', 'East', 'Atlantic')
            """
        )

        # Insert player
        cursor.execute(
            """
            INSERT INTO players (id, player_id, name, team_id, position)
            VALUES (101, 'player_101', 'Jayson Tatum', 1, 'SF')
            """
        )

        conn.commit()

        # Verify data
        cursor.execute("SELECT COUNT(*) FROM teams")
        assert cursor.fetchone()[0] == 1

        cursor.execute("SELECT COUNT(*) FROM players")
        assert cursor.fetchone()[0] == 1

        conn.close()

    def test_foreign_keys_enforced_after_migration(self, alembic_config, test_db_path):
        """Test that foreign keys are enforced after migration."""
        command.upgrade(alembic_config, "head")

        conn = sqlite3.connect(test_db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        cursor = conn.cursor()

        # Try to insert a player with non-existent team
        with pytest.raises(sqlite3.IntegrityError):
            cursor.execute(
                """
                INSERT INTO players (id, player_id, name, team_id)
                VALUES (101, 'player_101', 'Test Player', 9999)
                """
            )

        conn.close()


def test_prediction_migration_preserves_existing_data(alembic_config, test_db_path):
    command.upgrade(alembic_config, "001_initial_schema")
    with sqlite3.connect(test_db_path) as conn:
        conn.execute("INSERT INTO teams (team_id, name) VALUES ('preserve', 'Existing Team')")
    command.upgrade(alembic_config, "head")
    from src.db.repository import DatabaseRepository

    repo = DatabaseRepository(f"sqlite:///{test_db_path}")
    assert repo.get_team("preserve").name == "Existing Team"
    assert repo.get_predictions_by_game(999) == []
    command.downgrade(alembic_config, "001_initial_schema")
    with sqlite3.connect(test_db_path) as conn:
        assert conn.execute("SELECT name FROM teams").fetchone()[0] == "Existing Team"
        assert not conn.execute(
            "SELECT name FROM sqlite_master WHERE name='predictions'"
        ).fetchall()


def test_proto_migration_creates_tables_and_downgrades(alembic_config, test_db_path):
    command.upgrade(alembic_config, "head")
    with sqlite3.connect(test_db_path) as conn:
        line_columns = {row[1] for row in conn.execute("PRAGMA table_info(proto_lines)")}
        snapshot_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(proto_odds_snapshots)")
        }
        assert {"gm_ts", "match_seq", "game_id", "home_odds", "away_odds", "result"} <= line_columns
        assert {
            "proto_line_id",
            "observed_at",
            "home_odds",
            "away_odds",
            "source",
        } <= snapshot_columns
        conn.execute(
            "INSERT INTO teams (id, team_id, name) VALUES (1, 'bos', 'Boston Celtics'), "
            "(2, 'det', 'Detroit Pistons')"
        )
        insert_line = (
            "INSERT INTO proto_lines (gm_ts, match_seq, tipoff_utc, sale_end_utc, home_team_id, "
            "away_team_id, home_odds, away_odds, single_allowed) "
            "VALUES (250140, 120, '2025-11-26 22:00:00', '2025-11-26 14:00:00', 1, 2, 1.84, 1.65, 0)"
        )
        conn.execute(insert_line)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert_line)
    command.downgrade(alembic_config, "002_predictions")
    with sqlite3.connect(test_db_path) as conn:
        assert not conn.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'proto_%'"
        ).fetchall()
