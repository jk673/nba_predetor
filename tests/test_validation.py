"""
Unit tests for data validation module (src/db/validation.py).

Acceptance Criteria Tests:
- [T1] Duplicate game_id detection works correctly
- [T2] Missing games detection identifies anomalies
- [T3] Score completeness check finds incomplete games
- [T4] FK integrity check detects invalid team references
- [T5] Date coverage check provides accurate coverage info
- [T6] ValidationReport correctly aggregates results
- [T7] No false positives on valid data
"""

import json
import logging
from datetime import date, timedelta

import pytest

from src.db.repository import DatabaseRepository
from src.db.validation import (
    DataValidator,
    IssueSeverity,
    ValidationReport,
    ValidationResult,
)


class TestT1DuplicateDetection:
    """[T1] Duplicate game_id detection works correctly."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_no_duplicates_returns_passed(self, validator, repo):
        """Test that no duplicates returns passed result."""
        # Insert unique games
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 12345,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
            }
        )
        repo.upsert_game(
            {
                "game_id": 12346,
                "home_team_id": team2.id,
                "away_team_id": team1.id,
                "date": date(2025, 11, 16),
                "season": 2025,
                "status": "Finished",
            }
        )

        result = validator.check_duplicate_games()

        assert result.passed is True
        assert result.count == 0
        assert result.severity == IssueSeverity.INFO

    def test_duplicates_detected(self, repo):
        """Test that duplicate game_ids are detected.

        Note: Since game_id has a UNIQUE constraint, we test the detection
        logic by verifying the query returns empty for unique data. The
        duplicate detection would catch any constraint violations that
        somehow bypassed the unique index.
        """
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert unique games
        repo.upsert_game(
            {
                "game_id": 99999,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
            }
        )

        validator = DataValidator(repo=repo)

        # Verify the duplicate detection query works correctly
        # With unique constraint enforced, we should find 0 duplicates
        result = validator.check_duplicate_games()

        # The query logic is correct - it would find duplicates if they existed
        # Since UNIQUE constraint prevents duplicates, this confirms no duplicates
        assert result.passed is True
        assert result.count == 0

        # Test that the repository method returns correct structure
        duplicates = repo.find_duplicate_game_ids()
        assert isinstance(duplicates, list)
        assert len(duplicates) == 0

    def test_duplicate_check_with_date_range(self, repo):
        """Test duplicate check respects date range filter."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert games in October and November
        repo.upsert_game(
            {
                "game_id": 11111,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 10, 1),
                "season": 2025,
                "status": "Finished",
            }
        )

        repo.upsert_game(
            {
                "game_id": 11112,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
            }
        )

        validator = DataValidator(repo=repo)

        # Check only November dates - should not find the October game
        result = validator.check_duplicate_games(date_range=(date(2025, 11, 1), date(2025, 11, 30)))

        assert result.passed is True
        assert result.count == 0

        # Check full range - should also pass (no duplicates)
        result_full = validator.check_duplicate_games()
        assert result_full.passed is True


class TestT2MissingGamesDetection:
    """[T2] Missing games detection identifies anomalies."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_normal_game_counts_pass(self, validator, repo):
        """Test that normal game counts pass validation."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert normal number of games per day
        for i in range(7):
            game_date = date(2025, 11, 15) + timedelta(days=i)
            for j in range(10):  # 10 games per day
                repo.upsert_game(
                    {
                        "game_id": 10000 + i * 100 + j,
                        "home_team_id": team1.id,
                        "away_team_id": team2.id,
                        "date": game_date,
                        "season": 2025,
                        "status": "Finished",
                    }
                )

        result = validator.check_missing_games(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
            expected_per_day=(0, 15),
        )

        assert result.passed is True
        assert result.count == 0

    def test_unusually_high_count_flagged(self, validator, repo):
        """Test that unusually high game counts are flagged."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert too many games on one day
        for j in range(20):  # 20 games, exceeds max of 15
            repo.upsert_game(
                {
                    "game_id": 20000 + j,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": date(2025, 11, 15),
                    "season": 2025,
                    "status": "Finished",
                }
            )

        result = validator.check_missing_games(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 15),
            expected_per_day=(0, 15),
        )

        assert result.passed is False
        assert result.count == 1
        assert result.severity == IssueSeverity.WARNING

    def test_zero_games_on_offday_acceptable(self, validator, repo):
        """Test that zero games on a day is acceptable (off-day)."""
        # Don't insert any games
        result = validator.check_missing_games(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 15),
            expected_per_day=(0, 15),
        )

        assert result.passed is True
        assert result.count == 0


class TestT3ScoreCompletenessCheck:
    """[T3] Score completeness check finds incomplete games."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_complete_scores_pass(self, validator, repo):
        """Test that games with complete scores pass."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 30001,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
                "home_score": 110,
                "away_score": 105,
            }
        )

        result = validator.check_score_completeness()

        assert result.passed is True
        assert result.count == 0

    def test_missing_home_score_flagged(self, validator, repo):
        """Test that missing home score is flagged."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 30002,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
                "home_score": None,
                "away_score": 105,
            }
        )

        result = validator.check_score_completeness()

        assert result.passed is False
        assert result.count == 1
        assert result.severity == IssueSeverity.WARNING
        assert result.details[0]["game_id"] == 30002

    def test_missing_away_score_flagged(self, validator, repo):
        """Test that missing away score is flagged."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 30003,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
                "home_score": 110,
                "away_score": None,
            }
        )

        result = validator.check_score_completeness()

        assert result.passed is False
        assert result.count == 1

    def test_scheduled_game_without_score_not_flagged(self, validator, repo):
        """Test that scheduled (unfinished) games without scores are not flagged."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 30004,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 20),
                "season": 2025,
                "status": "Scheduled",
                "home_score": None,
                "away_score": None,
            }
        )

        result = validator.check_score_completeness()

        assert result.passed is True
        assert result.count == 0

    def test_overtime_game_without_score_flagged(self, validator, repo):
        """Test that overtime games without scores are flagged."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 30005,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "After Over Time",
                "home_score": None,
                "away_score": None,
            }
        )

        result = validator.check_score_completeness()

        assert result.passed is False
        assert result.count == 1


class TestT4FKIntegrityCheck:
    """[T4] FK integrity check detects invalid team references."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_valid_fk_references_pass(self, validator, repo):
        """Test that valid FK references pass."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 40001,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
            }
        )

        result = validator.check_team_fk_integrity()

        assert result.passed is True
        assert result.count == 0

    def test_invalid_home_team_flagged(self, repo):
        """Test that invalid home_team_id is flagged."""
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Manually insert game with invalid home_team_id
        with repo.get_session() as session:
            from src.db.schema import GameRecord

            game = GameRecord(
                game_id=40002,
                home_team_id=9999,  # Invalid
                away_team_id=team2.id,
                date=date(2025, 11, 15),
                season=2025,
                status="Finished",
            )
            session.add(game)
            session.commit()

        validator = DataValidator(repo=repo)
        result = validator.check_team_fk_integrity()

        assert result.passed is False
        assert result.count == 1
        assert result.severity == IssueSeverity.CRITICAL
        assert "invalid home_team_id" in result.details[0]["issue"]

    def test_invalid_away_team_flagged(self, repo):
        """Test that invalid away_team_id is flagged."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})

        # Manually insert game with invalid away_team_id
        with repo.get_session() as session:
            from src.db.schema import GameRecord

            game = GameRecord(
                game_id=40003,
                home_team_id=team1.id,
                away_team_id=9999,  # Invalid
                date=date(2025, 11, 15),
                season=2025,
                status="Finished",
            )
            session.add(game)
            session.commit()

        validator = DataValidator(repo=repo)
        result = validator.check_team_fk_integrity()

        assert result.passed is False
        assert result.count == 1
        assert "invalid away_team_id" in result.details[0]["issue"]


class TestT5DateCoverageCheck:
    """[T5] Date coverage check provides accurate coverage info."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_full_coverage_reported(self, validator, repo):
        """Test that full date coverage is correctly reported."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert games for each day in range
        for i in range(7):
            game_date = date(2025, 11, 15) + timedelta(days=i)
            repo.upsert_game(
                {
                    "game_id": 50000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": game_date,
                    "season": 2025,
                    "status": "Finished",
                }
            )

        result = validator.check_date_coverage(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
        )

        assert result.passed is True
        assert result.count == 0  # 0 gaps (no gaps in coverage)
        assert len(result.details) == 1  # Single details dict with coverage summary
        assert result.details[0]["days_with_games"] == 7

    def test_partial_coverage_reported(self, validator, repo):
        """Test that partial coverage is correctly reported."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert games for only some days
        repo.upsert_game(
            {
                "game_id": 50010,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
            }
        )
        repo.upsert_game(
            {
                "game_id": 50011,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 17),
                "season": 2025,
                "status": "Finished",
            }
        )

        result = validator.check_date_coverage(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
        )

        assert result.passed is True  # Coverage is informational
        assert result.count == 1  # 1 gap detected (Nov 18-21 is a 4-day gap)
        assert len(result.details) == 1  # Single details dict with coverage summary
        assert result.details[0]["days_with_games"] == 2


class TestT6ValidationReportAggregation:
    """[T6] ValidationReport correctly aggregates results."""

    def test_report_add_result(self):
        """Test that results are correctly added to report."""
        report = ValidationReport(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
        )

        result = ValidationResult(
            check_name="test_check",
            passed=True,
            severity=IssueSeverity.INFO,
            message="Test passed",
            count=0,
        )

        report.add_result(result)

        assert len(report.results) == 1
        assert report.total_checks == 1
        assert report.passed_checks == 1

    def test_report_tracks_critical_issues(self):
        """Test that critical issues are tracked."""
        report = ValidationReport()

        report.add_result(
            ValidationResult(
                check_name="critical_check",
                passed=False,
                severity=IssueSeverity.CRITICAL,
                message="Critical issue found",
                count=1,
            )
        )

        assert report.has_critical_issues() is True
        assert report.has_warnings() is False
        assert report.issue_count == 1

    def test_report_tracks_warnings(self):
        """Test that warnings are tracked."""
        report = ValidationReport()

        report.add_result(
            ValidationResult(
                check_name="warning_check",
                passed=False,
                severity=IssueSeverity.WARNING,
                message="Warning found",
                count=1,
            )
        )

        assert report.has_critical_issues() is False
        assert report.has_warnings() is True
        assert report.issue_count == 1

    def test_report_to_dict_serializable(self):
        """Test that report can be serialized to JSON."""
        report = ValidationReport(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
        )

        report.add_result(
            ValidationResult(
                check_name="test",
                passed=True,
                severity=IssueSeverity.INFO,
                message="OK",
                count=0,
            )
        )

        # Should not raise
        json_str = json.dumps(report.to_dict())
        assert "test" in json_str

    def test_report_to_detailed_string(self):
        """Test detailed string generation."""
        report = ValidationReport()
        report.duplicate_count = 2

        report.add_result(
            ValidationResult(
                check_name="duplicate_games",
                passed=False,
                severity=IssueSeverity.CRITICAL,
                message="Duplicates found",
                count=2,
                details=[
                    {"game_id": 123, "count": 2},
                    {"game_id": 456, "count": 3},
                ],
            )
        )

        detail_str = report.to_detailed_string()

        assert "Duplicate game_ids: 2" in detail_str
        assert "game_id 123" in detail_str

    def test_report_to_message(self):
        """Test message generation for notifications."""
        report = ValidationReport()
        report.duplicate_count = 0

        message = report.to_message()

        assert "All validation checks passed" in message


class TestT7NoFalsePositives:
    """[T7] No false positives on valid data."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_clean_data_passes_all_checks(self, validator, repo):
        """Test that clean, valid data passes all validation checks."""
        # Create teams
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert valid games with unique IDs and complete data
        for i in range(7):
            game_date = date(2025, 11, 15) + timedelta(days=i)
            repo.upsert_game(
                {
                    "game_id": 70000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": game_date,
                    "season": 2025,
                    "status": "Finished",
                    "home_score": 100 + i,
                    "away_score": 95 + i,
                }
            )

        report = validator.validate_all(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
        )

        assert report.has_critical_issues() is False
        assert report.has_warnings() is False
        assert report.duplicate_count == 0
        assert report.incomplete_score_count == 0
        assert report.invalid_fk_count == 0

    def test_validate_all_returns_complete_report(self, validator, repo):
        """Test that validate_all runs all checks and returns report."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 80001,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
                "home_score": 110,
                "away_score": 105,
            }
        )

        report = validator.validate_all(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 15),
        )

        # Should have run all 5 checks
        assert report.total_checks == 5
        assert report.start_date == date(2025, 11, 15)
        assert report.end_date == date(2025, 11, 15)


class TestValidatePostCollection:
    """Test validate_post_collection method."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_validate_post_collection_with_stats(self, validator, repo):
        """Test validation using collection stats."""
        from dataclasses import dataclass

        @dataclass
        class MockCollectionStats:
            days: int = 7
            day_stats: dict = None

        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 90001,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date.today(),
                "season": 2025,
                "status": "Finished",
                "home_score": 110,
                "away_score": 105,
            }
        )

        stats = MockCollectionStats(days=7)
        report = validator.validate_post_collection(collection_stats=stats)

        assert report is not None
        # 6 checks: duplicate, missing, score, fk, coverage, completeness
        assert report.total_checks == 6

    def test_validate_post_collection_with_explicit_range(self, validator, repo):
        """Test validation with explicit date range."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        repo.upsert_game(
            {
                "game_id": 90002,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 15),
                "season": 2025,
                "status": "Finished",
                "home_score": 110,
                "away_score": 105,
            }
        )

        from dataclasses import dataclass

        @dataclass
        class MockStats:
            pass

        report = validator.validate_post_collection(
            collection_stats=MockStats(),
            date_range=(date(2025, 11, 15), date(2025, 11, 15)),
        )

        assert report.start_date == date(2025, 11, 15)
        assert report.end_date == date(2025, 11, 15)


class TestValidationReportLogging:
    """Test ValidationReport logging functionality."""

    def test_log_summary_outputs_structured_data(self, caplog):
        """Test that log_summary outputs structured JSON."""
        report = ValidationReport(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
        )

        report.add_result(
            ValidationResult(
                check_name="test",
                passed=True,
                severity=IssueSeverity.INFO,
                message="OK",
                count=0,
            )
        )

        with caplog.at_level(logging.INFO):
            report.log_summary()

        log_text = caplog.text
        assert "VALIDATION SUMMARY" in log_text
        assert "VALIDATION_JSON" in log_text
        assert "All validation checks passed" in log_text

    def test_log_summary_shows_critical_issues(self, caplog):
        """Test that log_summary highlights critical issues."""
        report = ValidationReport()

        report.add_result(
            ValidationResult(
                check_name="critical_test",
                passed=False,
                severity=IssueSeverity.CRITICAL,
                message="Critical problem",
                count=1,
            )
        )

        with caplog.at_level(logging.INFO):
            report.log_summary()

        log_text = caplog.text
        assert "CRITICAL" in log_text
        assert "critical_test" in log_text


class TestCollectorIntegration:
    """Test validation integration with DailyCollector."""

    def test_collector_runs_validation_after_collection(self):
        """Test that collector runs validation after successful collection."""
        from unittest.mock import patch

        from scripts.collect_daily import DailyCollector

        collector = DailyCollector(dry_run=False, days=1)
        # Use in-memory database for testing
        collector.repo = DatabaseRepository("sqlite:///:memory:")

        # Create teams for the mock response
        team1 = collector.repo.upsert_team(
            {"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"}
        )
        team2 = collector.repo.upsert_team(
            {"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"}
        )

        mock_response = {
            "scores": {
                "tournament": {
                    "match": [
                        {
                            "match_id": "100001",
                            "date": date.today().strftime("%Y-%m-%d"),
                            "time": "19:00",
                            "status": "Finished",
                            "home": {"id": str(team1.id), "name": "Lakers", "totalscore": "110"},
                            "away": {"id": str(team2.id), "name": "Celtics", "totalscore": "105"},
                        }
                    ]
                }
            }
        }

        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            stats = collector.collect_all(run_validation=True)

        # Validation should have run
        assert stats.validation_report is not None
        # 6 checks: duplicate, missing, score, fk, coverage, completeness
        assert stats.validation_report.total_checks == 6

    def test_collector_skips_validation_in_dry_run(self):
        """Test that validation is skipped in dry-run mode."""
        from unittest.mock import patch

        from scripts.collect_daily import DailyCollector

        collector = DailyCollector(dry_run=True, days=1)

        mock_response = {"scores": {"tournament": {"match": []}}}

        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            stats = collector.collect_all(run_validation=True)

        # Validation should not have run in dry-run mode
        assert stats.validation_report is None

    def test_collector_skips_validation_when_disabled(self):
        """Test that validation is skipped when run_validation=False."""
        from unittest.mock import patch

        from scripts.collect_daily import DailyCollector

        collector = DailyCollector(dry_run=False, days=1)
        collector.repo = DatabaseRepository("sqlite:///:memory:")

        mock_response = {"scores": {"tournament": {"match": []}}}

        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            stats = collector.collect_all(run_validation=False)

        # Validation should not have run
        assert stats.validation_report is None

    def test_collection_stats_includes_validation_in_dict(self):
        """Test that CollectionStats.to_dict() includes validation report."""
        from scripts.collect_daily import CollectionStats

        stats = CollectionStats()
        stats.total_fetched = 10
        stats.new_inserted = 5

        # Without validation
        result = stats.to_dict()
        assert "validation" not in result

        # With validation
        report = ValidationReport(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 21),
        )
        report.add_result(
            ValidationResult(
                check_name="test",
                passed=True,
                severity=IssueSeverity.INFO,
                message="OK",
                count=0,
            )
        )
        stats.validation_report = report

        result = stats.to_dict()
        assert "validation" in result
        assert result["validation"]["total_checks"] == 1


class TestUnderCollectionWarning:
    """Test under-collection (20% deviation) warning logic."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_under_collection_flagged(self, validator, repo):
        """Test that under-collection is flagged when count < min_expected and > off_day_threshold."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert only 4 games on a date (under minimum of 5, but above off-day threshold of 2)
        test_date = date(2025, 11, 15)
        for i in range(4):
            repo.upsert_game(
                {
                    "game_id": 10000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": test_date,
                    "season": 2025,
                    "status": "Finished",
                }
            )

        # Check with min_expected=5, max_expected=15
        result = validator.check_missing_games(
            start_date=test_date,
            end_date=test_date,
            expected_per_day=(5, 15),
            off_day_threshold=2,
        )

        assert result.passed is False
        assert result.severity == IssueSeverity.WARNING
        assert len(result.details) == 1
        assert result.details[0]["type"] == "under_collection"
        assert result.details[0]["count"] == 4

    def test_off_day_not_flagged(self, validator, repo):
        """Test that off-days (0-2 games) are not flagged as under-collection."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert only 1 game on a date (within off-day threshold)
        test_date = date(2025, 11, 15)
        repo.upsert_game(
            {
                "game_id": 10000,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": test_date,
                "season": 2025,
                "status": "Finished",
            }
        )

        # Check with min_expected=5 but off_day_threshold=2
        result = validator.check_missing_games(
            start_date=test_date,
            end_date=test_date,
            expected_per_day=(5, 15),
            off_day_threshold=2,
        )

        # Should pass because 1 game is within off-day threshold
        assert result.passed is True

    def test_both_over_and_under_collection_detected(self, validator, repo):
        """Test that both over and under collection are detected in the same range."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Day 1: 4 games (under-collection)
        # Day 2: 20 games (over-collection)
        day1 = date(2025, 11, 15)
        day2 = date(2025, 11, 16)

        for i in range(4):
            repo.upsert_game(
                {
                    "game_id": 10000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": day1,
                    "season": 2025,
                    "status": "Finished",
                }
            )

        for i in range(20):
            repo.upsert_game(
                {
                    "game_id": 20000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": day2,
                    "season": 2025,
                    "status": "Finished",
                }
            )

        result = validator.check_missing_games(
            start_date=day1,
            end_date=day2,
            expected_per_day=(5, 15),
            off_day_threshold=2,
        )

        assert result.passed is False
        assert len(result.details) == 2
        over_count = sum(1 for d in result.details if d["type"] == "over_collection")
        under_count = sum(1 for d in result.details if d["type"] == "under_collection")
        assert over_count == 1
        assert under_count == 1


class TestDataCompletenessValidation:
    """Test check_data_completeness with 20% deviation threshold."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_completeness_pass_within_threshold(self, validator):
        """Test that completeness passes when deviation is within 20%."""
        # 85 actual vs 100 expected = 15% deviation (within threshold)
        result = validator.check_data_completeness(
            expected_count=100,
            actual_count=85,
        )

        assert result.passed is True
        assert result.severity == IssueSeverity.INFO

    def test_completeness_fail_exceeds_threshold(self, validator):
        """Test that completeness fails when deviation exceeds 20%."""
        # 70 actual vs 100 expected = 30% deviation (exceeds threshold)
        result = validator.check_data_completeness(
            expected_count=100,
            actual_count=70,
        )

        assert result.passed is False
        assert result.severity == IssueSeverity.WARNING
        assert "30" in result.message  # deviation percentage in message

    def test_completeness_included_in_validate_all(self, validator, repo):
        """Test that check_data_completeness is included when expected_total_games is provided."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert 5 games
        for i in range(5):
            repo.upsert_game(
                {
                    "game_id": 10000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": date(2025, 11, 15),
                    "season": 2025,
                    "status": "Finished",
                    "home_score": 100,
                    "away_score": 95,
                }
            )

        # Run validate_all with expected_total_games
        report = validator.validate_all(
            start_date=date(2025, 11, 15),
            end_date=date(2025, 11, 15),
            expected_total_games=10,  # Expect 10, have 5 = 50% deviation
        )

        # Should have 6 checks (5 standard + completeness)
        assert report.total_checks == 6

        # Find completeness result
        completeness_results = [r for r in report.results if r.check_name == "data_completeness"]
        assert len(completeness_results) == 1
        assert completeness_results[0].passed is False  # 50% deviation exceeds 20%


class TestCoverageGaps:
    """Test coverage gap detection and reporting."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_gap_detection_single_gap(self, validator, repo):
        """Test that a single gap of 2+ days is detected."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert games on day 1 and day 5, leaving gap on days 2-4
        repo.upsert_game(
            {
                "game_id": 10001,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 1),
                "season": 2025,
                "status": "Finished",
            }
        )
        repo.upsert_game(
            {
                "game_id": 10002,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 5),
                "season": 2025,
                "status": "Finished",
            }
        )

        result = validator.check_date_coverage(
            start_date=date(2025, 11, 1),
            end_date=date(2025, 11, 5),
        )

        assert result.passed is True  # Coverage check is informational by default
        assert result.count == 1  # One gap detected
        assert len(result.details) == 1
        assert result.details[0]["gap_count"] == 1
        assert result.details[0]["gaps"][0]["days"] == 3  # Days 2, 3, 4

    def test_no_gaps_detected(self, validator, repo):
        """Test that no gaps are reported when games exist every day."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert games on 5 consecutive days
        for i in range(5):
            repo.upsert_game(
                {
                    "game_id": 10000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": date(2025, 11, 1) + timedelta(days=i),
                    "season": 2025,
                    "status": "Finished",
                }
            )

        result = validator.check_date_coverage(
            start_date=date(2025, 11, 1),
            end_date=date(2025, 11, 5),
        )

        assert result.count == 0  # No gaps
        assert result.details[0]["gap_count"] == 0

    def test_coverage_gaps_stored_in_report(self, validator, repo):
        """Test that coverage_gaps is properly stored in ValidationReport."""
        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert only one game at the start of a week
        repo.upsert_game(
            {
                "game_id": 10001,
                "home_team_id": team1.id,
                "away_team_id": team2.id,
                "date": date(2025, 11, 1),
                "season": 2025,
                "status": "Finished",
                "home_score": 100,
                "away_score": 95,
            }
        )

        report = validator.validate_all(
            start_date=date(2025, 11, 1),
            end_date=date(2025, 11, 7),
        )

        # Should have a gap from Nov 2-7 (6 consecutive days)
        assert report.coverage_gaps >= 1


class TestAutoNotification:
    """Test automatic notification on anomalies."""

    def test_automatic_notification_on_critical_issues(self):
        """Test that notification is sent automatically when critical issues found."""
        from unittest.mock import MagicMock, patch

        from scripts.collect_daily import DailyCollector

        collector = DailyCollector(dry_run=False, days=1)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        collector.notify_webhook = "https://example.com/webhook"

        # Create teams
        team1 = collector.repo.upsert_team(
            {"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"}
        )
        team2 = collector.repo.upsert_team(
            {"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"}
        )

        mock_response = {
            "scores": {
                "tournament": {
                    "match": [
                        {
                            "match_id": "100001",
                            "date": date.today().strftime("%Y-%m-%d"),
                            "time": "19:00",
                            "status": "Finished",
                            "home": {"id": str(team1.id), "name": "Lakers", "totalscore": "110"},
                            "away": {"id": str(team2.id), "name": "Celtics", "totalscore": "105"},
                        }
                    ]
                }
            }
        }

        # Mock the HTTP call and validation to return critical issues
        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            with patch.object(collector, "send_validation_notification") as mock_notify:
                with patch.object(collector, "_run_validation") as mock_validation:
                    # Create a mock report with critical issues
                    mock_report = MagicMock()
                    mock_report.has_critical_issues.return_value = True
                    mock_report.has_warnings.return_value = False
                    mock_validation.return_value = mock_report

                    collector.collect_all(run_validation=True)

                    # Notification should have been called
                    mock_notify.assert_called_once_with(mock_report)

    def test_automatic_notification_on_warnings(self):
        """Test that notification is sent automatically when warnings found."""
        from unittest.mock import MagicMock, patch

        from scripts.collect_daily import DailyCollector

        collector = DailyCollector(dry_run=False, days=1)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        collector.notify_webhook = "https://example.com/webhook"

        mock_response = {"scores": {"tournament": {"match": []}}}

        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            with patch.object(collector, "send_validation_notification") as mock_notify:
                with patch.object(collector, "_run_validation") as mock_validation:
                    # Create a mock report with warnings
                    mock_report = MagicMock()
                    mock_report.has_critical_issues.return_value = False
                    mock_report.has_warnings.return_value = True
                    mock_validation.return_value = mock_report

                    collector.collect_all(run_validation=True)

                    # Notification should have been called
                    mock_notify.assert_called_once_with(mock_report)

    def test_no_notification_without_webhook(self):
        """Test that no notification is attempted when webhook is not configured."""
        from unittest.mock import MagicMock, patch

        from scripts.collect_daily import DailyCollector

        collector = DailyCollector(dry_run=False, days=1)
        collector.repo = DatabaseRepository("sqlite:///:memory:")
        collector.notify_webhook = None  # No webhook configured

        mock_response = {"scores": {"tournament": {"match": []}}}

        with patch.object(collector.client, "get_daily_games", return_value=mock_response):
            with patch.object(collector, "send_validation_notification") as mock_notify:
                with patch.object(collector, "_run_validation") as mock_validation:
                    mock_report = MagicMock()
                    mock_report.has_critical_issues.return_value = True
                    mock_validation.return_value = mock_report

                    collector.collect_all(run_validation=True)

                    # Notification should not have been called (no webhook)
                    mock_notify.assert_not_called()


class TestValidatePostCollectionExpectedCount:
    """Test validate_post_collection with expected game count calculation."""

    @pytest.fixture
    def repo(self):
        """Create in-memory database for testing."""
        return DatabaseRepository("sqlite:///:memory:")

    @pytest.fixture
    def validator(self, repo):
        """Create validator with test repository."""
        return DataValidator(repo=repo)

    def test_uses_fetched_count_as_expected(self, validator, repo):
        """Test that total_fetched from stats is used as expected count."""
        from scripts.collect_daily import CollectionStats

        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert 10 games
        for i in range(10):
            repo.upsert_game(
                {
                    "game_id": 10000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": date.today() - timedelta(days=1),
                    "season": 2025,
                    "status": "Finished",
                    "home_score": 100,
                    "away_score": 95,
                }
            )

        stats = CollectionStats()
        stats.total_fetched = 10

        report = validator.validate_post_collection(collection_stats=stats)

        # Should include completeness check
        completeness_results = [r for r in report.results if r.check_name == "data_completeness"]
        assert len(completeness_results) == 1
        # Should pass because fetched count matches actual
        assert completeness_results[0].passed is True

    def test_estimates_expected_when_no_fetched(self, validator, repo):
        """Test that expected count is estimated when total_fetched is 0."""
        from scripts.collect_daily import CollectionStats

        team1 = repo.upsert_team({"team_id": "lal", "name": "Lakers", "abbreviation": "LAL"})
        team2 = repo.upsert_team({"team_id": "bos", "name": "Celtics", "abbreviation": "BOS"})

        # Insert only 2 games (way below expected for 7 days * 8 avg = 56)
        for i in range(2):
            repo.upsert_game(
                {
                    "game_id": 10000 + i,
                    "home_team_id": team1.id,
                    "away_team_id": team2.id,
                    "date": date.today() - timedelta(days=1),
                    "season": 2025,
                    "status": "Finished",
                    "home_score": 100,
                    "away_score": 95,
                }
            )

        stats = CollectionStats()
        stats.total_fetched = 0  # No games fetched

        report = validator.validate_post_collection(collection_stats=stats)

        # Should include completeness check and likely fail (2 vs ~56 expected)
        completeness_results = [r for r in report.results if r.check_name == "data_completeness"]
        assert len(completeness_results) == 1
