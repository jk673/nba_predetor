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

from .queries import ValidationQueries
from .query_validator import QueryValidator
from .reporter import ValidationReporter, ValidationResult, DailyReport
from .alerts import AlertManager, AlertConfig, Alert, EmailAlertSender, SlackAlertSender
from .notification_service import NotificationService, NotificationThresholds
from .data_validator import DailyValidator, run_validation
from .main_validator import MainValidator, run_validation as run_main_validation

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
