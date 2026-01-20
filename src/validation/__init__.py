"""
Data validation and quality management module.

Provides daily data quality checks, report generation, and alerting.

Modules:
- queries: SQL queries for data quality checks
- reporter (report_generator): Report generation in JSON/CSV/HTML
- alerts (alert_manager): Threshold detection and notifications
- data_validator: Main orchestration class
"""

from .queries import ValidationQueries
from .reporter import ValidationReporter, ValidationResult, DailyReport
from .alerts import AlertManager, AlertConfig, Alert
from .data_validator import DailyValidator, run_validation

__all__ = [
    # Queries
    "ValidationQueries",
    # Reporter
    "ValidationReporter",
    "ValidationResult",
    "DailyReport",
    # Alerts
    "AlertManager",
    "AlertConfig",
    "Alert",
    # Main validator
    "DailyValidator",
    "run_validation",
]
