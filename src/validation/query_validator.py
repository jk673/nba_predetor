"""
[NBA11-105] Query validator module.

This module provides the QueryValidator class for database validation queries.
It re-exports and extends functionality from queries.py for the requested file structure.

Usage:
    from src.validation.query_validator import QueryValidator

    validator = QueryValidator(session)
    results = validator.run_all_checks(target_date, expected_games=10)
"""

from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from .queries import ValidationQueries


class QueryValidator:
    """
    Database query validator for NBA data quality checks.

    Wraps ValidationQueries with a higher-level interface that returns
    validation results as structured dictionaries.

    Attributes:
        session: SQLAlchemy database session
        queries: ValidationQueries instance for executing queries
    """

    def __init__(self, session: Session):
        """
        Initialize QueryValidator.

        Args:
            session: SQLAlchemy database session
        """
        self.session = session
        self.queries = ValidationQueries(session)

    def check_duplicate_games(
        self, target_date: date | None = None, season: int | None = None
    ) -> dict[str, Any]:
        """
        Check for duplicate game_id entries.

        Args:
            target_date: Optional date to filter by
            season: Optional season to filter by

        Returns:
            Dict with validation result:
            {
                "check_name": "duplicate_games",
                "duplicate_count": int,
                "duplicates": List[Dict],
                "status": "pass" | "fail",
                "message": str
            }
        """
        duplicates = self.queries.find_duplicate_games(target_date, season)
        count = len(duplicates)

        return {
            "check_name": "duplicate_games",
            "duplicate_count": count,
            "duplicates": duplicates,
            "status": "pass" if count == 0 else "fail",
            "message": (
                "No duplicate game_id entries found"
                if count == 0
                else f"Found {count} duplicate game_id entries"
            ),
        }

    def check_game_count(self, target_date: date, expected_count: int) -> dict[str, Any]:
        """
        Compare expected vs actual game counts.

        Args:
            target_date: Date to check
            expected_count: Expected number of games

        Returns:
            Dict with validation result:
            {
                "check_name": "game_count",
                "expected": int,
                "actual": int,
                "difference": int,
                "difference_rate": float,
                "status": "pass" | "warn" | "fail",
                "message": str
            }
        """
        comparison = self.queries.compare_game_counts(target_date, expected_count)
        actual_count = comparison["actual"]
        difference = comparison["difference"]

        # Calculate difference rate
        # When expected_count is 0 and actual > 0, use 100% as the diff rate
        # (infinite percentage represented as 100% to trigger alerts for extra games)
        if expected_count > 0:
            diff_rate = abs(difference) / expected_count * 100
        elif actual_count > 0:
            # expected=0 but got extra games: treat as 100% difference
            diff_rate = 100.0
        else:
            # expected=0 and actual=0: perfect match
            diff_rate = 0.0

        # Determine status
        if comparison["status"] == "ok":
            status = "pass"
            message = f"Game count matches: {actual_count} games"
        elif comparison["status"] == "missing":
            status = "fail"
            message = (
                f"Missing games: expected {expected_count}, "
                f"got {actual_count} (missing {abs(difference)})"
            )
        else:  # extra
            status = "warn"
            message = f"Extra games: expected {expected_count}, got {actual_count} (+{difference})"

        return {
            "check_name": "game_count",
            "expected": expected_count,
            "actual": actual_count,
            "difference": difference,
            "difference_rate": round(diff_rate, 2),
            "status": status,
            "message": message,
        }

    def check_data_freshness(self, max_age_hours: int = 24) -> dict[str, Any]:
        """
        Check if data has been updated within the expected timeframe.

        Args:
            max_age_hours: Maximum acceptable hours since last update

        Returns:
            Dict with validation result:
            {
                "check_name": "data_freshness",
                "last_update": datetime | None,
                "age_hours": float,
                "is_stale": bool,
                "status": "pass" | "warn" | "fail",
                "message": str
            }
        """
        freshness = self.queries.check_data_freshness(max_age_hours)

        if freshness["last_update"] is None:
            return {
                "check_name": "data_freshness",
                "last_update": None,
                "age_hours": -1,
                "is_stale": True,
                "status": "fail",
                "message": "No data found in database",
            }

        if freshness["is_stale"]:
            return {
                "check_name": "data_freshness",
                "last_update": freshness["last_update"],
                "age_hours": freshness["age_hours"],
                "is_stale": True,
                "status": "warn",
                "message": f"Data is stale: last update {freshness['age_hours']} hours ago",
            }

        return {
            "check_name": "data_freshness",
            "last_update": freshness["last_update"],
            "age_hours": freshness["age_hours"],
            "is_stale": False,
            "status": "pass",
            "message": f"Data is fresh: last update {freshness['age_hours']} hours ago",
        }

    def check_orphaned_records(self) -> dict[str, Any]:
        """
        Check for games with missing team references.

        Returns:
            Dict with validation result:
            {
                "check_name": "orphaned_records",
                "orphan_count": int,
                "orphaned_games": List[Dict],
                "status": "pass" | "fail",
                "message": str
            }
        """
        orphaned = self.queries.find_orphaned_games()
        count = len(orphaned)

        return {
            "check_name": "orphaned_records",
            "orphan_count": count,
            "orphaned_games": orphaned,
            "status": "pass" if count == 0 else "fail",
            "message": (
                "No orphaned game records found"
                if count == 0
                else f"Found {count} games with invalid team references"
            ),
        }

    def check_data_completeness(self, target_date: date) -> dict[str, Any]:
        """
        Check for completed games with missing score data.

        Args:
            target_date: Date to check

        Returns:
            Dict with validation result:
            {
                "check_name": "data_completeness",
                "incomplete_count": int,
                "incomplete_games": List[Dict],
                "status": "pass" | "fail",
                "message": str
            }
        """
        incomplete = self.queries.check_data_completeness(target_date)
        count = len(incomplete)

        return {
            "check_name": "data_completeness",
            "incomplete_count": count,
            "incomplete_games": incomplete,
            "status": "pass" if count == 0 else "fail",
            "message": (
                "All completed games have score data"
                if count == 0
                else f"Found {count} completed games with missing scores"
            ),
        }

    def get_daily_stats(self, target_date: date) -> dict[str, Any]:
        """
        Get detailed statistics for games on a specific date.

        Args:
            target_date: Date to get stats for

        Returns:
            Dict with game statistics
        """
        return self.queries.get_daily_game_stats(target_date)

    def run_all_checks(
        self,
        target_date: date,
        expected_games: int | None = None,
        season: int | None = None,
        max_age_hours: int = 24,
        checks_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        Run all validation checks and return combined results.

        Only runs checks that are enabled in checks_config. Disabled checks are
        excluded from both results and overall_status calculation.

        Args:
            target_date: Date to validate
            expected_games: Expected number of games (optional)
            season: NBA season year (optional)
            max_age_hours: Maximum data age in hours
            checks_config: Configuration dict for which checks are enabled.
                           Format: {"duplicate_games": {"enabled": True}, ...}
                           If None, all checks are enabled by default.

        Returns:
            Dict with all validation results:
            {
                "validation_date": str,
                "timestamp": str,
                "checks": {
                    "duplicate_games": {...},
                    "game_count": {...},
                    "data_freshness": {...},
                    "orphaned_records": {...}
                },
                "daily_stats": {...},
                "summary": {
                    "total_checks": int,
                    "passed": int,
                    "warned": int,
                    "failed": int,
                    "overall_status": "pass" | "warn" | "fail"
                }
            }
        """
        from datetime import datetime

        checks_config = checks_config or {}

        def is_check_enabled(check_name: str) -> bool:
            """Check if a validation check is enabled in config."""
            return checks_config.get(check_name, {}).get("enabled", True)

        results: dict[str, Any] = {
            "validation_date": target_date.isoformat(),
            "timestamp": datetime.utcnow().isoformat(),
            "checks": {},
            "daily_stats": {},
            "summary": {},
        }

        # Run individual checks (only enabled ones)
        checks: list[dict[str, Any]] = []

        # Duplicate check (only if enabled)
        if is_check_enabled("duplicate_games"):
            dup_result = self.check_duplicate_games(target_date, season)
            results["checks"]["duplicate_games"] = dup_result
            checks.append(dup_result)

        # Game count check (if expected provided and enabled)
        if expected_games is not None and is_check_enabled("game_count"):
            count_result = self.check_game_count(target_date, expected_games)
            results["checks"]["game_count"] = count_result
            checks.append(count_result)

        # Freshness check (only if enabled)
        if is_check_enabled("freshness"):
            fresh_result = self.check_data_freshness(max_age_hours)
            results["checks"]["data_freshness"] = fresh_result
            checks.append(fresh_result)

        # Orphan check (only if enabled)
        if is_check_enabled("orphaned_records"):
            orphan_result = self.check_orphaned_records()
            results["checks"]["orphaned_records"] = orphan_result
            checks.append(orphan_result)

        # Data completeness check (only if enabled)
        if is_check_enabled("data_completeness"):
            completeness_result = self.check_data_completeness(target_date)
            results["checks"]["data_completeness"] = completeness_result
            checks.append(completeness_result)

        # Daily stats (informational - always run)
        results["daily_stats"] = self.get_daily_stats(target_date)

        # Generate summary (only from enabled checks)
        passed = sum(1 for c in checks if c["status"] == "pass")
        warned = sum(1 for c in checks if c["status"] == "warn")
        failed = sum(1 for c in checks if c["status"] == "fail")

        if failed > 0:
            overall = "fail"
        elif warned > 0:
            overall = "warn"
        else:
            overall = "pass"

        results["summary"] = {
            "total_checks": len(checks),
            "passed": passed,
            "warned": warned,
            "failed": failed,
            "overall_status": overall,
        }

        return results


# Re-export ValidationQueries for backward compatibility
__all__ = ["QueryValidator", "ValidationQueries"]
