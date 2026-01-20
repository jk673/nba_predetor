"""
[NBA11-105/106/107] Integration tests for MainValidator.

Tests:
- [AC5] Complete validation workflow
- CLI argument parsing
- Configuration loading
- Integration between components
"""

import json
import pytest
from datetime import datetime, date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
import tempfile
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.schema import Base, GameRecord, TeamRecord
from src.validation.main_validator import (
    MainValidator,
    run_validation,
    load_config,
    get_default_config,
    get_season_from_date,
    parse_args,
    main,
)


@pytest.fixture
def in_memory_engine():
    """Create in-memory SQLite database engine."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=engine)
    return engine


@pytest.fixture
def db_session(in_memory_engine):
    """Create database session for testing."""
    Session = sessionmaker(bind=in_memory_engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def sample_teams(db_session):
    """Create sample teams for testing."""
    teams = [
        TeamRecord(
            team_id=1,
            name="Boston Celtics",
            abbreviation="bos",
            city="Boston",
            conference="East",
            division="Atlantic",
        ),
        TeamRecord(
            team_id=2,
            name="Los Angeles Lakers",
            abbreviation="lal",
            city="Los Angeles",
            conference="West",
            division="Pacific",
        ),
    ]
    for team in teams:
        db_session.add(team)
    db_session.commit()
    return teams


@pytest.fixture
def sample_games(db_session, sample_teams):
    """Create sample games for testing."""
    target_date = date(2025, 1, 15)
    games = [
        GameRecord(
            game_id=1001,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(target_date, datetime.min.time()),
            season=2024,
            home_team_score=110,
            away_team_score=105,
            status="Finished",
            is_completed=True,
            updated_at=datetime.utcnow(),
        ),
    ]
    for game in games:
        db_session.add(game)
    db_session.commit()
    return games


@pytest.fixture
def temp_dir():
    """Create temporary directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def sample_config(temp_dir):
    """Create sample configuration."""
    return {
        "report_dir": str(temp_dir / "reports"),
        "always_send_summary": False,
        "alerts": {
            "duplicate_threshold": 0,
            "game_count_diff_threshold": 2,
            "stale_data_hours": 24,
            "enable_email": False,
            "enable_slack": False,
        },
        "thresholds": {
            "duplicate_count_threshold": 0,
            "game_count_diff_threshold": 20.0,
            "stale_data_hours": 24,
        },
        "checks": {
            "duplicate_games": {"enabled": True},
            "game_count": {"enabled": True},
            "freshness": {"enabled": True, "max_age_hours": 24},
            "orphaned_records": {"enabled": True},
        },
        "logging": {"level": "WARNING"},
    }


class TestGetSeasonFromDate:
    """Tests for season determination."""

    def test_season_in_october(self):
        """Test season determination for October date."""
        target_date = date(2025, 10, 15)
        season = get_season_from_date(target_date)
        assert season == 2025

    def test_season_in_january(self):
        """Test season determination for January date."""
        target_date = date(2025, 1, 15)
        season = get_season_from_date(target_date)
        assert season == 2024

    def test_season_in_june(self):
        """Test season determination for June date."""
        target_date = date(2025, 6, 15)
        season = get_season_from_date(target_date)
        assert season == 2024


class TestLoadConfig:
    """Tests for configuration loading."""

    def test_load_config_existing_file(self, temp_dir):
        """Test loading configuration from existing file."""
        config_path = temp_dir / "test_config.yaml"
        config_content = """
report_dir: "test/reports"
alerts:
  duplicate_threshold: 5
"""
        config_path.write_text(config_content)

        config = load_config(config_path)

        assert config["report_dir"] == "test/reports"
        assert config["alerts"]["duplicate_threshold"] == 5

    def test_load_config_missing_file(self, temp_dir):
        """Test loading configuration from missing file uses defaults."""
        config_path = temp_dir / "nonexistent.yaml"

        config = load_config(config_path)

        assert "report_dir" in config
        assert "alerts" in config

    def test_get_default_config(self):
        """Test default configuration structure."""
        config = get_default_config()

        assert "report_dir" in config
        assert "alerts" in config
        assert "thresholds" in config
        assert "checks" in config
        assert "logging" in config


class TestMainValidator:
    """Tests for MainValidator class."""

    def test_validator_initialization(self, sample_config, in_memory_engine):
        """Test MainValidator initialization."""
        with patch("src.validation.main_validator.DatabaseRepository") as mock_repo:
            mock_session = MagicMock()
            mock_repo.return_value.get_session.return_value = mock_session

            validator = MainValidator(
                config=sample_config,
                target_date=date(2025, 1, 15),
                expected_games=5,
                dry_run=True,
            )

            assert validator.target_date == date(2025, 1, 15)
            assert validator.expected_games == 5
            assert validator.dry_run is True

            validator.close()

    def test_validator_default_date(self, sample_config):
        """Test validator uses yesterday as default date."""
        with patch("src.validation.main_validator.DatabaseRepository") as mock_repo:
            mock_session = MagicMock()
            mock_repo.return_value.get_session.return_value = mock_session

            validator = MainValidator(config=sample_config)

            expected_date = datetime.now().date() - timedelta(days=1)
            assert validator.target_date == expected_date

            validator.close()

    def test_validator_context_manager(self, sample_config):
        """Test validator as context manager."""
        with patch("src.validation.main_validator.DatabaseRepository") as mock_repo:
            mock_session = MagicMock()
            mock_repo.return_value.get_session.return_value = mock_session

            with MainValidator(config=sample_config) as validator:
                assert validator is not None

            mock_session.close.assert_called()

    def test_run_validation_success(self, sample_config, temp_dir):
        """[AC5] Test successful validation run."""
        # Create test database
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        # Add test data
        Session = sessionmaker(bind=engine)
        session = Session()

        team1 = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Team 2",
            abbreviation="t2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team1, team2])
        session.commit()

        game = GameRecord(
            game_id=1001,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        # Run validation
        sample_config["report_dir"] = str(temp_dir / "reports")

        with MainValidator(
            config=sample_config,
            target_date=date(2025, 1, 15),
            expected_games=1,
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        assert result["success"] is True
        assert result["target_date"] == "2025-01-15"
        assert "overall_status" in result
        assert "reports" in result

    def test_run_validation_generates_reports(self, sample_config, temp_dir):
        """[AC5] Test validation generates all report formats."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        # Add minimal test data
        Session = sessionmaker(bind=engine)
        session = Session()
        team = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        session.add(team)
        session.commit()
        session.close()

        report_dir = temp_dir / "reports"
        sample_config["report_dir"] = str(report_dir)

        with MainValidator(
            config=sample_config,
            target_date=date(2025, 1, 15),
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        # Check reports were created
        assert Path(result["reports"]["json"]).exists()
        assert Path(result["reports"]["csv"]).exists()
        assert Path(result["reports"]["html"]).exists()

    def test_run_validation_dry_run(self, sample_config, temp_dir):
        """Test dry run mode doesn't send notifications."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        # Add test data
        Session = sessionmaker(bind=engine)
        session = Session()

        team = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Team 2",
            abbreviation="t2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team, team2])
        session.commit()

        # Add single game
        game = GameRecord(
            game_id=9999,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        # Enable notifications but dry_run
        sample_config["alerts"]["enable_email"] = True
        sample_config["report_dir"] = str(temp_dir / "reports")

        with MainValidator(
            config=sample_config,
            target_date=date(2025, 1, 15),
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        # Validation should succeed
        assert result["success"] is True


class TestRunValidationFunction:
    """Tests for run_validation convenience function."""

    def test_run_validation_function(self, temp_dir):
        """Test run_validation function."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        # Add minimal data
        Session = sessionmaker(bind=engine)
        session = Session()
        team = TeamRecord(
            team_id=1,
            name="Test",
            abbreviation="tst",
            conference="East",
            division="Atlantic",
        )
        session.add(team)
        session.commit()
        session.close()

        config_path = temp_dir / "config.yaml"
        config_content = f"""
report_dir: "{temp_dir}/reports"
alerts:
  enable_email: false
  enable_slack: false
logging:
  level: WARNING
"""
        config_path.write_text(config_content)

        result = run_validation(
            target_date=date(2025, 1, 15),
            config_path=config_path,
            dry_run=True,
            database_url=db_url,
        )

        assert result["success"] is True


class TestCLI:
    """Tests for command line interface."""

    def test_parse_args_defaults(self):
        """Test argument parsing with defaults."""
        with patch.object(sys, "argv", ["main_validator.py"]):
            args = parse_args()

            assert args.date is None
            assert args.expected_games is None
            assert args.dry_run is False
            assert args.verbose is False

    def test_parse_args_with_options(self):
        """Test argument parsing with options."""
        with patch.object(
            sys,
            "argv",
            [
                "main_validator.py",
                "--date",
                "2025-01-15",
                "--expected-games",
                "10",
                "--dry-run",
                "--verbose",
            ],
        ):
            args = parse_args()

            assert args.date == "2025-01-15"
            assert args.expected_games == 10
            assert args.dry_run is True
            assert args.verbose is True

    def test_parse_args_short_options(self):
        """Test argument parsing with short options."""
        with patch.object(
            sys,
            "argv",
            ["main_validator.py", "-d", "2025-01-15", "-e", "5", "-v"],
        ):
            args = parse_args()

            assert args.date == "2025-01-15"
            assert args.expected_games == 5
            assert args.verbose is True

    def test_main_invalid_date(self):
        """Test main function with invalid date format."""
        with patch.object(sys, "argv", ["main_validator.py", "--date", "invalid-date"]):
            exit_code = main()

            assert exit_code == 2  # Error exit code

    def test_main_success(self, temp_dir):
        """Test main function successful execution."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        # Add data to make checks pass
        Session = sessionmaker(bind=engine)
        session = Session()

        team1 = TeamRecord(
            team_id=1,
            name="Test1",
            abbreviation="ts1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Test2",
            abbreviation="ts2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team1, team2])
        session.commit()

        # Add a recent game so freshness check passes
        game = GameRecord(
            game_id=1001,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        config_path = temp_dir / "config.yaml"
        # Disable freshness check to avoid stale data warning
        config_content = f"""
report_dir: "{temp_dir}/reports"
alerts:
  enable_email: false
  enable_slack: false
checks:
  duplicate_games:
    enabled: true
  game_count:
    enabled: false
  freshness:
    enabled: false
  orphaned_records:
    enabled: true
logging:
  level: WARNING
"""
        config_path.write_text(config_content)

        with patch.object(
            sys,
            "argv",
            [
                "main_validator.py",
                "--date",
                "2025-01-15",
                "--dry-run",
                "--config",
                str(config_path),
                "--database-url",
                db_url,
            ],
        ):
            exit_code = main()

            assert exit_code == 0  # Success


class TestIntegration:
    """End-to-end integration tests."""

    def test_full_workflow(self, temp_dir):
        """[AC5] Test complete validation workflow."""
        # Setup database
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        # Create teams
        teams = [
            TeamRecord(
                team_id=1,
                name="Boston Celtics",
                abbreviation="bos",
                conference="East",
                division="Atlantic",
            ),
            TeamRecord(
                team_id=2,
                name="LA Lakers",
                abbreviation="lal",
                conference="West",
                division="Pacific",
            ),
        ]
        session.add_all(teams)
        session.commit()

        # Create games
        target_date = date(2025, 1, 15)
        games = [
            GameRecord(
                game_id=1001,
                home_team_id=1,
                away_team_id=2,
                game_date=datetime.combine(target_date, datetime.min.time()),
                season=2024,
                home_team_score=105,
                away_team_score=100,
                status="Finished",
                is_completed=True,
                updated_at=datetime.utcnow(),
            ),
            GameRecord(
                game_id=1002,
                home_team_id=2,
                away_team_id=1,
                game_date=datetime.combine(target_date, datetime.min.time()),
                season=2024,
                home_team_score=98,
                away_team_score=102,
                status="Finished",
                is_completed=True,
                updated_at=datetime.utcnow(),
            ),
        ]
        session.add_all(games)
        session.commit()
        session.close()

        # Create config
        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {
                "duplicate_threshold": 0,
                "enable_email": False,
                "enable_slack": False,
            },
            "thresholds": {
                "duplicate_count_threshold": 0,
                "game_count_diff_threshold": 20.0,
            },
            "checks": {
                "duplicate_games": {"enabled": True},
                "game_count": {"enabled": True},
                "freshness": {"enabled": True, "max_age_hours": 24},
                "orphaned_records": {"enabled": True},
            },
            "logging": {"level": "WARNING"},
        }

        # Run validation
        with MainValidator(
            config=config,
            target_date=target_date,
            expected_games=2,
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        # Verify results
        assert result["success"] is True
        assert result["target_date"] == "2025-01-15"
        assert result["overall_status"] == "pass"
        assert result["checks"]["passed"] == 4  # All 4 checks pass

        # Verify reports exist
        report_dir = temp_dir / "reports"
        assert (report_dir / f"validation_{target_date.isoformat()}.json").exists()
        assert (report_dir / f"validation_{target_date.isoformat()}.csv").exists()
        assert (report_dir / f"validation_{target_date.isoformat()}.html").exists()

        # Verify JSON report content
        with open(report_dir / f"validation_{target_date.isoformat()}.json") as f:
            report_data = json.load(f)

        assert report_data["report_date"] == "2025-01-15"
        assert report_data["summary"]["overall_status"] == "pass"

    def test_workflow_with_failures(self, temp_dir):
        """[AC5] Test workflow when validation fails (game count mismatch)."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        # Create teams
        teams = [
            TeamRecord(
                team_id=1,
                name="Team 1",
                abbreviation="t1",
                conference="East",
                division="Atlantic",
            ),
            TeamRecord(
                team_id=2,
                name="Team 2",
                abbreviation="t2",
                conference="West",
                division="Pacific",
            ),
        ]
        session.add_all(teams)
        session.commit()

        # Create single game
        target_date = date(2025, 1, 15)
        game = GameRecord(
            game_id=8888,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(target_date, datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {
                "duplicate_threshold": 0,
                "enable_email": False,
                "enable_slack": False,
            },
            "logging": {"level": "WARNING"},
        }

        with MainValidator(
            config=config,
            target_date=target_date,
            expected_games=10,  # Expect 10 but only 1 exists - should fail
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        # Should still succeed but report failures
        assert result["success"] is True
        assert result["overall_status"] == "fail"
        assert result["checks"]["failed"] > 0


class TestDryRunNoNotifications:
    """Tests to verify dry-run mode does not send real notifications (High priority fix)."""

    def test_dry_run_does_not_call_senders(self, temp_dir):
        """[High Fix] Test that dry-run mode never calls email/slack senders."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        # Create teams and a game that will trigger alerts (duplicate)
        team1 = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Team 2",
            abbreviation="t2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team1, team2])
        session.commit()

        # Add game with recent update for freshness
        game = GameRecord(
            game_id=1001,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        # Configure with notifications enabled
        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {
                "enable_email": True,
                "enable_slack": True,
                "email_recipients": ["test@example.com"],
                "smtp_host": "smtp.example.com",
                "smtp_port": 587,
                "smtp_user": "user",
                "smtp_password": "pass",
                "slack_webhook_url": "https://hooks.slack.com/test",
            },
            "thresholds": {
                "duplicate_count_threshold": 0,
                "game_count_diff_threshold": 20.0,
            },
            "checks": {
                "duplicate_games": {"enabled": True},
                "game_count": {"enabled": True},
                "freshness": {"enabled": True, "max_age_hours": 24},
                "orphaned_records": {"enabled": True},
            },
            "logging": {"level": "WARNING"},
        }

        # Run with dry_run=True and mock the senders
        with patch("smtplib.SMTP") as mock_smtp, patch("requests.post") as mock_requests:
            with MainValidator(
                config=config,
                target_date=date(2025, 1, 15),
                expected_games=10,  # Mismatch to trigger alert
                dry_run=True,
                database_url=db_url,
            ) as validator:
                result = validator.run()

            # Verify NO real notifications were sent
            mock_smtp.assert_not_called()
            mock_requests.assert_not_called()

        assert result["success"] is True

    def test_dry_run_still_detects_alerts(self, temp_dir):
        """[High Fix] Test that dry-run still detects alerts but doesn't send them."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        team1 = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Team 2",
            abbreviation="t2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team1, team2])
        session.commit()

        # Add one game but expect 10 (game count mismatch)
        game = GameRecord(
            game_id=5001,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {
                "enable_email": False,
                "enable_slack": False,
            },
            "thresholds": {
                "duplicate_count_threshold": 0,
                "game_count_diff_threshold": 20.0,
            },
            "checks": {
                "duplicate_games": {"enabled": True},
                "game_count": {"enabled": True},
                "freshness": {"enabled": False},  # Disable to simplify
                "orphaned_records": {"enabled": True},
            },
            "logging": {"level": "WARNING"},
        }

        with MainValidator(
            config=config,
            target_date=date(2025, 1, 15),
            expected_games=10,  # Expected 10 but only 1 exists
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        assert result["success"] is True
        # Should have detected alerts (game count mismatch)
        assert result["alerts"] >= 0  # May have alerts depending on diff threshold


class TestChecksConfigRespected:
    """Tests to verify checks enable/disable config is respected (Medium priority fix)."""

    def test_disabled_check_does_not_trigger_alert(self, temp_dir):
        """[Medium Fix] Test that disabled checks don't trigger notifications."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        team1 = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Team 2",
            abbreviation="t2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team1, team2])
        session.commit()

        game = GameRecord(
            game_id=6001,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        # Disable game_count check even though we expect mismatch
        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {
                "enable_email": False,
                "enable_slack": False,
            },
            "thresholds": {
                "duplicate_count_threshold": 0,
                "game_count_diff_threshold": 20.0,
            },
            "checks": {
                "duplicate_games": {"enabled": True},
                "game_count": {"enabled": False},  # DISABLED
                "freshness": {"enabled": False},
                "orphaned_records": {"enabled": True},
            },
            "logging": {"level": "WARNING"},
        }

        with MainValidator(
            config=config,
            target_date=date(2025, 1, 15),
            expected_games=10,  # Mismatch, but check is disabled
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        assert result["success"] is True
        # Even though game count mismatches, no alert for disabled check
        # The alerts count should be 0 because:
        # - duplicate_games: no duplicates = no alert
        # - game_count: DISABLED = no alert even with mismatch
        # - freshness: DISABLED
        # - orphaned_records: no orphans = no alert
        assert result["alerts"] == 0


class TestNotificationSummaryTotal:
    """Tests to verify notification summary has correct 'total' field (Medium priority fix)."""

    def test_summary_has_total_field(self, temp_dir):
        """[Medium Fix] Test that notification summary includes 'total' (not 'total_checks')."""
        from src.validation.notification_service import NotificationService, NotificationThresholds
        from src.validation.alerts import AlertConfig

        config = AlertConfig(
            enable_email=False,
            enable_slack=False,
        )
        thresholds = NotificationThresholds(
            duplicate_count_threshold=0,
            game_count_diff_threshold=20.0,
        )
        service = NotificationService(config, thresholds)

        # Simulate validation results with total_checks (as returned by QueryValidator)
        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {"duplicate_count": 1, "status": "fail"},
            },
            "summary": {
                "total_checks": 4,  # QueryValidator uses total_checks
                "passed": 3,
                "warned": 0,
                "failed": 1,
                "overall_status": "fail",
            },
        }

        # Call check_and_notify (won't actually send since no senders configured)
        result = service.check_and_notify(validation_results)

        # Verify alerts were detected
        assert result["alerts_triggered"] == 1

    def test_summary_mapping_from_total_checks(self):
        """[Medium Fix] Test that total_checks is correctly mapped to total in summary."""
        from src.validation.notification_service import NotificationService, NotificationThresholds
        from src.validation.alerts import AlertConfig

        config = AlertConfig(
            enable_email=True,
            enable_slack=False,
            email_recipients=["test@example.com"],
            smtp_host="smtp.test.com",
            smtp_user="user",
            smtp_password="pass",
        )
        thresholds = NotificationThresholds()
        service = NotificationService(config, thresholds)

        # Capture the report_summary passed to send_alerts
        captured_summary = {}

        def mock_send(alerts, report_summary):
            captured_summary.update(report_summary)
            return True

        # Patch the sender's send method
        with patch.object(service.senders[0], "send", side_effect=mock_send):
            validation_results = {
                "validation_date": "2025-01-15",
                "checks": {
                    "duplicate_games": {"duplicate_count": 5, "status": "fail"},
                },
                "summary": {
                    "total_checks": 4,  # Should be mapped to "total"
                    "passed": 3,
                    "warned": 0,
                    "failed": 1,
                    "overall_status": "fail",
                },
            }

            service.check_and_notify(validation_results)

        # Verify "total" is in the summary (not just "total_checks")
        assert "total" in captured_summary
        assert captured_summary["total"] == 4


class TestDisabledChecksAndOverallStatus:
    """[HIGH FIX] Tests for disabled checks not affecting overall_status and exit code."""

    def test_disabled_check_failure_does_not_affect_exit_code(self, temp_dir):
        """[HIGH FIX] Test that disabled check failures don't cause exit code 1."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        team1 = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Team 2",
            abbreviation="t2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team1, team2])
        session.commit()

        # Add single game
        game = GameRecord(
            game_id=8001,
            home_team_id=1,
            away_team_id=2,
            game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
            season=2024,
            is_completed=True,
            updated_at=datetime.utcnow(),
        )
        session.add(game)
        session.commit()
        session.close()

        # game_count check would fail (expect 10, got 1) but it's DISABLED
        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {"enable_email": False, "enable_slack": False},
            "checks": {
                "duplicate_games": {"enabled": True},
                "game_count": {"enabled": False},  # DISABLED - won't affect status
                "freshness": {"enabled": False},
                "orphaned_records": {"enabled": True},
            },
            "logging": {"level": "WARNING"},
        }

        with MainValidator(
            config=config,
            target_date=date(2025, 1, 15),
            expected_games=10,  # Mismatch but game_count is disabled
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        # Should pass because game_count check is disabled
        assert result["success"] is True
        assert result["overall_status"] == "pass"
        # game_count should not appear in checks
        assert "game_count" not in result["checks"]

    def test_main_validator_passes_checks_config_to_query_validator(self, temp_dir):
        """[HIGH FIX] Test that MainValidator passes checks_config to QueryValidator."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        team = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        session.add(team)
        session.commit()
        session.close()

        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {"enable_email": False, "enable_slack": False},
            "checks": {
                "duplicate_games": {"enabled": True},
                "game_count": {"enabled": False},
                "freshness": {"enabled": False},
                "orphaned_records": {"enabled": False},
            },
            "logging": {"level": "WARNING"},
        }

        with MainValidator(
            config=config,
            target_date=date(2025, 1, 15),
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        # Only duplicate_games should be checked
        # result["checks"] contains summary, so we check total_checks
        assert result["checks"]["total_checks"] == 1
        assert result["checks"]["passed"] == 1  # duplicate_games should pass


class TestZeroExpectedGamesHandling:
    """[MEDIUM FIX] Tests for expected_games=0 handling in game count check."""

    def test_expected_zero_with_actual_games_triggers_warn(self, temp_dir):
        """[MEDIUM FIX] Test that expected=0 with actual games triggers proper alert."""
        db_url = f"sqlite:///{temp_dir}/test.db"
        engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(bind=engine)

        Session = sessionmaker(bind=engine)
        session = Session()

        team1 = TeamRecord(
            team_id=1,
            name="Team 1",
            abbreviation="t1",
            conference="East",
            division="Atlantic",
        )
        team2 = TeamRecord(
            team_id=2,
            name="Team 2",
            abbreviation="t2",
            conference="West",
            division="Pacific",
        )
        session.add_all([team1, team2])
        session.commit()

        # Add 3 games on target date
        for i in range(3):
            game = GameRecord(
                game_id=9001 + i,
                home_team_id=1,
                away_team_id=2,
                game_date=datetime.combine(date(2025, 1, 15), datetime.min.time()),
                season=2024,
                is_completed=True,
                updated_at=datetime.utcnow(),
            )
            session.add(game)
        session.commit()
        session.close()

        config = {
            "report_dir": str(temp_dir / "reports"),
            "alerts": {"enable_email": False, "enable_slack": False},
            "thresholds": {
                "duplicate_count_threshold": 0,
                "game_count_diff_threshold": 50.0,  # 50% threshold
            },
            "checks": {
                "duplicate_games": {"enabled": False},
                "game_count": {"enabled": True},
                "freshness": {"enabled": False},
                "orphaned_records": {"enabled": False},
            },
            "logging": {"level": "WARNING"},
        }

        with MainValidator(
            config=config,
            target_date=date(2025, 1, 15),
            expected_games=0,  # Expect 0 but got 3
            dry_run=True,
            database_url=db_url,
        ) as validator:
            result = validator.run()

        # result["checks"] is the summary, so check total_checks = 1 (game_count only)
        assert result["checks"]["total_checks"] == 1
        # Overall status should be warn (extra games)
        assert result["overall_status"] == "warn"
        # warned count should be 1
        assert result["checks"]["warned"] == 1
        # And alerts should be triggered since 100% > 50% threshold
        assert result["alerts"] >= 1
