"""
Data validation module for NBA database integrity checks.

Provides comprehensive validation of data quality including:
- Duplicate game detection
- Missing games detection
- Score completeness verification
- Foreign key integrity checks
- Date range coverage validation

Usage:
    from src.db.validation import DataValidator

    validator = DataValidator()
    report = validator.validate_all(start_date, end_date)

    if report.has_critical_issues():
        # Handle critical issues
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import Any

from .repository import DatabaseRepository
from .schema import GameRecord, TeamRecord

logger = logging.getLogger(__name__)


class IssueSeverity(Enum):
    """Severity levels for validation issues."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class ValidationIssue:
    """Represents a single validation issue found during checks."""

    check_name: str
    severity: IssueSeverity
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert issue to dictionary for logging/serialization."""
        return {
            "check_name": self.check_name,
            "severity": self.severity.value,
            "message": self.message,
            "details": self.details,
        }


@dataclass
class ValidationResult:
    """Result of a single validation check."""

    check_name: str
    passed: bool
    severity: IssueSeverity
    message: str
    count: int = 0
    details: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert result to dictionary for logging/serialization."""
        return {
            "check_name": self.check_name,
            "passed": self.passed,
            "severity": self.severity.value,
            "message": self.message,
            "count": self.count,
            "details": self.details,
        }


@dataclass
class ValidationReport:
    """Comprehensive validation report containing all check results."""

    start_date: date | None = None
    end_date: date | None = None
    results: list[ValidationResult] = field(default_factory=list)
    issues: list[ValidationIssue] = field(default_factory=list)
    duplicate_count: int = 0
    missing_count: int = 0
    incomplete_score_count: int = 0
    invalid_fk_count: int = 0
    coverage_gaps: int = 0

    def add_result(self, result: ValidationResult) -> None:
        """Add a validation result to the report."""
        self.results.append(result)
        if not result.passed:
            issue = ValidationIssue(
                check_name=result.check_name,
                severity=result.severity,
                message=result.message,
                details={"count": result.count, "items": result.details},
            )
            self.issues.append(issue)

    def has_critical_issues(self) -> bool:
        """Check if any critical issues were found."""
        return any(issue.severity == IssueSeverity.CRITICAL for issue in self.issues)

    def has_warnings(self) -> bool:
        """Check if any warning issues were found."""
        return any(issue.severity == IssueSeverity.WARNING for issue in self.issues)

    @property
    def issue_count(self) -> int:
        """Total number of issues found."""
        return len(self.issues)

    @property
    def total_checks(self) -> int:
        """Total number of checks run."""
        return len(self.results)

    @property
    def passed_checks(self) -> int:
        """Number of checks that passed."""
        return sum(1 for r in self.results if r.passed)

    def to_dict(self) -> dict[str, Any]:
        """Convert report to dictionary for logging/serialization."""
        return {
            "start_date": self.start_date.isoformat() if self.start_date else None,
            "end_date": self.end_date.isoformat() if self.end_date else None,
            "total_checks": self.total_checks,
            "passed_checks": self.passed_checks,
            "has_critical": self.has_critical_issues(),
            "has_warnings": self.has_warnings(),
            "duplicate_count": self.duplicate_count,
            "missing_count": self.missing_count,
            "incomplete_score_count": self.incomplete_score_count,
            "invalid_fk_count": self.invalid_fk_count,
            "coverage_gaps": self.coverage_gaps,
            "results": [r.to_dict() for r in self.results],
            "issues": [i.to_dict() for i in self.issues],
        }

    def to_detailed_string(self) -> str:
        """Generate detailed string representation for notifications."""
        lines = []

        if self.duplicate_count > 0:
            lines.append(f"Duplicate game_ids: {self.duplicate_count}")
            dup_results = [r for r in self.results if r.check_name == "duplicate_games"]
            if dup_results and dup_results[0].details:
                for detail in dup_results[0].details[:5]:  # First 5
                    lines.append(
                        f"  - game_id {detail.get('game_id')} ({detail.get('count')} occurrences)"
                    )

        if self.incomplete_score_count > 0:
            lines.append(f"\nIncomplete scores: {self.incomplete_score_count}")
            score_results = [r for r in self.results if r.check_name == "score_completeness"]
            if score_results and score_results[0].details:
                for detail in score_results[0].details[:5]:
                    lines.append(f"  - game_id {detail.get('game_id')} on {detail.get('date')}")

        if self.invalid_fk_count > 0:
            lines.append(f"\nInvalid team references: {self.invalid_fk_count}")

        if self.coverage_gaps > 0:
            lines.append(f"\nDate coverage gaps: {self.coverage_gaps}")

        if not lines:
            lines.append("All validation checks passed.")

        if self.has_critical_issues():
            lines.append("\nAction Required: Investigate and fix critical issues")

        return "\n".join(lines)

    def to_message(self) -> str:
        """Generate a notification message from the report."""
        return self.to_detailed_string()

    def log_summary(self) -> None:
        """Log a structured summary of the validation report."""
        logger.info("=" * 60)
        logger.info("VALIDATION SUMMARY")
        logger.info("=" * 60)
        if self.start_date and self.end_date:
            logger.info(f"Date range: {self.start_date} to {self.end_date}")
        logger.info(f"Total checks run:        {self.total_checks}")
        logger.info(f"Checks passed:           {self.passed_checks}")
        logger.info(f"Duplicate games:         {self.duplicate_count}")
        logger.info(f"Incomplete scores:       {self.incomplete_score_count}")
        logger.info(f"Invalid FK refs:         {self.invalid_fk_count}")
        logger.info(f"Coverage gaps:           {self.coverage_gaps}")
        logger.info("-" * 60)

        if self.has_critical_issues():
            logger.error("🚨 CRITICAL issues found!")
            for issue in self.issues:
                if issue.severity == IssueSeverity.CRITICAL:
                    logger.error(f"  [{issue.check_name}] {issue.message}")
        elif self.has_warnings():
            logger.warning("⚠️ Warning issues found")
            for issue in self.issues:
                if issue.severity == IssueSeverity.WARNING:
                    logger.warning(f"  [{issue.check_name}] {issue.message}")
        else:
            logger.info("✅ All validation checks passed")

        logger.info("=" * 60)

        # Structured JSON log for machine parsing
        logger.info(f"VALIDATION_JSON: {json.dumps(self.to_dict())}")


class DataValidator:
    """
    Validates data quality in the NBA database.

    Provides comprehensive validation checks for:
    - Duplicate game_id detection
    - Missing games in date range
    - Score completeness for finished games
    - Foreign key integrity for team references
    - Date range coverage

    Example:
        validator = DataValidator()
        report = validator.validate_all(
            start_date=date(2025, 11, 1),
            end_date=date(2025, 11, 7)
        )
        if report.has_critical_issues():
            # Handle issues
    """

    # Completed game statuses
    COMPLETED_STATUSES = frozenset({"Finished", "After Over Time"})

    def __init__(self, repo: DatabaseRepository | None = None):
        """
        Initialize the data validator.

        Args:
            repo: Database repository instance. If None, creates a new one.
        """
        self.repo = repo or DatabaseRepository()

    def check_duplicate_games(
        self, date_range: tuple[date, date] | None = None
    ) -> ValidationResult:
        """
        Check for duplicate game_ids in the database.

        Args:
            date_range: Optional (start_date, end_date) tuple to limit search

        Returns:
            ValidationResult with duplicate count and details
        """
        logger.info("Running duplicate game check...")

        # Use repository method
        duplicates = self.repo.find_duplicate_game_ids(date_range)
        duplicate_count = len(duplicates)

        if duplicate_count > 0:
            details = [{"game_id": gid, "count": cnt} for gid, cnt in duplicates]
            result = ValidationResult(
                check_name="duplicate_games",
                passed=False,
                severity=IssueSeverity.CRITICAL,
                message=f"Found {duplicate_count} duplicate game_ids",
                count=duplicate_count,
                details=details,
            )
            logger.error(f"🚨 Duplicate check FAILED: {duplicate_count} duplicate game_ids found")
            for gid, cnt in duplicates[:5]:  # Log first 5
                logger.error(f"  - game_id {gid} appears {cnt} times")
        else:
            result = ValidationResult(
                check_name="duplicate_games",
                passed=True,
                severity=IssueSeverity.INFO,
                message="No duplicate game_ids found",
                count=0,
            )
            logger.info("✅ Duplicate check: 0 duplicates found")

        return result

    def check_missing_games(
        self,
        start_date: date,
        end_date: date,
        expected_per_day: tuple[int, int] = (0, 15),
        off_day_threshold: int = 2,
    ) -> ValidationResult:
        """
        Check for potential missing games in date range.

        Detects both over-collection (unusually high counts) and under-collection
        (counts below minimum expected, excluding off-days).

        Args:
            start_date: Start of date range
            end_date: End of date range
            expected_per_day: (min, max) expected games per day during season
            off_day_threshold: Days with this many games or fewer are considered off-days (default: 2)

        Returns:
            ValidationResult with missing game analysis
        """
        logger.info(f"Running missing games check for {start_date} to {end_date}...")

        # Use repository method
        games_by_date = self.repo.get_games_date_range_summary(start_date, end_date)
        min_expected, max_expected = expected_per_day

        anomalies = []
        current_date = start_date
        while current_date <= end_date:
            count = games_by_date.get(current_date, 0)

            # Flag dates with unusually high game counts (data quality issue)
            if count > max_expected:
                anomalies.append(
                    {
                        "date": current_date.isoformat(),
                        "count": count,
                        "expected_min": min_expected,
                        "expected_max": max_expected,
                        "issue": f"Over-collection: {count} games (expected max {max_expected})",
                        "type": "over_collection",
                    }
                )
            # Flag dates with under-collection (below minimum, but not off-days)
            # Off-days are allowed to have 0-2 games
            elif count < min_expected and count > off_day_threshold:
                # This is a partial collection - not an off-day but below expected
                anomalies.append(
                    {
                        "date": current_date.isoformat(),
                        "count": count,
                        "expected_min": min_expected,
                        "expected_max": max_expected,
                        "issue": f"Under-collection: {count} games (expected min {min_expected})",
                        "type": "under_collection",
                    }
                )

            current_date += timedelta(days=1)

        if anomalies:
            over_count = sum(1 for a in anomalies if a.get("type") == "over_collection")
            under_count = sum(1 for a in anomalies if a.get("type") == "under_collection")
            result = ValidationResult(
                check_name="missing_games",
                passed=False,
                severity=IssueSeverity.WARNING,
                message=f"Found {len(anomalies)} date anomalies ({over_count} over, {under_count} under)",
                count=len(anomalies),
                details=anomalies,
            )
            logger.warning(f"⚠️ Missing games check WARNING: {len(anomalies)} anomalies")
            for anomaly in anomalies[:3]:
                logger.warning(
                    f"  - {anomaly['date']}: {anomaly['count']} games ({anomaly['issue']})"
                )
        else:
            result = ValidationResult(
                check_name="missing_games",
                passed=True,
                severity=IssueSeverity.INFO,
                message="Game counts within expected ranges",
                count=0,
            )
            logger.info("✅ Missing games check: All dates within expected ranges")

        return result

    def check_data_completeness(
        self,
        expected_count: int,
        actual_count: int | None = None,
        date_range: tuple[date, date] | None = None,
        deviation_threshold: float = 0.20,
    ) -> ValidationResult:
        """
        Compare expected game count vs actual collected count.

        This check verifies that the number of collected games matches
        expected count within a tolerance threshold.

        Args:
            expected_count: Expected number of games to have collected
            actual_count: Actual count (if None, queries database)
            date_range: Date range to count games from (required if actual_count is None)
            deviation_threshold: Maximum allowed deviation (default: 20%)

        Returns:
            ValidationResult with completeness analysis
        """
        logger.info("Running data completeness check...")

        # Get actual count from database if not provided
        if actual_count is None:
            if date_range is None:
                raise ValueError("date_range is required when actual_count is not provided")
            start_date, end_date = date_range
            games_by_date = self.repo.get_games_date_range_summary(start_date, end_date)
            actual_count = sum(games_by_date.values())

        # Calculate deviation
        if expected_count > 0:
            deviation = abs(actual_count - expected_count) / expected_count
        else:
            deviation = 0.0 if actual_count == 0 else 1.0

        details = {
            "expected_count": expected_count,
            "actual_count": actual_count,
            "deviation": round(deviation * 100, 2),
            "threshold": round(deviation_threshold * 100, 2),
        }

        if deviation > deviation_threshold:
            result = ValidationResult(
                check_name="data_completeness",
                passed=False,
                severity=IssueSeverity.WARNING,
                message=(
                    f"Data completeness deviation {deviation * 100:.1f}% exceeds "
                    f"threshold {deviation_threshold * 100:.0f}%"
                ),
                count=abs(actual_count - expected_count),
                details=[details],
            )
            logger.warning(
                f"⚠️ Completeness check WARNING: Expected {expected_count}, "
                f"got {actual_count} ({deviation * 100:.1f}% deviation)"
            )
        else:
            result = ValidationResult(
                check_name="data_completeness",
                passed=True,
                severity=IssueSeverity.INFO,
                message=f"Data completeness within threshold ({deviation * 100:.1f}% deviation)",
                count=0,
                details=[details],
            )
            logger.info(
                f"✅ Completeness check: {actual_count}/{expected_count} games "
                f"({deviation * 100:.1f}% deviation)"
            )

        return result

    def check_score_completeness(
        self, date_range: tuple[date, date] | None = None
    ) -> ValidationResult:
        """
        Check for completed games with missing scores.

        Args:
            date_range: Optional (start_date, end_date) tuple to limit search

        Returns:
            ValidationResult with incomplete game details
        """
        logger.info("Running score completeness check...")

        # Use repository method
        incomplete_games = self.repo.find_incomplete_games(date_range)
        incomplete_count = len(incomplete_games)

        if incomplete_count > 0:
            details = [
                {
                    "game_id": g.game_id,
                    "date": g.date.isoformat() if g.date else None,
                    "status": g.status,
                    "home_score": g.home_score,
                    "away_score": g.away_score,
                }
                for g in incomplete_games[:20]  # Limit details
            ]
            result = ValidationResult(
                check_name="score_completeness",
                passed=False,
                severity=IssueSeverity.WARNING,
                message=f"Found {incomplete_count} finished games with missing scores",
                count=incomplete_count,
                details=details,
            )
            logger.warning(f"⚠️ Score completeness WARNING: {incomplete_count} incomplete games")
            for g in incomplete_games[:3]:
                logger.warning(f"  - game_id {g.game_id} on {g.date}: missing score data")
        else:
            result = ValidationResult(
                check_name="score_completeness",
                passed=True,
                severity=IssueSeverity.INFO,
                message="All finished games have complete scores",
                count=0,
            )
            logger.info("✅ Score completeness check: All finished games have scores")

        return result

    def check_team_fk_integrity(
        self, date_range: tuple[date, date] | None = None
    ) -> ValidationResult:
        """
        Check for games with invalid team_id references.

        Args:
            date_range: Optional (start_date, end_date) tuple to limit search

        Returns:
            ValidationResult with FK violation details
        """
        logger.info("Running team FK integrity check...")

        invalid_games = self._find_invalid_team_references(date_range)
        invalid_count = len(invalid_games)

        if invalid_count > 0:
            details = [
                {
                    "game_id": g["game_id"],
                    "home_team_id": g["home_team_id"],
                    "away_team_id": g["away_team_id"],
                    "issue": g["issue"],
                }
                for g in invalid_games[:20]
            ]
            result = ValidationResult(
                check_name="team_fk_integrity",
                passed=False,
                severity=IssueSeverity.CRITICAL,
                message=f"Found {invalid_count} games with invalid team references",
                count=invalid_count,
                details=details,
            )
            logger.error(f"🚨 FK integrity FAILED: {invalid_count} invalid team references")
        else:
            result = ValidationResult(
                check_name="team_fk_integrity",
                passed=True,
                severity=IssueSeverity.INFO,
                message="All team references are valid",
                count=0,
            )
            logger.info("✅ FK integrity check: All team references valid")

        return result

    def check_date_coverage(
        self,
        start_date: date,
        end_date: date,
        min_coverage_pct: float = 0.0,
    ) -> ValidationResult:
        """
        Verify that all dates in range have been checked for games.

        Calculates coverage gaps (consecutive days without any games that
        might indicate missing data collection).

        Args:
            start_date: Start of expected date range
            end_date: End of expected date range
            min_coverage_pct: Minimum coverage percentage required (0.0 = informational only)

        Returns:
            ValidationResult with coverage analysis including gaps
        """
        logger.info(f"Running date coverage check for {start_date} to {end_date}...")

        # Use repository method
        games_by_date = self.repo.get_games_date_range_summary(start_date, end_date)
        total_days = (end_date - start_date).days + 1
        days_with_games = len([d for d, c in games_by_date.items() if c > 0])

        # Calculate coverage percentage
        coverage_pct = (days_with_games / total_days * 100) if total_days > 0 else 0.0

        # Identify coverage gaps (consecutive days without games)
        gaps = []
        current_date = start_date
        gap_start = None
        gap_length = 0

        while current_date <= end_date:
            count = games_by_date.get(current_date, 0)
            if count == 0:
                if gap_start is None:
                    gap_start = current_date
                gap_length += 1
            else:
                if gap_start is not None and gap_length >= 2:
                    # Only report gaps of 2+ consecutive days as potential issues
                    gaps.append(
                        {
                            "start": gap_start.isoformat(),
                            "end": (current_date - timedelta(days=1)).isoformat(),
                            "days": gap_length,
                        }
                    )
                gap_start = None
                gap_length = 0
            current_date += timedelta(days=1)

        # Check for trailing gap
        if gap_start is not None and gap_length >= 2:
            gaps.append(
                {
                    "start": gap_start.isoformat(),
                    "end": end_date.isoformat(),
                    "days": gap_length,
                }
            )

        # Build coverage info
        details = {
            "total_days": total_days,
            "days_with_games": days_with_games,
            "coverage_pct": round(coverage_pct, 1),
            "gaps": gaps,
            "gap_count": len(gaps),
        }

        # Determine if coverage check passes
        passed = True
        severity = IssueSeverity.INFO

        if min_coverage_pct > 0 and coverage_pct < min_coverage_pct:
            passed = False
            severity = IssueSeverity.WARNING

        result = ValidationResult(
            check_name="date_coverage",
            passed=passed,
            severity=severity,
            message=f"Coverage: {days_with_games}/{total_days} days ({coverage_pct:.1f}%), {len(gaps)} gaps",
            count=len(gaps),  # Report gap count
            details=[details],
        )

        if gaps:
            logger.info(
                f"📊 Date coverage: {days_with_games}/{total_days} days, {len(gaps)} gap(s) detected"
            )
            for gap in gaps[:3]:
                logger.info(f"  - Gap: {gap['start']} to {gap['end']} ({gap['days']} days)")
        else:
            logger.info(
                f"✅ Date coverage: {days_with_games}/{total_days} days have games recorded"
            )

        return result

    def validate_all(
        self,
        start_date: date | None = None,
        end_date: date | None = None,
        expected_games_per_day: tuple[int, int] = (0, 15),
        expected_total_games: int | None = None,
    ) -> ValidationReport:
        """
        Run all validation checks and return comprehensive report.

        Args:
            start_date: Start of date range (default: 7 days ago)
            end_date: End of date range (default: today)
            expected_games_per_day: (min, max) expected games per day
            expected_total_games: Expected total games for completeness check (optional)

        Returns:
            ValidationReport with all check results
        """
        # Default to last 7 days if not specified
        if end_date is None:
            end_date = date.today()
        if start_date is None:
            start_date = end_date - timedelta(days=7)

        date_range = (start_date, end_date)

        report = ValidationReport(start_date=start_date, end_date=end_date)

        logger.info(f"Starting validation for date range: {start_date} to {end_date}")

        # 1. Duplicate check (CRITICAL)
        dup_result = self.check_duplicate_games(date_range)
        report.add_result(dup_result)
        report.duplicate_count = dup_result.count

        # 2. Missing games check (WARNING)
        missing_result = self.check_missing_games(start_date, end_date, expected_games_per_day)
        report.add_result(missing_result)
        report.missing_count = missing_result.count

        # 3. Score completeness check (WARNING)
        score_result = self.check_score_completeness(date_range)
        report.add_result(score_result)
        report.incomplete_score_count = score_result.count

        # 4. FK integrity check (CRITICAL)
        fk_result = self.check_team_fk_integrity(date_range)
        report.add_result(fk_result)
        report.invalid_fk_count = fk_result.count

        # 5. Date coverage check (INFO) - now tracks gaps
        coverage_result = self.check_date_coverage(start_date, end_date)
        report.add_result(coverage_result)
        report.coverage_gaps = coverage_result.count  # Gap count

        # 6. Data completeness check (WARNING) - only if expected count provided
        if expected_total_games is not None:
            completeness_result = self.check_data_completeness(
                expected_count=expected_total_games,
                date_range=date_range,
            )
            report.add_result(completeness_result)

        report.log_summary()
        return report

    def validate_post_collection(
        self,
        collection_stats: Any,
        date_range: tuple[date, date] | None = None,
        expected_games_per_day: int = 8,
    ) -> ValidationReport:
        """
        Run validation specifically designed for post-collection verification.

        This is a convenience method that uses collection stats to determine
        the appropriate date range and validation parameters. It calculates
        the expected total games based on days collected and average games per day.

        Args:
            collection_stats: CollectionStats object from collection run
            date_range: Optional explicit date range override
            expected_games_per_day: Average expected games per day during NBA season (default: 8)

        Returns:
            ValidationReport with all check results
        """
        # Determine date range from collection stats if not provided
        if date_range is None:
            end_date = date.today()
            # Infer days from collection stats if available
            days = getattr(collection_stats, "days", 7)
            if hasattr(collection_stats, "day_stats") and collection_stats.day_stats:
                days = len(collection_stats.day_stats)
            start_date = end_date - timedelta(days=days)
        else:
            start_date, end_date = date_range
            days = (end_date - start_date).days + 1

        # Calculate expected total games based on collection stats
        # Use actual fetched count as reference if available
        expected_total = None
        if hasattr(collection_stats, "total_fetched") and collection_stats.total_fetched > 0:
            # Use the fetched count as the expected count for validation
            expected_total = collection_stats.total_fetched
        else:
            # Estimate based on days and average games per day
            expected_total = days * expected_games_per_day

        return self.validate_all(
            start_date=start_date,
            end_date=end_date,
            expected_total_games=expected_total,
        )

    # ===== Private helper methods =====

    def _find_invalid_team_references(
        self, date_range: tuple[date, date] | None = None
    ) -> list[dict[str, Any]]:
        """
        Find games with invalid team_id foreign key references.

        Returns:
            List of dicts with game info and issue description
        """
        invalid_games = []

        with self.repo.get_session() as session:
            # Get all valid team IDs
            valid_team_ids = {t.id for t in session.query(TeamRecord.id).all()}

            # Query games
            query = session.query(GameRecord)
            if date_range:
                start_date, end_date = date_range
                query = query.filter(GameRecord.date.between(start_date, end_date))

            for game in query.all():
                issues = []
                if game.home_team_id not in valid_team_ids:
                    issues.append(f"invalid home_team_id: {game.home_team_id}")
                if game.away_team_id not in valid_team_ids:
                    issues.append(f"invalid away_team_id: {game.away_team_id}")

                if issues:
                    invalid_games.append(
                        {
                            "game_id": game.game_id,
                            "home_team_id": game.home_team_id,
                            "away_team_id": game.away_team_id,
                            "issue": "; ".join(issues),
                        }
                    )

        return invalid_games
