"""
Data validation and quality management module.

Provides daily data quality checks, report generation, and alerting.

Modules:
- queries: SQL queries for data quality checks
- query_validator: Higher-level query validator wrapper
- reporter (report_generator): Report generation in JSON/CSV/HTML
- alerts (alert_manager): Threshold detection and notifications
- notification_service: Unified notification service
- data_validator: Main orchestration class
- main_validator: CLI entry point
"""

from .alerts import Alert, AlertConfig, AlertManager, EmailAlertSender, SlackAlertSender
from .data_validator import DailyValidator, run_validation
from .main_validator import MainValidator
from .main_validator import run_validation as run_main_validation
from .notification_service import NotificationService, NotificationThresholds
from .queries import ValidationQueries
from .query_validator import QueryValidator
from .reporter import DailyReport, ValidationReporter, ValidationResult

__all__ = [
    # Queries
    "ValidationQueries",
    "QueryValidator",
    # Reporter
    "ValidationReporter",
    "ValidationResult",
    "DailyReport",
    # Alerts
    "AlertManager",
    "AlertConfig",
    "Alert",
    "EmailAlertSender",
    "SlackAlertSender",
    # Notification
    "NotificationService",
    "NotificationThresholds",
    # Main validator
    "DailyValidator",
    "MainValidator",
    "run_validation",
    "run_main_validation",
]
