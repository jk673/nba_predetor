"""
Tests for database initialization module.

Tests the DDL scripts and initialize.py functions to ensure:
- All tables are created correctly
- All indexes are created
- Foreign key constraints exist
- Schema is idempotent (can run multiple times)
- Table columns match expected schema
"""

import os
import sqlite3

import pytest

from src.db.initialize import (
    create_constraints,
    create_indexes,
    create_tables,
    drop_all_tables,
    get_foreign_keys,
    get_index_names,
    get_table_columns,
    get_table_names,
    initialize_database,
    verify_schema,
)


@pytest.fixture
def test_db(tmp_path):
    """Create a temporary test database."""
    db_path = str(tmp_path / "test_db_init.db")
    yield db_path
    # Cleanup
    if os.path.exists(db_path):
        os.remove(db_path)


@pytest.fixture
def test_db_conn(test_db):
    """Create a test database connection."""
    conn = sqlite3.connect(test_db)
    conn.execute("PRAGMA foreign_keys = ON")
    yield conn
    conn.close()


class TestInitializeDatabase:
    """Tests for initialize_database function."""

    def test_initialize_database_creates_file(self, test_db):
        """Test that initialize_database creates the database file."""
        assert not os.path.exists(test_db)
        initialize_database(test_db)
        assert os.path.exists(test_db)

    def test_initialize_database_creates_all_tables(self, test_db):
        """Test that initialize_database creates all required tables."""
        initialize_database(test_db)

        conn = sqlite3.connect(test_db)
        tables = set(get_table_names(conn))
        conn.close()

        expected_tables = {
            "teams",
            "players",
            "games",
            "player_stats",
            "injuries",
            "standings",
        }

        assert expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}"

    def test_idempotent_initialization(self, test_db):
        """Test that initialize_database can run multiple times safely."""
        # Run initialization twice
        initialize_database(test_db)
        initialize_database(test_db)

        # Verify tables still exist and are intact
        conn = sqlite3.connect(test_db)
        tables = get_table_names(conn)
        conn.close()

        assert len(tables) >= 6, f"Expected at least 6 tables, got {len(tables)}"


class TestCreateTables:
    """Tests for create_tables function."""

    def test_create_tables_succeeds(self, test_db_conn):
        """Test that create_tables runs without error."""
        create_tables(test_db_conn)
        tables = get_table_names(test_db_conn)
        assert len(tables) > 0

    def test_all_tables_have_primary_keys(self, test_db_conn):
        """Test that all tables have primary keys defined."""
        create_tables(test_db_conn)

        tables = get_table_names(test_db_conn)
        for table in tables:
            columns = get_table_columns(test_db_conn, table)
            pk_columns = [c for c in columns if c["pk"]]
            assert len(pk_columns) > 0, f"Table {table} has no primary key"

    def test_teams_table_columns(self, test_db_conn):
        """Test teams table has expected columns."""
        create_tables(test_db_conn)

        columns = get_table_columns(test_db_conn, "teams")
        column_names = {c["name"] for c in columns}

        expected = {
            "id",
            "team_id",
            "name",
            "abbreviation",
            "conference",
            "division",
            "created_at",
            "updated_at",
        }
        assert expected.issubset(column_names), f"Missing columns: {expected - column_names}"

    def test_players_table_columns(self, test_db_conn):
        """Test players table has expected columns."""
        create_tables(test_db_conn)

        columns = get_table_columns(test_db_conn, "players")
        column_names = {c["name"] for c in columns}

        expected = {
            "id",
            "player_id",
            "name",
            "team_id",
            "position",
            "jersey_number",
            "created_at",
            "updated_at",
        }
        assert expected.issubset(column_names), f"Missing columns: {expected - column_names}"

    def test_games_table_columns(self, test_db_conn):
        """Test games table has expected columns."""
        create_tables(test_db_conn)

        columns = get_table_columns(test_db_conn, "games")
        column_names = {c["name"] for c in columns}

        expected = {
            "id",
            "game_id",
            "date",
            "home_team_id",
            "away_team_id",
            "season",
            "home_score",
            "away_score",
            "status",
            "venue",
            "created_at",
            "updated_at",
        }
        assert expected.issubset(column_names), f"Missing columns: {expected - column_names}"

    def test_injuries_table_columns(self, test_db_conn):
        """Test injuries table has expected columns."""
        create_tables(test_db_conn)

        columns = get_table_columns(test_db_conn, "injuries")
        column_names = {c["name"] for c in columns}

        expected = {
            "id",
            "player_id",
            "team_id",
            "injury_type",
            "description",
            "status",
            "start_date",
            "expected_return_date",
            "end_date",
            "created_at",
            "updated_at",
        }
        assert expected.issubset(column_names), f"Missing columns: {expected - column_names}"

    def test_standings_table_columns(self, test_db_conn):
        """Test standings table has expected columns."""
        create_tables(test_db_conn)

        columns = get_table_columns(test_db_conn, "standings")
        column_names = {c["name"] for c in columns}

        expected = {
            "id",
            "team_id",
            "season",
            "date",
            "wins",
            "losses",
            "win_pct",
            "games_behind",
            "home_record",
            "away_record",
            "conference_record",
            "division_record",
            "streak",
            "created_at",
        }
        assert expected.issubset(column_names), f"Missing columns: {expected - column_names}"

    def test_player_stats_table_columns(self, test_db_conn):
        """Test player_stats table has expected columns."""
        create_tables(test_db_conn)

        columns = get_table_columns(test_db_conn, "player_stats")
        column_names = {c["name"] for c in columns}

        expected = {
            "id",
            "player_id",
            "team_id",
            "game_id",
            "minutes_played",
            "points",
            "rebounds",
            "assists",
            "steals",
            "blocks",
            "turnovers",
            "fouls",
            "fg_made",
            "fg_attempted",
            "three_pt_made",
            "three_pt_attempted",
            "ft_made",
            "ft_attempted",
            "plus_minus",
            "created_at",
        }
        assert expected.issubset(column_names), f"Missing columns: {expected - column_names}"


class TestCreateIndexes:
    """Tests for create_indexes function."""

    def test_indexes_created_correctly(self, test_db_conn):
        """Test that all expected indexes are created."""
        create_tables(test_db_conn)
        create_indexes(test_db_conn)

        indexes = set(get_index_names(test_db_conn))

        # Check critical indexes exist
        expected_indexes = {
            "ix_teams_team_id",
            "ix_players_player_id",
            "ix_players_team_id",
            "ix_games_game_id",
            "ix_games_date",
            "ix_games_season_date",
            "ix_games_home_team",
            "ix_games_away_team",
            "ix_player_stats_player_id",
            "ix_player_stats_game_id",
            "ix_player_stats_team_id",
            "ix_player_stats_player_game",
            "ix_injuries_player_id",
            "ix_injuries_team_id",
            "ix_injuries_start_date",
            "ix_standings_team_season_date",
            "ix_standings_team_id",
            "ix_standings_date",
        }

        assert expected_indexes.issubset(indexes), f"Missing indexes: {expected_indexes - indexes}"

    def test_indexes_idempotent(self, test_db_conn):
        """Test that create_indexes can run multiple times."""
        create_tables(test_db_conn)
        create_indexes(test_db_conn)

        # Get count before
        count_before = len(get_index_names(test_db_conn))

        # Run again
        create_indexes(test_db_conn)

        # Count should be same
        count_after = len(get_index_names(test_db_conn))
        assert count_before == count_after


class TestForeignKeyConstraints:
    """Tests for foreign key constraints."""

    def test_foreign_key_constraints_exist(self, test_db_conn):
        """Test that foreign key constraints are properly defined."""
        create_tables(test_db_conn)

        # Check players -> teams FK
        players_fks = get_foreign_keys(test_db_conn, "players")
        teams_fk = [fk for fk in players_fks if fk["table"] == "teams"]
        assert len(teams_fk) > 0, "players table missing FK to teams"

        # Check games -> teams FKs
        games_fks = get_foreign_keys(test_db_conn, "games")
        teams_fks = [fk for fk in games_fks if fk["table"] == "teams"]
        assert len(teams_fks) >= 2, "games table should have 2 FKs to teams (home/away)"

        # Check player_stats -> players/games/teams FKs
        stats_fks = get_foreign_keys(test_db_conn, "player_stats")
        stats_players_fk = [fk for fk in stats_fks if fk["table"] == "players"]
        stats_games_fk = [fk for fk in stats_fks if fk["table"] == "games"]
        stats_teams_fk = [fk for fk in stats_fks if fk["table"] == "teams"]
        assert len(stats_players_fk) == 1, "player_stats missing FK to players"
        assert len(stats_games_fk) == 1, "player_stats missing FK to games"
        assert len(stats_teams_fk) == 1, "player_stats missing FK to teams"

        # Check injuries -> players/teams FKs
        injuries_fks = get_foreign_keys(test_db_conn, "injuries")
        injuries_players_fk = [fk for fk in injuries_fks if fk["table"] == "players"]
        injuries_teams_fk = [fk for fk in injuries_fks if fk["table"] == "teams"]
        assert len(injuries_players_fk) == 1, "injuries missing FK to players"
        assert len(injuries_teams_fk) == 1, "injuries missing FK to teams"

        # Check standings -> teams FK
        standings_fks = get_foreign_keys(test_db_conn, "standings")
        teams_fk = [fk for fk in standings_fks if fk["table"] == "teams"]
        assert len(teams_fk) > 0, "standings table missing FK to teams"

    def test_fk_enforcement_enabled(self, test_db_conn):
        """Test that foreign key enforcement is working."""
        create_tables(test_db_conn)

        # Try to insert a game with non-existent team IDs
        with pytest.raises(sqlite3.IntegrityError):
            test_db_conn.execute(
                """
                INSERT INTO games (game_id, home_team_id, away_team_id, date, season)
                VALUES ('game_1', 9999, 9998, '2025-01-01', 2025)
                """
            )


class TestCreateConstraints:
    """Tests for create_constraints function."""

    def test_constraints_created_successfully(self, test_db_conn):
        """Test that create_constraints runs without error."""
        create_tables(test_db_conn)
        create_indexes(test_db_conn)
        create_constraints(test_db_conn)

        # Check that triggers were created
        cursor = test_db_conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
        triggers = [row[0] for row in cursor.fetchall()]

        assert "tr_teams_updated_at" in triggers
        assert "tr_players_updated_at" in triggers
        assert "tr_games_updated_at" in triggers
        assert "tr_injuries_updated_at" in triggers

    def test_triggers_created(self, test_db_conn):
        """Test that update triggers are created."""
        create_tables(test_db_conn)
        create_indexes(test_db_conn)
        create_constraints(test_db_conn)

        cursor = test_db_conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='trigger'")
        triggers = [row[0] for row in cursor.fetchall()]

        assert len(triggers) > 0, "No triggers were created"


class TestVerifySchema:
    """Tests for verify_schema function."""

    def test_verify_schema_complete(self, test_db_conn):
        """Test that verify_schema reports valid for complete schema."""
        create_tables(test_db_conn)
        create_indexes(test_db_conn)

        result = verify_schema(test_db_conn)

        assert result[
            "is_valid"
        ], f"Schema not valid: missing tables={result['missing_tables']}, missing indexes={result['missing_indexes']}"
        assert len(result["tables"]) >= 6
        assert len(result["indexes"]) >= 6

    def test_verify_schema_incomplete(self, test_db_conn):
        """Test that verify_schema detects missing tables."""
        # Only create some tables
        test_db_conn.execute("CREATE TABLE teams (team_id INTEGER PRIMARY KEY)")
        test_db_conn.commit()

        result = verify_schema(test_db_conn)

        assert not result["is_valid"]
        assert len(result["missing_tables"]) > 0


class TestDropAllTables:
    """Tests for drop_all_tables function."""

    def test_drop_all_tables(self, test_db_conn):
        """Test that drop_all_tables removes all tables."""
        create_tables(test_db_conn)
        tables_before = get_table_names(test_db_conn)
        assert len(tables_before) > 0

        drop_all_tables(test_db_conn)

        tables_after = get_table_names(test_db_conn)
        assert len(tables_after) == 0


class TestTableColumnsMatchSchema:
    """Tests to verify table columns match expected schema."""

    def test_table_columns_match_schema(self, test_db_conn):
        """Test that table columns match expected schema from prompt."""
        create_tables(test_db_conn)

        # Schema from prompt (simplified check)
        expected_schema = {
            "games": [
                ("id", True),
                ("game_id", False),
                ("date", False),
                ("season", False),
                ("home_team_id", False),
                ("away_team_id", False),
                ("home_score", False),
                ("away_score", False),
                ("status", False),
                ("venue", False),
            ],
            "teams": [
                ("id", True),
                ("team_id", False),
                ("name", False),
                ("abbreviation", False),
                ("conference", False),
                ("division", False),
            ],
            "players": [
                ("id", True),
                ("player_id", False),
                ("name", False),
                ("team_id", False),
                ("position", False),
            ],
            "player_stats": [
                ("id", True),
                ("player_id", False),
                ("game_id", False),
                ("team_id", False),
                ("points", False),
            ],
            "injuries": [
                ("id", True),
                ("player_id", False),
                ("team_id", False),
                ("injury_type", False),
                ("status", False),
            ],
            "standings": [
                ("id", True),
                ("team_id", False),
                ("season", False),
                ("date", False),
                ("wins", False),
                ("losses", False),
            ],
        }

        for table_name, expected_columns in expected_schema.items():
            columns = get_table_columns(test_db_conn, table_name)
            column_dict = {c["name"]: c for c in columns}

            for col_name, is_pk in expected_columns:
                assert col_name in column_dict, f"Column {col_name} missing from {table_name}"
                if is_pk:
                    assert column_dict[col_name][
                        "pk"
                    ], f"Column {col_name} should be PK in {table_name}"


class TestDataIntegrity:
    """Tests for data insertion and constraint enforcement."""

    def test_can_insert_valid_data(self, test_db_conn):
        """Test that valid data can be inserted."""
        create_tables(test_db_conn)
        create_indexes(test_db_conn)

        # Insert a team
        test_db_conn.execute(
            """
            INSERT INTO teams (id, team_id, name, abbreviation, conference, division)
            VALUES (1, 'team_bos', 'Boston Celtics', 'BOS', 'East', 'Atlantic')
            """
        )

        # Insert a player referencing the team
        test_db_conn.execute(
            """
            INSERT INTO players (id, player_id, name, team_id, position)
            VALUES (101, 'player_101', 'Jayson Tatum', 1, 'SF')
            """
        )

        test_db_conn.commit()

        # Verify data
        cursor = test_db_conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM teams")
        assert cursor.fetchone()[0] == 1

        cursor.execute("SELECT COUNT(*) FROM players")
        assert cursor.fetchone()[0] == 1

    def test_unique_constraints_enforced(self, test_db_conn):
        """Test that unique constraints are enforced."""
        create_tables(test_db_conn)
        create_indexes(test_db_conn)

        # Insert initial data
        test_db_conn.execute(
            """
            INSERT INTO teams (id, team_id, name, abbreviation)
            VALUES (1, 'team_bos', 'Boston Celtics', 'BOS')
            """
        )

        test_db_conn.execute(
            """
            INSERT INTO players (id, player_id, name)
            VALUES (101, 'player_101', 'Jayson Tatum')
            """
        )

        test_db_conn.execute(
            """
            INSERT INTO games (id, game_id, date, season, home_team_id, away_team_id)
            VALUES (1, 'game_1', '2025-01-01', 2025, 1, 1)
            """
        )

        test_db_conn.execute(
            """
            INSERT INTO player_stats (player_id, game_id, team_id, points)
            VALUES (101, 1, 1, 27)
            """
        )

        test_db_conn.commit()

        # Try to insert duplicate (should fail due to unique index)
        with pytest.raises(sqlite3.IntegrityError):
            test_db_conn.execute(
                """
                INSERT INTO player_stats (player_id, game_id, team_id, points)
                VALUES (101, 1, 1, 28)
                """
            )


def test_raw_ddl_includes_prediction_storage(tmp_path):
    from src.db.initialize import initialize_database

    db_path = str(tmp_path / "predictions.db")
    initialize_database(db_path)
    with sqlite3.connect(db_path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(predictions)")}
        assert {"game_id", "model_type", "features", "home_win_prob_elo"} <= columns


def test_raw_ddl_includes_proto_tables(tmp_path):
    from src.db.initialize import initialize_database

    db_path = str(tmp_path / "proto.db")
    initialize_database(db_path)
    with sqlite3.connect(db_path) as conn:
        line_columns = {row[1] for row in conn.execute("PRAGMA table_info(proto_lines)")}
        snapshot_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(proto_odds_snapshots)")
        }
        assert {
            "gm_ts",
            "match_seq",
            "game_id",
            "tipoff_utc",
            "sale_end_utc",
            "home_team_id",
            "away_team_id",
            "home_odds",
            "away_odds",
            "single_allowed",
            "result",
            "home_score",
            "away_score",
        } <= line_columns
        assert {
            "proto_line_id",
            "observed_at",
            "home_odds",
            "away_odds",
            "source",
        } <= snapshot_columns
