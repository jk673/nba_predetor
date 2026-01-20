"""
[NBA11-106] Tests for ValidationReporter and report generation.

Tests:
- [AC3] Report generation in JSON, CSV, HTML formats
- Report content validation
- File saving functionality
"""

import json
import pytest
from datetime import datetime, date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
import tempfile
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.schema import Base, GameRecord, TeamRecord
from src.validation.reporter import ValidationReporter, ValidationResult, DailyReport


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
    for game in games:
        db_session.add(game)
    db_session.commit()
    return games


@pytest.fixture
def temp_report_dir():
    """Create temporary directory for reports."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


class TestValidationResult:
    """Tests for ValidationResult dataclass."""

    def test_validation_result_creation(self):
        """Test creating ValidationResult with all fields."""
        result = ValidationResult(
            check_name="test_check",
            status="pass",
            message="Test passed",
            details={"key": "value"},
        )

        assert result.check_name == "test_check"
        assert result.status == "pass"
        assert result.message == "Test passed"
        assert result.details == {"key": "value"}
        assert result.timestamp is not None

    def test_validation_result_to_dict(self):
        """Test ValidationResult serialization."""
        result = ValidationResult(
            check_name="test_check",
            status="fail",
            message="Test failed",
            details={"count": 5},
        )

        data = result.to_dict()

        assert data["check_name"] == "test_check"
        assert data["status"] == "fail"
        assert data["message"] == "Test failed"
        assert data["details"] == {"count": 5}
        assert "timestamp" in data
        assert isinstance(data["timestamp"], str)

    def test_validation_result_without_details(self):
        """Test ValidationResult without details field."""
        result = ValidationResult(
            check_name="simple_check",
            status="pass",
            message="OK",
        )

        assert result.details is None
        data = result.to_dict()
        assert data["details"] is None


class TestDailyReport:
    """Tests for DailyReport dataclass."""

    def test_daily_report_creation(self):
        """Test creating DailyReport."""
        results = [
            ValidationResult(check_name="check1", status="pass", message="OK"),
            ValidationResult(check_name="check2", status="fail", message="Failed"),
        ]
        summary = {"total": 2, "passed": 1, "failed": 1, "overall_status": "fail"}

        report = DailyReport(
            report_date=date(2025, 1, 15),
            generated_at=datetime.utcnow(),
            validation_results=results,
            summary=summary,
        )

        assert report.report_date == date(2025, 1, 15)
        assert len(report.validation_results) == 2
        assert report.summary["overall_status"] == "fail"

    def test_daily_report_to_dict(self):
        """[AC3] Test DailyReport serialization for JSON output."""
        results = [
            ValidationResult(check_name="check1", status="pass", message="OK"),
        ]
        summary = {"total": 1, "passed": 1, "failed": 0, "overall_status": "pass"}

        report = DailyReport(
            report_date=date(2025, 1, 15),
            generated_at=datetime.utcnow(),
            validation_results=results,
            summary=summary,
        )

        data = report.to_dict()

        assert data["report_date"] == "2025-01-15"
        assert "generated_at" in data
        assert len(data["validation_results"]) == 1
        assert data["summary"]["overall_status"] == "pass"


class TestValidationReporter:
    """Tests for ValidationReporter class."""

    def test_reporter_initialization(self, db_session, temp_report_dir):
        """Test ValidationReporter initialization."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)

        assert reporter.session == db_session
        assert reporter.report_dir == temp_report_dir
        assert temp_report_dir.exists()

    def test_run_daily_validation(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test running daily validation generates report."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(
            target_date=target_date, expected_game_count=2, season=2024
        )

        assert report.report_date == target_date
        assert len(report.validation_results) > 0
        assert "overall_status" in report.summary

    def test_run_daily_validation_all_checks(self, db_session, sample_games, temp_report_dir):
        """Test all validation checks are executed."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(
            target_date=target_date, expected_game_count=2, season=2024
        )

        check_names = [r.check_name for r in report.validation_results]

        # Expected checks
        assert "duplicate_check" in check_names
        assert "game_count_check" in check_names
        assert "freshness_check" in check_names
        assert "daily_stats" in check_names

    def test_save_json_report(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test saving report as JSON file."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(target_date=target_date)
        json_path = reporter.save_json_report(report)

        assert json_path.exists()
        assert json_path.suffix == ".json"

        # Verify JSON content
        with open(json_path, "r") as f:
            data = json.load(f)

        assert data["report_date"] == "2025-01-15"
        assert "validation_results" in data
        assert "summary" in data

    def test_save_csv_report(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test saving report as CSV file."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(target_date=target_date)
        csv_path = reporter.save_csv_report(report)

        assert csv_path.exists()
        assert csv_path.suffix == ".csv"

        # Verify CSV content
        with open(csv_path, "r") as f:
            content = f.read()

        # Check header row
        assert "check_name" in content
        assert "status" in content
        assert "message" in content
        assert "timestamp" in content

    def test_save_html_report(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test saving report as HTML file."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(target_date=target_date)
        html_path = reporter.save_html_report(report)

        assert html_path.exists()
        assert html_path.suffix == ".html"

        # Verify HTML content
        with open(html_path, "r") as f:
            content = f.read()

        assert "<!DOCTYPE html>" in content
        assert "Data Validation Report" in content
        assert "2025-01-15" in content

    def test_report_content_includes_required_fields(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test report includes all required fields."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(
            target_date=target_date, expected_game_count=2
        )

        # Required fields in report
        data = report.to_dict()

        # Validation date
        assert "report_date" in data

        # Summary with counts
        summary = data["summary"]
        assert "total" in summary
        assert "passed" in summary
        assert "warned" in summary
        assert "failed" in summary
        assert "overall_status" in summary

    def test_report_status_normal(self, db_session, sample_games, temp_report_dir):
        """Test report shows normal status when all checks pass."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(
            target_date=target_date, expected_game_count=2
        )

        assert report.summary["overall_status"] == "pass"

    def test_report_status_fail(self, db_session, sample_teams, temp_report_dir):
        """Test report shows fail status when expected game count doesn't match.

        Note: Since game_id is primary key, we test failure via game count mismatch.
        """
        target_date = date(2025, 1, 15)
        # Only add one game
        db_session.add(
            GameRecord(
                game_id=9001,
                home_team_id=1,
                away_team_id=2,
                game_date=datetime.combine(target_date, datetime.min.time()),
                season=2024,
                is_completed=True,
                updated_at=datetime.utcnow(),
            )
        )
        db_session.commit()

        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        # Expect 5 games but only 1 exists - should fail
        report = reporter.run_daily_validation(
            target_date=target_date, expected_game_count=5
        )

        assert report.summary["overall_status"] == "fail"
        assert report.summary["failed"] > 0

    def test_custom_filename(self, db_session, sample_games, temp_report_dir):
        """Test saving with custom filename."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(target_date=target_date)

        custom_name = "custom_report.json"
        json_path = reporter.save_json_report(report, filename=custom_name)

        assert json_path.name == custom_name

    def test_checks_config_disabled(self, db_session, sample_games, temp_report_dir):
        """Test disabling specific checks via config."""
        checks_config = {
            "duplicate_games": {"enabled": True},
            "game_count": {"enabled": False},
            "freshness": {"enabled": False},
            "orphaned_records": {"enabled": False},
        }

        reporter = ValidationReporter(
            db_session, report_dir=temp_report_dir, checks_config=checks_config
        )
        target_date = date(2025, 1, 15)

        report = reporter.run_daily_validation(
            target_date=target_date, expected_game_count=2
        )

        check_names = [r.check_name for r in report.validation_results]

        assert "duplicate_check" in check_names
        assert "game_count_check" not in check_names
        assert "freshness_check" not in check_names


class TestReportFormats:
    """Tests for report format details."""

    def test_json_report_is_valid_json(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test JSON report is valid JSON."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        report = reporter.run_daily_validation(target_date=date(2025, 1, 15))
        json_path = reporter.save_json_report(report)

        # Should not raise exception
        with open(json_path, "r") as f:
            data = json.load(f)

        assert isinstance(data, dict)

    def test_csv_report_has_correct_columns(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test CSV report has expected columns."""
        import csv

        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        report = reporter.run_daily_validation(target_date=date(2025, 1, 15))
        csv_path = reporter.save_csv_report(report)

        with open(csv_path, "r") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        assert len(rows) > 0
        assert "check_name" in rows[0]
        assert "status" in rows[0]
        assert "message" in rows[0]
        assert "timestamp" in rows[0]
        assert "details" in rows[0]

    def test_html_report_has_bootstrap(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test HTML report includes Bootstrap CSS."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        report = reporter.run_daily_validation(target_date=date(2025, 1, 15))
        html_path = reporter.save_html_report(report)

        with open(html_path, "r") as f:
            content = f.read()

        assert "bootstrap" in content.lower()

    def test_html_report_has_status_badges(self, db_session, sample_games, temp_report_dir):
        """[AC3] Test HTML report shows status badges."""
        reporter = ValidationReporter(db_session, report_dir=temp_report_dir)
        report = reporter.run_daily_validation(target_date=date(2025, 1, 15))
        html_path = reporter.save_html_report(report)

        with open(html_path, "r") as f:
            content = f.read()

        # Should have badge classes
        assert "badge" in content
        assert "bg-success" in content or "bg-warning" in content or "bg-danger" in content


class TestReportDirectory:
    """Tests for report directory handling."""

    def test_creates_report_directory(self, db_session):
        """Test reporter creates report directory if not exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            report_dir = Path(tmpdir) / "new_dir" / "reports"

            reporter = ValidationReporter(db_session, report_dir=report_dir)

            assert report_dir.exists()

    def test_default_report_directory(self, db_session):
        """Test default report directory."""
        reporter = ValidationReporter(db_session)

        assert reporter.report_dir == Path("reports/validation")
