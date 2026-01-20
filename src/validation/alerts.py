"""
[NBA11-107] Alert system module.

Provides:
- Configurable thresholds for alerts
- Anomaly detection logic
- Email/Slack notification support
- Alert message formatting
"""

import json
import logging
import os
import smtplib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional, List, Dict, Any

import requests

from .reporter import DailyReport, ValidationResult

logger = logging.getLogger(__name__)


@dataclass
class AlertConfig:
    """
    Alert configuration with thresholds.

    Attributes:
        duplicate_threshold: Max allowed duplicates (0 = no duplicates allowed)
        game_count_diff_threshold: Max difference between expected/actual games
        stale_data_hours: Hours before data considered stale
        enable_email: Whether to send email alerts
        enable_slack: Whether to send Slack alerts
        email_recipients: List of email addresses
        slack_webhook_url: Slack webhook URL
        smtp_host: SMTP server host
        smtp_port: SMTP server port
        smtp_user: SMTP username
        smtp_password: SMTP password
        from_email: Sender email address
    """

    # Thresholds
    duplicate_threshold: int = 0
    game_count_diff_threshold: int = 2
    stale_data_hours: int = 24

    # Notification settings
    enable_email: bool = False
    enable_slack: bool = False

    # Email settings
    email_recipients: List[str] = field(default_factory=list)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    from_email: str = ""

    # Slack settings
    slack_webhook_url: str = ""

    @classmethod
    def from_dict(cls, config: Dict[str, Any]) -> "AlertConfig":
        """Create config from dictionary."""
        return cls(
            duplicate_threshold=config.get("duplicate_threshold", 0),
            game_count_diff_threshold=config.get("game_count_diff_threshold", 2),
            stale_data_hours=config.get("stale_data_hours", 24),
            enable_email=config.get("enable_email", False),
            enable_slack=config.get("enable_slack", False),
            email_recipients=config.get("email_recipients", []),
            smtp_host=config.get("smtp_host", ""),
            smtp_port=config.get("smtp_port", 587),
            smtp_user=config.get("smtp_user", ""),
            smtp_password=config.get("smtp_password", ""),
            from_email=config.get("from_email", ""),
            slack_webhook_url=config.get("slack_webhook_url", ""),
        )

    @classmethod
    def from_env(cls) -> "AlertConfig":
        """Create config from environment variables."""
        recipients = os.getenv("ALERT_EMAIL_RECIPIENTS", "")
        email_list = [e.strip() for e in recipients.split(",") if e.strip()]

        return cls(
            duplicate_threshold=int(os.getenv("ALERT_DUPLICATE_THRESHOLD", "0")),
            game_count_diff_threshold=int(os.getenv("ALERT_GAME_COUNT_DIFF_THRESHOLD", "2")),
            stale_data_hours=int(os.getenv("ALERT_STALE_DATA_HOURS", "24")),
            enable_email=os.getenv("ALERT_ENABLE_EMAIL", "").lower() == "true",
            enable_slack=os.getenv("ALERT_ENABLE_SLACK", "").lower() == "true",
            email_recipients=email_list,
            smtp_host=os.getenv("ALERT_SMTP_HOST", ""),
            smtp_port=int(os.getenv("ALERT_SMTP_PORT", "587")),
            smtp_user=os.getenv("ALERT_SMTP_USER", ""),
            smtp_password=os.getenv("ALERT_SMTP_PASSWORD", ""),
            from_email=os.getenv("ALERT_FROM_EMAIL", ""),
            slack_webhook_url=os.getenv("ALERT_SLACK_WEBHOOK_URL", ""),
        )


@dataclass
class Alert:
    """
    Represents a single alert.

    Attributes:
        severity: "warning" or "critical"
        title: Short alert title
        message: Detailed alert message
        details: Additional context
        timestamp: When alert was created
    """

    severity: str  # "warning", "critical"
    title: str
    message: str
    details: Optional[Dict[str, Any]] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "severity": self.severity,
            "title": self.title,
            "message": self.message,
            "details": self.details,
            "timestamp": self.timestamp.isoformat(),
        }


class AlertSender(ABC):
    """Abstract base class for alert senders."""

    @abstractmethod
    def send(self, alerts: List[Alert], report_summary: Dict[str, Any]) -> bool:
        """Send alerts. Returns True on success."""
        pass


class EmailAlertSender(AlertSender):
    """Sends alerts via email."""

    def __init__(self, config: AlertConfig):
        self.config = config

    def send(self, alerts: List[Alert], report_summary: Dict[str, Any]) -> bool:
        """Send email alerts."""
        if not self.config.email_recipients:
            logger.warning("No email recipients configured")
            return False

        if not all([self.config.smtp_host, self.config.smtp_user, self.config.smtp_password]):
            logger.warning("SMTP settings incomplete")
            return False

        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = self._build_subject(alerts, report_summary)
            msg["From"] = self.config.from_email or self.config.smtp_user
            msg["To"] = ", ".join(self.config.email_recipients)

            # Plain text version
            text_body = self._build_text_body(alerts, report_summary)
            msg.attach(MIMEText(text_body, "plain"))

            # HTML version
            html_body = self._build_html_body(alerts, report_summary)
            msg.attach(MIMEText(html_body, "html"))

            # Send email
            with smtplib.SMTP(self.config.smtp_host, self.config.smtp_port) as server:
                server.starttls()
                server.login(self.config.smtp_user, self.config.smtp_password)
                server.sendmail(msg["From"], self.config.email_recipients, msg.as_string())

            logger.info(f"Email alert sent to {len(self.config.email_recipients)} recipients")
            return True

        except Exception as e:
            logger.error(f"Failed to send email alert: {e}")
            return False

    def _build_subject(self, alerts: List[Alert], report_summary: Dict[str, Any]) -> str:
        """Build email subject line."""
        critical_count = sum(1 for a in alerts if a.severity == "critical")
        warning_count = sum(1 for a in alerts if a.severity == "warning")

        date_str = report_summary.get("date", "unknown")

        if critical_count > 0:
            return f"[CRITICAL] NBA Data Validation Alert - {date_str}"
        elif warning_count > 0:
            return f"[WARNING] NBA Data Validation Alert - {date_str}"
        else:
            return f"NBA Data Validation Report - {date_str}"

    def _build_text_body(self, alerts: List[Alert], report_summary: Dict[str, Any]) -> str:
        """Build plain text email body."""
        lines = [
            "NBA Data Validation Report",
            f"Date: {report_summary.get('date', 'N/A')}",
            f"Overall Status: {report_summary.get('overall_status', 'N/A').upper()}",
            "",
            f"Summary: {report_summary.get('passed', 0)}/{report_summary.get('total', 0)} checks passed",
            "",
            "ALERTS:",
            "-" * 40,
        ]

        for alert in alerts:
            lines.append(f"[{alert.severity.upper()}] {alert.title}")
            lines.append(f"  {alert.message}")
            if alert.details:
                lines.append(f"  Details: {json.dumps(alert.details, default=str)}")
            lines.append("")

        return "\n".join(lines)

    def _build_html_body(self, alerts: List[Alert], report_summary: Dict[str, Any]) -> str:
        """Build HTML email body."""
        alerts_html = ""
        for alert in alerts:
            color = "#dc3545" if alert.severity == "critical" else "#ffc107"
            details_str = json.dumps(alert.details, indent=2, default=str) if alert.details else ""
            alerts_html += f"""
            <div style="border-left: 4px solid {color}; padding: 10px; margin: 10px 0; background: #f8f9fa;">
                <strong style="color: {color};">[{alert.severity.upper()}] {alert.title}</strong>
                <p>{alert.message}</p>
                {f'<pre style="font-size: 12px;">{details_str}</pre>' if details_str else ""}
            </div>
            """

        status = report_summary.get("overall_status", "unknown")
        status_color = {"pass": "#28a745", "warn": "#ffc107", "fail": "#dc3545"}.get(
            status, "#6c757d"
        )

        return f"""
        <html>
        <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
            <h1 style="color: #333;">NBA Data Validation Report</h1>
            <p><strong>Date:</strong> {report_summary.get("date", "N/A")}</p>
            <p>
                <strong>Overall Status:</strong>
                <span style="background: {status_color}; color: white; padding: 2px 8px; border-radius: 4px;">
                    {status.upper()}
                </span>
            </p>
            <p>
                <strong>Summary:</strong>
                {report_summary.get("passed", 0)} passed /
                {report_summary.get("warned", 0)} warnings /
                {report_summary.get("failed", 0)} failed
            </p>

            <h2>Alerts</h2>
            {alerts_html if alerts else '<p style="color: #28a745;">No alerts triggered.</p>'}
        </body>
        </html>
        """


class SlackAlertSender(AlertSender):
    """Sends alerts via Slack webhook."""

    def __init__(self, config: AlertConfig):
        self.config = config

    def send(self, alerts: List[Alert], report_summary: Dict[str, Any]) -> bool:
        """Send Slack alerts."""
        if not self.config.slack_webhook_url:
            logger.warning("Slack webhook URL not configured")
            return False

        try:
            payload = self._build_payload(alerts, report_summary)

            response = requests.post(self.config.slack_webhook_url, json=payload, timeout=30)

            if response.status_code == 200:
                logger.info("Slack alert sent successfully")
                return True
            else:
                logger.error(f"Slack API error: {response.status_code} - {response.text}")
                return False

        except Exception as e:
            logger.error(f"Failed to send Slack alert: {e}")
            return False

    def _build_payload(self, alerts: List[Alert], report_summary: Dict[str, Any]) -> Dict[str, Any]:
        """Build Slack message payload."""
        status = report_summary.get("overall_status", "unknown")
        emoji = {"pass": ":white_check_mark:", "warn": ":warning:", "fail": ":x:"}.get(
            status, ":question:"
        )

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"{emoji} NBA Data Validation Report"},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Date:*\n{report_summary.get('date', 'N/A')}"},
                    {"type": "mrkdwn", "text": f"*Status:*\n{status.upper()}"},
                    {"type": "mrkdwn", "text": f"*Passed:*\n{report_summary.get('passed', 0)}"},
                    {"type": "mrkdwn", "text": f"*Failed:*\n{report_summary.get('failed', 0)}"},
                ],
            },
        ]

        if alerts:
            blocks.append({"type": "divider"})

            for alert in alerts[:10]:  # Limit to 10 alerts
                emoji = ":rotating_light:" if alert.severity == "critical" else ":warning:"
                text = f"{emoji} *[{alert.severity.upper()}] {alert.title}*\n{alert.message}"

                blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": text}})

            if len(alerts) > 10:
                blocks.append(
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"_...and {len(alerts) - 10} more alerts_",
                        },
                    }
                )

        return {"blocks": blocks}


class AlertManager:
    """
    Manages alert detection and notification.

    Checks validation results against configured thresholds
    and sends alerts via configured channels.
    """

    def __init__(self, config: Optional[AlertConfig] = None):
        """
        Initialize alert manager.

        Args:
            config: AlertConfig instance (defaults to env-based config)
        """
        self.config = config or AlertConfig.from_env()
        self.senders: List[AlertSender] = []

        if self.config.enable_email:
            self.senders.append(EmailAlertSender(self.config))

        if self.config.enable_slack:
            self.senders.append(SlackAlertSender(self.config))

    def detect_anomalies(self, report: DailyReport) -> List[Alert]:
        """
        Detect anomalies in validation report.

        Args:
            report: DailyReport to analyze

        Returns:
            List of Alert objects for detected issues
        """
        alerts: List[Alert] = []

        for result in report.validation_results:
            alert = self._check_result(result)
            if alert:
                alerts.append(alert)

        logger.info(f"Detected {len(alerts)} anomalies")
        return alerts

    def _check_result(self, result: ValidationResult) -> Optional[Alert]:
        """Check individual validation result against thresholds."""
        details = result.details or {}

        # Duplicate check
        if result.check_name == "duplicate_check":
            duplicate_count = details.get("duplicate_count", 0)
            if duplicate_count > self.config.duplicate_threshold:
                return Alert(
                    severity="critical",
                    title="Duplicate Games Detected",
                    message=f"Found {duplicate_count} duplicate game_id entries. "
                    f"Threshold: {self.config.duplicate_threshold}",
                    details=details,
                )

        # Game count check
        elif result.check_name == "game_count_check":
            diff = abs(details.get("difference", 0))
            if diff > self.config.game_count_diff_threshold:
                severity = "critical" if details.get("status") == "missing" else "warning"
                return Alert(
                    severity=severity,
                    title="Game Count Mismatch",
                    message=f"Expected {details.get('expected', 'N/A')} games, "
                    f"got {details.get('actual', 'N/A')}. "
                    f"Difference: {diff}, threshold: {self.config.game_count_diff_threshold}",
                    details=details,
                )

        # Freshness check
        elif result.check_name == "freshness_check":
            if details.get("is_stale", False):
                age = details.get("age_hours", 0)
                return Alert(
                    severity="warning",
                    title="Stale Data",
                    message=f"Data is {age:.1f} hours old. "
                    f"Threshold: {self.config.stale_data_hours} hours",
                    details=details,
                )

        # Orphan check
        elif result.check_name == "orphan_check":
            orphan_count = details.get("orphan_count", 0)
            if orphan_count > 0:
                return Alert(
                    severity="critical",
                    title="Orphaned Records Found",
                    message=f"Found {orphan_count} games with invalid team references",
                    details=details,
                )

        return None

    def send_alerts(self, alerts: List[Alert], report: DailyReport) -> Dict[str, bool]:
        """
        Send alerts via all configured channels.

        Args:
            alerts: List of alerts to send
            report: Original DailyReport for context

        Returns:
            Dict of channel -> success status
        """
        if not alerts:
            logger.info("No alerts to send")
            return {}

        if not self.senders:
            logger.warning("No alert senders configured")
            return {}

        results = {}
        for sender in self.senders:
            sender_name = sender.__class__.__name__
            try:
                success = sender.send(alerts, report.summary)
                results[sender_name] = success
            except Exception as e:
                logger.error(f"Error sending via {sender_name}: {e}")
                results[sender_name] = False

        return results

    def process_report(self, report: DailyReport, always_send: bool = False) -> Dict[str, Any]:
        """
        Process validation report: detect anomalies and send alerts.

        Args:
            report: DailyReport to process
            always_send: If True, send even if no alerts (for daily summary)

        Returns:
            Dict with processing results
        """
        alerts = self.detect_anomalies(report)

        send_results = {}
        if alerts or always_send:
            send_results = self.send_alerts(alerts, report)

        return {
            "alerts_detected": len(alerts),
            "alerts": [a.to_dict() for a in alerts],
            "send_results": send_results,
        }
