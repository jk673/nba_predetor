"""
[NBA11-106] Validation report generation module.

Provides:
- Daily data quality report generation
- JSON/HTML report output formats
- Report file saving functionality
"""

import json
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from pathlib import Path
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from .queries import ValidationQueries

logger = logging.getLogger(__name__)


@dataclass
class ValidationResult:
    """
    Container for validation check results.

    Attributes:
        check_name: Name of the validation check
        status: "pass", "warn", or "fail"
        message: Human-readable result description
        details: Additional data about the check result
        timestamp: When the check was performed
    """

    check_name: str
    status: str  # "pass", "warn", "fail"
    message: str
    details: Optional[Dict[str, Any]] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        data = asdict(self)
        data["timestamp"] = self.timestamp.isoformat()
        return data


@dataclass
class DailyReport:
    """
    Daily data quality report.

    Attributes:
        report_date: Date this report covers
        generated_at: When report was generated
        validation_results: List of individual check results
        summary: Overall summary statistics
    """

    report_date: date
    generated_at: datetime
    validation_results: List[ValidationResult]
    summary: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "report_date": self.report_date.isoformat(),
            "generated_at": self.generated_at.isoformat(),
            "validation_results": [r.to_dict() for r in self.validation_results],
            "summary": self.summary,
        }


class ValidationReporter:
    """
    Generates daily data quality reports.

    Runs validation checks and produces reports in JSON/HTML formats.
    """

    def __init__(
        self,
        session: Session,
        report_dir: Optional[Path] = None,
        checks_config: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize reporter.

        Args:
            session: SQLAlchemy database session
            report_dir: Directory for saving reports (default: reports/)
            checks_config: Configuration for validation checks (enabled flags, thresholds)
        """
        self.session = session
        self.queries = ValidationQueries(session)
        self.report_dir = report_dir or Path("reports/validation")
        self.report_dir.mkdir(parents=True, exist_ok=True)
        self.checks_config = checks_config or {}

    def _is_check_enabled(self, check_name: str) -> bool:
        """
        Check if a validation check is enabled in config.

        Args:
            check_name: Name of the check (e.g., 'duplicate_games', 'freshness')

        Returns:
            True if check is enabled (default: True if not configured)
        """
        check_config = self.checks_config.get(check_name, {})
        return check_config.get("enabled", True)

    def _get_freshness_max_age(self) -> int:
        """
        Get freshness max age from config.

        Returns:
            Max age in hours (default: 24)
        """
        freshness_config = self.checks_config.get("freshness", {})
        return freshness_config.get("max_age_hours", 24)

    def run_daily_validation(
        self,
        target_date: date,
        expected_game_count: Optional[int] = None,
        season: Optional[int] = None,
    ) -> DailyReport:
        """
        Run all daily validation checks.

        Args:
            target_date: Date to validate
            expected_game_count: Expected number of games (from schedule)
            season: NBA season year

        Returns:
            DailyReport with all validation results
        """
        results: List[ValidationResult] = []
        now = datetime.utcnow()

        # Check 1: Duplicate games
        if self._is_check_enabled("duplicate_games"):
            duplicates = self._check_duplicates(target_date, season)
            results.append(duplicates)

        # Check 2: Game count comparison
        if self._is_check_enabled("game_count") and expected_game_count is not None:
            count_result = self._check_game_count(target_date, expected_game_count)
            results.append(count_result)

        # Check 3: Data freshness
        if self._is_check_enabled("freshness"):
            max_age_hours = self._get_freshness_max_age()
            freshness = self._check_freshness(max_age_hours=max_age_hours)
            results.append(freshness)

        # Check 4: Orphaned records
        if self._is_check_enabled("orphaned_records"):
            orphaned = self._check_orphaned_games()
            results.append(orphaned)

        # Check 5: Daily stats (always run - informational only)
        stats = self.queries.get_daily_game_stats(target_date)
        stats_result = ValidationResult(
            check_name="daily_stats",
            status="pass",
            message=f"Daily stats: {stats['total_games']} games, "
            f"{stats['completed_games']} completed",
            details=stats,
        )
        results.append(stats_result)

        # Generate summary
        summary = self._generate_summary(results, target_date)

        report = DailyReport(
            report_date=target_date, generated_at=now, validation_results=results, summary=summary
        )

        logger.info(
            f"Daily validation completed for {target_date}: "
            f"{summary['passed']}/{summary['total']} checks passed"
        )

        return report

    def _check_duplicates(self, target_date: date, season: Optional[int]) -> ValidationResult:
        """Check for duplicate game_id entries."""
        duplicates = self.queries.find_duplicate_games(target_date, season)
        count = len(duplicates)

        if count == 0:
            return ValidationResult(
                check_name="duplicate_check",
                status="pass",
                message="No duplicate game_id entries found",
                details={"duplicate_count": 0},
            )
        else:
            return ValidationResult(
                check_name="duplicate_check",
                status="fail",
                message=f"Found {count} duplicate game_id entries",
                details={"duplicate_count": count, "duplicates": duplicates},
            )

    def _check_game_count(self, target_date: date, expected_count: int) -> ValidationResult:
        """Compare expected vs actual game counts."""
        comparison = self.queries.compare_game_counts(target_date, expected_count)

        if comparison["status"] == "ok":
            return ValidationResult(
                check_name="game_count_check",
                status="pass",
                message=f"Game count matches: {comparison['actual']} games",
                details=comparison,
            )
        elif comparison["status"] == "missing":
            return ValidationResult(
                check_name="game_count_check",
                status="fail",
                message=f"Missing games: expected {expected_count}, "
                f"got {comparison['actual']} "
                f"(missing {abs(comparison['difference'])})",
                details=comparison,
            )
        else:  # extra
            return ValidationResult(
                check_name="game_count_check",
                status="warn",
                message=f"Extra games: expected {expected_count}, "
                f"got {comparison['actual']} "
                f"(+{comparison['difference']})",
                details=comparison,
            )

    def _check_freshness(self, max_age_hours: int = 24) -> ValidationResult:
        """
        Check data freshness.

        Args:
            max_age_hours: Maximum allowed age in hours before data is stale
        """
        freshness = self.queries.check_data_freshness(max_age_hours)

        if freshness["last_update"] is None:
            return ValidationResult(
                check_name="freshness_check",
                status="fail",
                message="No data found in database",
                details=freshness,
            )
        elif freshness["is_stale"]:
            return ValidationResult(
                check_name="freshness_check",
                status="warn",
                message=f"Data is stale: last update {freshness['age_hours']} hours ago",
                details=freshness,
            )
        else:
            return ValidationResult(
                check_name="freshness_check",
                status="pass",
                message=f"Data is fresh: last update {freshness['age_hours']} hours ago",
                details=freshness,
            )

    def _check_orphaned_games(self) -> ValidationResult:
        """Check for orphaned game records."""
        orphaned = self.queries.find_orphaned_games()
        count = len(orphaned)

        if count == 0:
            return ValidationResult(
                check_name="orphan_check",
                status="pass",
                message="No orphaned game records found",
                details={"orphan_count": 0},
            )
        else:
            return ValidationResult(
                check_name="orphan_check",
                status="fail",
                message=f"Found {count} games with invalid team references",
                details={"orphan_count": count, "orphaned_games": orphaned},
            )

    def _generate_summary(
        self, results: List[ValidationResult], target_date: date
    ) -> Dict[str, Any]:
        """Generate summary from validation results."""
        total = len(results)
        passed = sum(1 for r in results if r.status == "pass")
        warned = sum(1 for r in results if r.status == "warn")
        failed = sum(1 for r in results if r.status == "fail")

        # Overall status
        if failed > 0:
            overall_status = "fail"
        elif warned > 0:
            overall_status = "warn"
        else:
            overall_status = "pass"

        return {
            "date": target_date.isoformat(),
            "total": total,
            "passed": passed,
            "warned": warned,
            "failed": failed,
            "overall_status": overall_status,
        }

    def save_json_report(self, report: DailyReport, filename: Optional[str] = None) -> Path:
        """
        Save report as JSON file.

        Args:
            report: DailyReport to save
            filename: Optional custom filename

        Returns:
            Path to saved file
        """
        if filename is None:
            filename = f"validation_{report.report_date.isoformat()}.json"

        filepath = self.report_dir / filename

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(report.to_dict(), f, indent=2, ensure_ascii=False, default=str)

        logger.info(f"JSON report saved to {filepath}")
        return filepath

    def save_html_report(self, report: DailyReport, filename: Optional[str] = None) -> Path:
        """
        Save report as HTML file.

        Args:
            report: DailyReport to save
            filename: Optional custom filename

        Returns:
            Path to saved file
        """
        if filename is None:
            filename = f"validation_{report.report_date.isoformat()}.html"

        filepath = self.report_dir / filename

        html_content = self._generate_html(report)

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(html_content)

        logger.info(f"HTML report saved to {filepath}")
        return filepath

    def save_csv_report(self, report: DailyReport, filename: Optional[str] = None) -> Path:
        """
        Save report as CSV file.

        Args:
            report: DailyReport to save
            filename: Optional custom filename

        Returns:
            Path to saved file
        """
        import csv

        if filename is None:
            filename = f"validation_{report.report_date.isoformat()}.csv"

        filepath = self.report_dir / filename

        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)

            # Header
            writer.writerow(["check_name", "status", "message", "timestamp", "details"])

            # Data rows
            for result in report.validation_results:
                details_str = json.dumps(result.details, default=str) if result.details else ""
                writer.writerow(
                    [
                        result.check_name,
                        result.status,
                        result.message,
                        result.timestamp.isoformat(),
                        details_str,
                    ]
                )

        logger.info(f"CSV report saved to {filepath}")
        return filepath

    def _generate_html(self, report: DailyReport) -> str:
        """Generate HTML content for report."""
        summary = report.summary
        status_class = {"pass": "success", "warn": "warning", "fail": "danger"}

        results_html = ""
        for result in report.validation_results:
            badge_class = status_class.get(result.status, "secondary")
            details_str = (
                json.dumps(result.details, indent=2, default=str) if result.details else "N/A"
            )
            results_html += f"""
            <tr>
                <td>{result.check_name}</td>
                <td><span class="badge bg-{badge_class}">{result.status.upper()}</span></td>
                <td>{result.message}</td>
                <td><pre class="details">{details_str}</pre></td>
            </tr>
            """

        overall_class = status_class.get(summary["overall_status"], "secondary")

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Data Validation Report - {report.report_date}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <style>
        body {{ padding: 20px; }}
        .details {{ max-height: 200px; overflow-y: auto; font-size: 12px; }}
        .summary-card {{ margin-bottom: 20px; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>Data Validation Report</h1>
        <p class="text-muted">Generated: {report.generated_at.isoformat()}</p>

        <div class="row summary-card">
            <div class="col-md-3">
                <div class="card text-white bg-{overall_class}">
                    <div class="card-body">
                        <h5 class="card-title">Overall Status</h5>
                        <p class="card-text display-6">{summary["overall_status"].upper()}</p>
                    </div>
                </div>
            </div>
            <div class="col-md-3">
                <div class="card">
                    <div class="card-body">
                        <h5 class="card-title">Report Date</h5>
                        <p class="card-text display-6">{report.report_date}</p>
                    </div>
                </div>
            </div>
            <div class="col-md-6">
                <div class="card">
                    <div class="card-body">
                        <h5 class="card-title">Check Summary</h5>
                        <p class="card-text">
                            <span class="badge bg-success">{summary["passed"]} Passed</span>
                            <span class="badge bg-warning">{summary["warned"]} Warnings</span>
                            <span class="badge bg-danger">{summary["failed"]} Failed</span>
                            <span class="badge bg-secondary">{summary["total"]} Total</span>
                        </p>
                    </div>
                </div>
            </div>
        </div>

        <h2>Validation Results</h2>
        <table class="table table-striped">
            <thead>
                <tr>
                    <th>Check</th>
                    <th>Status</th>
                    <th>Message</th>
                    <th>Details</th>
                </tr>
            </thead>
            <tbody>
                {results_html}
            </tbody>
        </table>
    </div>
</body>
</html>
"""
