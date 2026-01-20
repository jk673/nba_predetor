"""
[NBA11-107] Notification service module.

Provides unified notification service for sending alerts via multiple channels:
- Email (SMTP)
- Slack (Webhook)

This module wraps alerts.py functionality with a simplified interface.

Usage:
    from src.validation.notification_service import NotificationService

    service = NotificationService.from_config(config)
    service.send_alert(
        title="Duplicate Games Detected",
        message="Found 3 duplicate game_id entries",
        severity="critical"
    )
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List, Dict, Any

from .alerts import (
    AlertConfig,
    Alert,
    AlertSender,
    EmailAlertSender,
    SlackAlertSender,
)

logger = logging.getLogger(__name__)


@dataclass
class NotificationThresholds:
    """
    Threshold configuration for triggering notifications.

    Attributes:
        duplicate_count_threshold: Alert if duplicates > this value (default 0)
        game_count_diff_threshold: Alert if game count diff > this percentage (default 20)
        stale_data_hours: Alert if data older than this many hours (default 24)
    """

    duplicate_count_threshold: int = 0
    game_count_diff_threshold: float = 20.0  # percentage
    stale_data_hours: int = 24

    @classmethod
    def from_dict(cls, config: Dict[str, Any]) -> "NotificationThresholds":
        """
        Create thresholds from dictionary.

        Supports both direct threshold keys and nested structure.
        For backward compatibility with configs that store thresholds in
        'alerts' section, this method checks multiple key names:
        - duplicate_count_threshold / duplicate_threshold
        - game_count_diff_threshold (as percentage, e.g., 20.0 for 20%)
        - stale_data_hours
        """
        # Support both naming conventions for duplicate threshold
        # (duplicate_count_threshold vs duplicate_threshold from alerts config)
        duplicate_threshold = config.get(
            "duplicate_count_threshold", config.get("duplicate_threshold", 0)
        )

        # Support percentage-based threshold (default 20.0%)
        # Note: alerts.game_count_diff_threshold is absolute count,
        # but NotificationThresholds uses percentage for more flexible comparison
        game_count_diff = config.get("game_count_diff_threshold", 20.0)
        # If the value is an integer <= 10, treat it as absolute count
        # and convert to percentage (assuming ~10 games/day average)
        # This maintains backward compatibility with alerts config
        if isinstance(game_count_diff, int) and game_count_diff <= 10:
            # Convert absolute count to approximate percentage
            # e.g., 2 games diff out of ~10 = 20%
            game_count_diff = float(game_count_diff) * 10.0

        stale_hours = config.get("stale_data_hours", 24)

        return cls(
            duplicate_count_threshold=duplicate_threshold,
            game_count_diff_threshold=game_count_diff,
            stale_data_hours=stale_hours,
        )


class NotificationService:
    """
    Unified notification service for sending alerts.

    Supports multiple notification channels (email, Slack) and provides
    threshold-based alert triggering.

    Attributes:
        config: AlertConfig with notification settings
        thresholds: NotificationThresholds for alert triggering
        senders: List of configured AlertSender instances
    """

    def __init__(
        self,
        config: AlertConfig,
        thresholds: Optional[NotificationThresholds] = None,
    ):
        """
        Initialize notification service.

        Args:
            config: AlertConfig with channel settings
            thresholds: Optional thresholds configuration
        """
        self.config = config
        self.thresholds = thresholds or NotificationThresholds()
        self.senders: List[AlertSender] = []

        # Initialize configured senders
        if config.enable_email:
            self.senders.append(EmailAlertSender(config))
            logger.info("Email notifications enabled")

        if config.enable_slack:
            self.senders.append(SlackAlertSender(config))
            logger.info("Slack notifications enabled")

        if not self.senders:
            logger.warning("No notification channels configured")

    @classmethod
    def from_config(cls, config: Dict[str, Any]) -> "NotificationService":
        """
        Create NotificationService from configuration dictionary.

        Expected config structure:
        {
            "alerts": {
                "enable_email": bool,
                "enable_slack": bool,
                "email_recipients": [],
                "smtp_host": "",
                ...
            },
            "thresholds": {
                "duplicate_count_threshold": 0,
                "game_count_diff_threshold": 20.0,
                ...
            }
        }

        Args:
            config: Configuration dictionary

        Returns:
            Configured NotificationService instance
        """
        alert_config = AlertConfig.from_dict(config.get("alerts", {}))
        thresholds = NotificationThresholds.from_dict(config.get("thresholds", {}))

        return cls(alert_config, thresholds)

    @classmethod
    def from_env(cls) -> "NotificationService":
        """
        Create NotificationService from environment variables.

        Returns:
            NotificationService configured from environment
        """
        import os

        alert_config = AlertConfig.from_env()
        thresholds = NotificationThresholds(
            duplicate_count_threshold=int(os.getenv("THRESHOLD_DUPLICATE_COUNT", "0")),
            game_count_diff_threshold=float(os.getenv("THRESHOLD_GAME_COUNT_DIFF", "20.0")),
            stale_data_hours=int(os.getenv("THRESHOLD_STALE_DATA_HOURS", "24")),
        )

        return cls(alert_config, thresholds)

    def send_alert(
        self,
        title: str,
        message: str,
        severity: str = "warning",
        details: Optional[Dict[str, Any]] = None,
        report_summary: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, bool]:
        """
        Send a single alert via all configured channels.

        Args:
            title: Alert title
            message: Alert message
            severity: "warning" or "critical"
            details: Optional additional details
            report_summary: Optional report summary for context

        Returns:
            Dict mapping channel name to success status
        """
        alert = Alert(
            severity=severity,
            title=title,
            message=message,
            details=details,
            timestamp=datetime.utcnow(),
        )

        return self.send_alerts([alert], report_summary)

    def send_alerts(
        self,
        alerts: List[Alert],
        report_summary: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, bool]:
        """
        Send multiple alerts via all configured channels.

        Args:
            alerts: List of Alert objects to send
            report_summary: Optional report summary for context

        Returns:
            Dict mapping channel name to success status
        """
        if not alerts:
            logger.info("No alerts to send")
            return {}

        if not self.senders:
            logger.warning("No notification senders configured")
            return {}

        # Use default summary if not provided
        summary = report_summary or {
            "date": datetime.utcnow().date().isoformat(),
            "overall_status": "alert",
            "total": len(alerts),
            "passed": 0,
            "warned": sum(1 for a in alerts if a.severity == "warning"),
            "failed": sum(1 for a in alerts if a.severity == "critical"),
        }

        results = {}
        for sender in self.senders:
            sender_name = sender.__class__.__name__
            try:
                success = sender.send(alerts, summary)
                results[sender_name] = success
                if success:
                    logger.info(f"Alert sent via {sender_name}")
                else:
                    logger.warning(f"Failed to send alert via {sender_name}")
            except Exception as e:
                logger.error(f"Error sending via {sender_name}: {e}")
                results[sender_name] = False

        return results

    def check_and_notify(
        self,
        validation_results: Dict[str, Any],
        checks_config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Check validation results against thresholds and send notifications if needed.

        Only checks that are enabled in checks_config will trigger alerts.

        Args:
            validation_results: Results from QueryValidator.run_all_checks()
            checks_config: Optional config dict specifying which checks are enabled.
                           If None, all checks are assumed to be enabled.

        Returns:
            Dict with notification results:
            {
                "alerts_triggered": int,
                "alerts": List[Dict],
                "send_results": Dict[str, bool]
            }
        """
        alerts: List[Alert] = []
        checks = validation_results.get("checks", {})
        checks_config = checks_config or {}

        def is_check_enabled(check_name: str) -> bool:
            """Check if a specific validation check is enabled in config."""
            return checks_config.get(check_name, {}).get("enabled", True)

        # Check duplicate threshold (only if enabled)
        if is_check_enabled("duplicate_games"):
            dup_check = checks.get("duplicate_games", {})
            dup_count = dup_check.get("duplicate_count", 0)
            if dup_count > self.thresholds.duplicate_count_threshold:
                alerts.append(
                    Alert(
                        severity="critical",
                        title="Duplicate Games Detected",
                        message=(
                            f"Found {dup_count} duplicate game_id entries. "
                            f"Threshold: {self.thresholds.duplicate_count_threshold}"
                        ),
                        details=dup_check,
                    )
                )

        # Check game count threshold (only if enabled)
        if is_check_enabled("game_count"):
            count_check = checks.get("game_count", {})
            diff_rate = count_check.get("difference_rate", 0.0)
            if diff_rate > self.thresholds.game_count_diff_threshold:
                severity = "critical" if count_check.get("status") == "fail" else "warning"
                alerts.append(
                    Alert(
                        severity=severity,
                        title="Game Count Mismatch",
                        message=(
                            f"Expected {count_check.get('expected', 'N/A')} games, "
                            f"got {count_check.get('actual', 'N/A')}. "
                            f"Difference: {diff_rate:.1f}%, "
                            f"threshold: {self.thresholds.game_count_diff_threshold}%"
                        ),
                        details=count_check,
                    )
                )

        # Check freshness threshold (only if enabled)
        if is_check_enabled("freshness"):
            fresh_check = checks.get("data_freshness", {})
            if fresh_check.get("is_stale", False):
                age = fresh_check.get("age_hours", 0)
                alerts.append(
                    Alert(
                        severity="warning",
                        title="Stale Data",
                        message=(
                            f"Data is {age:.1f} hours old. "
                            f"Threshold: {self.thresholds.stale_data_hours} hours"
                        ),
                        details=fresh_check,
                    )
                )

        # Check orphaned records (only if enabled)
        if is_check_enabled("orphaned_records"):
            orphan_check = checks.get("orphaned_records", {})
            orphan_count = orphan_check.get("orphan_count", 0)
            if orphan_count > 0:
                alerts.append(
                    Alert(
                        severity="critical",
                        title="Orphaned Records Found",
                        message=f"Found {orphan_count} games with invalid team references",
                        details=orphan_check,
                    )
                )

        # Send alerts if any
        send_results = {}
        if alerts:
            # Build report summary with proper field mapping
            # Templates expect "total" but QueryValidator returns "total_checks"
            summary = validation_results.get("summary", {})
            report_summary = {
                "date": validation_results.get("validation_date", "N/A"),
                "overall_status": summary.get("overall_status", "unknown"),
                "total": summary.get("total_checks", summary.get("total", 0)),
                "passed": summary.get("passed", 0),
                "warned": summary.get("warned", 0),
                "failed": summary.get("failed", 0),
            }
            send_results = self.send_alerts(alerts, report_summary)

        return {
            "alerts_triggered": len(alerts),
            "alerts": [a.to_dict() for a in alerts],
            "send_results": send_results,
        }

    @property
    def is_configured(self) -> bool:
        """Check if any notification channel is configured."""
        return len(self.senders) > 0


# Email template for custom formatting
EMAIL_TEMPLATE = """
NBA Data Validation Alert
=========================

Date: {date}
Status: {status}

Summary:
- Total checks: {total}
- Passed: {passed}
- Warnings: {warned}
- Failed: {failed}

Alerts:
{alerts}

---
This is an automated message from the NBA Win Predictor validation system.
"""

SLACK_TEMPLATE = """
:rotating_light: *NBA Data Validation Alert*

*Date:* {date}
*Status:* {status}

*Summary:*
- Total checks: {total}
- Passed: {passed}
- Warnings: {warned}
- Failed: {failed}

*Alerts:*
{alerts}
"""


# Re-export for convenience
__all__ = [
    "NotificationService",
    "NotificationThresholds",
    "Alert",
    "AlertConfig",
    "EmailAlertSender",
    "SlackAlertSender",
    "EMAIL_TEMPLATE",
    "SLACK_TEMPLATE",
]
