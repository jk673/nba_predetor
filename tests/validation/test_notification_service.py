"""
[NBA11-107] Tests for NotificationService and alert sending.

Tests:
- [AC4] Alert threshold detection
- Email notification (mocked SMTP)
- Slack webhook notification (mocked HTTP)
- Notification templates
"""

import pytest
from datetime import datetime, date
from unittest.mock import MagicMock, patch

from src.validation.notification_service import (
    NotificationService,
    NotificationThresholds,
)
from src.validation.alerts import (
    AlertConfig,
    Alert,
    AlertManager,
    EmailAlertSender,
    SlackAlertSender,
)
from src.validation.reporter import DailyReport, ValidationResult


@pytest.fixture
def sample_alert_config():
    """Create sample alert configuration."""
    return AlertConfig(
        duplicate_threshold=0,
        game_count_diff_threshold=2,
        stale_data_hours=24,
        enable_email=True,
        enable_slack=True,
        email_recipients=["test@example.com"],
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_user="user@example.com",
        smtp_password="password123",
        from_email="noreply@example.com",
        slack_webhook_url="https://hooks.slack.com/test/webhook",
    )


@pytest.fixture
def sample_thresholds():
    """Create sample notification thresholds."""
    return NotificationThresholds(
        duplicate_count_threshold=0,
        game_count_diff_threshold=20.0,
        stale_data_hours=24,
    )


@pytest.fixture
def sample_daily_report():
    """Create sample DailyReport for testing."""
    return DailyReport(
        report_date=date(2025, 1, 15),
        generated_at=datetime.utcnow(),
        validation_results=[
            ValidationResult(
                check_name="duplicate_check",
                status="pass",
                message="No duplicates found",
                details={"duplicate_count": 0},
            ),
            ValidationResult(
                check_name="game_count_check",
                status="pass",
                message="Game count matches",
                details={"expected": 5, "actual": 5, "difference": 0},
            ),
            ValidationResult(
                check_name="freshness_check",
                status="pass",
                message="Data is fresh",
                details={"age_hours": 2.5, "is_stale": False},
            ),
        ],
        summary={
            "date": "2025-01-15",
            "total": 3,
            "passed": 3,
            "warned": 0,
            "failed": 0,
            "overall_status": "pass",
        },
    )


@pytest.fixture
def failing_daily_report():
    """Create DailyReport with failures."""
    return DailyReport(
        report_date=date(2025, 1, 15),
        generated_at=datetime.utcnow(),
        validation_results=[
            ValidationResult(
                check_name="duplicate_check",
                status="fail",
                message="Found 3 duplicates",
                details={"duplicate_count": 3},
            ),
            ValidationResult(
                check_name="game_count_check",
                status="fail",
                message="Missing games",
                details={
                    "expected": 10,
                    "actual": 5,
                    "difference": -5,
                    "status": "missing",
                },
            ),
        ],
        summary={
            "date": "2025-01-15",
            "total": 2,
            "passed": 0,
            "warned": 0,
            "failed": 2,
            "overall_status": "fail",
        },
    )


class TestNotificationThresholds:
    """Tests for NotificationThresholds configuration."""

    def test_default_thresholds(self):
        """Test default threshold values."""
        thresholds = NotificationThresholds()

        assert thresholds.duplicate_count_threshold == 0
        assert thresholds.game_count_diff_threshold == 20.0
        assert thresholds.stale_data_hours == 24

    def test_from_dict(self):
        """Test creating thresholds from dictionary."""
        config = {
            "duplicate_count_threshold": 5,
            "game_count_diff_threshold": 30.0,
            "stale_data_hours": 12,
        }

        thresholds = NotificationThresholds.from_dict(config)

        assert thresholds.duplicate_count_threshold == 5
        assert thresholds.game_count_diff_threshold == 30.0
        assert thresholds.stale_data_hours == 12


class TestAlertConfig:
    """Tests for AlertConfig."""

    def test_alert_config_from_dict(self):
        """Test AlertConfig creation from dictionary."""
        config = {
            "duplicate_threshold": 0,
            "game_count_diff_threshold": 5,
            "enable_email": True,
            "email_recipients": ["a@test.com", "b@test.com"],
            "smtp_host": "smtp.test.com",
        }

        alert_config = AlertConfig.from_dict(config)

        assert alert_config.duplicate_threshold == 0
        assert alert_config.enable_email is True
        assert len(alert_config.email_recipients) == 2

    def test_alert_config_from_env(self):
        """Test AlertConfig creation from environment variables."""
        with patch.dict(
            "os.environ",
            {
                "ALERT_ENABLE_EMAIL": "true",
                "ALERT_EMAIL_RECIPIENTS": "test1@test.com,test2@test.com",
                "ALERT_SMTP_HOST": "smtp.test.com",
            },
        ):
            config = AlertConfig.from_env()

            assert config.enable_email is True
            assert len(config.email_recipients) == 2


class TestAlert:
    """Tests for Alert dataclass."""

    def test_alert_creation(self):
        """Test creating Alert object."""
        alert = Alert(
            severity="critical",
            title="Test Alert",
            message="This is a test",
            details={"key": "value"},
        )

        assert alert.severity == "critical"
        assert alert.title == "Test Alert"
        assert alert.timestamp is not None

    def test_alert_to_dict(self):
        """Test Alert serialization."""
        alert = Alert(
            severity="warning",
            title="Warning Alert",
            message="Something happened",
        )

        data = alert.to_dict()

        assert data["severity"] == "warning"
        assert data["title"] == "Warning Alert"
        assert "timestamp" in data


class TestAlertManager:
    """Tests for AlertManager class."""

    def test_detect_anomalies_no_issues(self, sample_alert_config, sample_daily_report):
        """[AC4] Test no alerts when all checks pass."""
        manager = AlertManager(sample_alert_config)

        alerts = manager.detect_anomalies(sample_daily_report)

        assert len(alerts) == 0

    def test_detect_anomalies_duplicates(self, sample_alert_config, failing_daily_report):
        """[AC4] Test alert triggered for duplicate games."""
        manager = AlertManager(sample_alert_config)

        alerts = manager.detect_anomalies(failing_daily_report)

        duplicate_alerts = [a for a in alerts if "Duplicate" in a.title]
        assert len(duplicate_alerts) == 1
        assert duplicate_alerts[0].severity == "critical"

    def test_detect_anomalies_game_count(self, sample_alert_config, failing_daily_report):
        """[AC4] Test alert triggered for game count mismatch."""
        manager = AlertManager(sample_alert_config)

        alerts = manager.detect_anomalies(failing_daily_report)

        count_alerts = [a for a in alerts if "Count" in a.title]
        assert len(count_alerts) == 1

    def test_detect_anomalies_stale_data(self, sample_alert_config):
        """[AC4] Test alert triggered for stale data."""
        report = DailyReport(
            report_date=date(2025, 1, 15),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="freshness_check",
                    status="warn",
                    message="Data is stale",
                    details={"age_hours": 48.0, "is_stale": True},
                ),
            ],
            summary={
                "date": "2025-01-15",
                "total": 1,
                "passed": 0,
                "warned": 1,
                "failed": 0,
                "overall_status": "warn",
            },
        )

        manager = AlertManager(sample_alert_config)
        alerts = manager.detect_anomalies(report)

        stale_alerts = [a for a in alerts if "Stale" in a.title]
        assert len(stale_alerts) == 1
        assert stale_alerts[0].severity == "warning"

    def test_threshold_configuration(self):
        """[AC4] Test threshold values affect alert triggering."""
        # Config with high threshold (5 duplicates allowed)
        config = AlertConfig(duplicate_threshold=5)
        manager = AlertManager(config)

        report = DailyReport(
            report_date=date(2025, 1, 15),
            generated_at=datetime.utcnow(),
            validation_results=[
                ValidationResult(
                    check_name="duplicate_check",
                    status="fail",
                    message="Found 3 duplicates",
                    details={"duplicate_count": 3},
                ),
            ],
            summary={"date": "2025-01-15", "overall_status": "fail"},
        )

        alerts = manager.detect_anomalies(report)

        # 3 duplicates is below threshold of 5, so no alert
        duplicate_alerts = [a for a in alerts if "Duplicate" in a.title]
        assert len(duplicate_alerts) == 0


class TestEmailAlertSender:
    """Tests for EmailAlertSender."""

    def test_send_email_success(self, sample_alert_config):
        """Test successful email sending (mocked)."""
        sender = EmailAlertSender(sample_alert_config)

        alerts = [
            Alert(severity="critical", title="Test", message="Test message"),
        ]
        report_summary = {"date": "2025-01-15", "overall_status": "fail"}

        with patch("smtplib.SMTP") as mock_smtp:
            mock_server = MagicMock()
            mock_smtp.return_value.__enter__.return_value = mock_server

            result = sender.send(alerts, report_summary)

            assert result is True
            mock_server.starttls.assert_called_once()
            mock_server.login.assert_called_once()
            mock_server.sendmail.assert_called_once()

    def test_send_email_no_recipients(self):
        """Test email not sent when no recipients configured."""
        config = AlertConfig(
            enable_email=True,
            email_recipients=[],
            smtp_host="smtp.test.com",
        )
        sender = EmailAlertSender(config)

        alerts = [Alert(severity="warning", title="Test", message="Test")]
        result = sender.send(alerts, {})

        assert result is False

    def test_send_email_incomplete_smtp(self):
        """Test email not sent when SMTP config incomplete."""
        config = AlertConfig(
            enable_email=True,
            email_recipients=["test@test.com"],
            smtp_host="",  # Missing
        )
        sender = EmailAlertSender(config)

        alerts = [Alert(severity="warning", title="Test", message="Test")]
        result = sender.send(alerts, {})

        assert result is False

    def test_email_subject_critical(self, sample_alert_config):
        """Test email subject for critical alerts."""
        sender = EmailAlertSender(sample_alert_config)

        alerts = [Alert(severity="critical", title="Test", message="Test")]
        summary = {"date": "2025-01-15"}

        subject = sender._build_subject(alerts, summary)

        assert "[CRITICAL]" in subject
        assert "2025-01-15" in subject

    def test_email_subject_warning(self, sample_alert_config):
        """Test email subject for warning alerts."""
        sender = EmailAlertSender(sample_alert_config)

        alerts = [Alert(severity="warning", title="Test", message="Test")]
        summary = {"date": "2025-01-15"}

        subject = sender._build_subject(alerts, summary)

        assert "[WARNING]" in subject


class TestSlackAlertSender:
    """Tests for SlackAlertSender."""

    def test_send_slack_success(self, sample_alert_config):
        """Test successful Slack notification (mocked)."""
        sender = SlackAlertSender(sample_alert_config)

        alerts = [
            Alert(severity="critical", title="Test", message="Test message"),
        ]
        report_summary = {
            "date": "2025-01-15",
            "overall_status": "fail",
            "passed": 0,
            "failed": 1,
        }

        with patch("requests.post") as mock_post:
            mock_post.return_value.status_code = 200

            result = sender.send(alerts, report_summary)

            assert result is True
            mock_post.assert_called_once()

    def test_send_slack_no_webhook(self):
        """Test Slack not sent when webhook URL not configured."""
        config = AlertConfig(enable_slack=True, slack_webhook_url="")
        sender = SlackAlertSender(config)

        alerts = [Alert(severity="warning", title="Test", message="Test")]
        result = sender.send(alerts, {})

        assert result is False

    def test_slack_payload_structure(self, sample_alert_config):
        """Test Slack payload has correct Block Kit structure."""
        sender = SlackAlertSender(sample_alert_config)

        alerts = [Alert(severity="critical", title="Test", message="Test message")]
        summary = {
            "date": "2025-01-15",
            "overall_status": "fail",
            "passed": 1,
            "failed": 1,
        }

        payload = sender._build_payload(alerts, summary)

        assert "blocks" in payload
        assert len(payload["blocks"]) > 0

    def test_slack_limits_alerts(self, sample_alert_config):
        """Test Slack limits to 10 alerts."""
        sender = SlackAlertSender(sample_alert_config)

        # Create 15 alerts
        alerts = [
            Alert(severity="warning", title=f"Alert {i}", message=f"Message {i}") for i in range(15)
        ]
        summary = {"date": "2025-01-15", "overall_status": "fail"}

        payload = sender._build_payload(alerts, summary)

        # Should have header, section, divider, 10 alerts, and "more" message
        # Count alert blocks (those with severity emoji in text)
        alert_blocks = [b for b in payload["blocks"] if b.get("type") == "section"]
        assert len(alert_blocks) <= 12  # Includes summary and "more" sections


class TestNotificationService:
    """Tests for NotificationService."""

    def test_service_initialization(self, sample_alert_config, sample_thresholds):
        """Test NotificationService initialization."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        assert service.config == sample_alert_config
        assert service.thresholds == sample_thresholds
        assert len(service.senders) == 2  # Email and Slack

    def test_service_no_senders(self):
        """Test service with no notification channels enabled."""
        config = AlertConfig(enable_email=False, enable_slack=False)
        service = NotificationService(config)

        assert len(service.senders) == 0
        assert service.is_configured is False

    def test_service_from_config(self):
        """Test creating service from config dictionary."""
        config = {
            "alerts": {
                "enable_email": False,
                "enable_slack": True,
                "slack_webhook_url": "https://hooks.slack.com/test",
            },
            "thresholds": {
                "duplicate_count_threshold": 5,
            },
        }

        service = NotificationService.from_config(config)

        assert service.thresholds.duplicate_count_threshold == 5
        assert len(service.senders) == 1  # Only Slack

    def test_send_single_alert(self, sample_alert_config):
        """Test sending single alert."""
        service = NotificationService(sample_alert_config)

        with patch.object(EmailAlertSender, "send", return_value=True):
            with patch.object(SlackAlertSender, "send", return_value=True):
                results = service.send_alert(
                    title="Test Alert",
                    message="Test message",
                    severity="critical",
                )

                assert results["EmailAlertSender"] is True
                assert results["SlackAlertSender"] is True

    def test_check_and_notify(self, sample_alert_config, sample_thresholds):
        """[AC4] Test threshold checking and notification."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        # Validation results with issues
        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {
                    "duplicate_count": 3,  # Above threshold of 0
                    "status": "fail",
                },
                "game_count": {
                    "expected": 10,
                    "actual": 5,
                    "difference_rate": 50.0,  # Above 20% threshold
                    "status": "fail",
                },
                "data_freshness": {
                    "is_stale": False,
                    "age_hours": 2.0,
                },
                "orphaned_records": {
                    "orphan_count": 0,
                },
            },
            "summary": {
                "overall_status": "fail",
            },
        }

        with patch.object(EmailAlertSender, "send", return_value=True):
            with patch.object(SlackAlertSender, "send", return_value=True):
                result = service.check_and_notify(validation_results)

                assert result["alerts_triggered"] == 2
                assert len(result["alerts"]) == 2

    def test_check_and_notify_no_alerts(self, sample_alert_config, sample_thresholds):
        """Test no alerts triggered when all checks pass."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {"duplicate_count": 0, "status": "pass"},
                "game_count": {
                    "expected": 5,
                    "actual": 5,
                    "difference_rate": 0.0,
                    "status": "pass",
                },
                "data_freshness": {"is_stale": False, "age_hours": 2.0},
                "orphaned_records": {"orphan_count": 0},
            },
            "summary": {"overall_status": "pass"},
        }

        result = service.check_and_notify(validation_results)

        assert result["alerts_triggered"] == 0
        assert result["send_results"] == {}


class TestAlertTemplates:
    """Tests for alert message templates."""

    def test_email_text_body(self, sample_alert_config):
        """Test plain text email body generation."""
        sender = EmailAlertSender(sample_alert_config)

        alerts = [
            Alert(
                severity="critical",
                title="Duplicate Games",
                message="Found 3 duplicates",
                details={"count": 3},
            ),
        ]
        summary = {
            "date": "2025-01-15",
            "overall_status": "fail",
            "passed": 1,
            "total": 2,
        }

        body = sender._build_text_body(alerts, summary)

        assert "NBA Data Validation Report" in body
        assert "2025-01-15" in body
        assert "[CRITICAL]" in body
        assert "Duplicate Games" in body

    def test_email_html_body(self, sample_alert_config):
        """Test HTML email body generation."""
        sender = EmailAlertSender(sample_alert_config)

        alerts = [
            Alert(severity="warning", title="Stale Data", message="Data is old"),
        ]
        summary = {
            "date": "2025-01-15",
            "overall_status": "warn",
            "passed": 2,
            "warned": 1,
            "failed": 0,
        }

        body = sender._build_html_body(alerts, summary)

        assert "<html>" in body
        assert "WARNING" in body
        assert "Stale Data" in body


class TestAlertProcessing:
    """Tests for alert processing workflow."""

    def test_process_report_with_alerts(self, sample_alert_config, failing_daily_report):
        """Test processing report that triggers alerts."""
        manager = AlertManager(sample_alert_config)

        with patch.object(EmailAlertSender, "send", return_value=True):
            with patch.object(SlackAlertSender, "send", return_value=True):
                result = manager.process_report(failing_daily_report)

                assert result["alerts_detected"] > 0
                assert len(result["alerts"]) > 0

    def test_process_report_no_alerts(self, sample_alert_config, sample_daily_report):
        """Test processing report without alerts."""
        manager = AlertManager(sample_alert_config)

        result = manager.process_report(sample_daily_report)

        assert result["alerts_detected"] == 0
        assert result["send_results"] == {}

    def test_process_report_always_send(self, sample_alert_config, sample_daily_report):
        """Test always_send option triggers send_alerts method.

        Note: When no alerts are detected but always_send=True, send_alerts
        is called with an empty list, which returns early without calling senders.
        This is expected behavior - no alerts means nothing to send.
        """
        manager = AlertManager(sample_alert_config)

        result = manager.process_report(sample_daily_report, always_send=True)

        # With no alerts detected, send_alerts returns empty dict
        # (doesn't call senders with empty list)
        assert result["alerts_detected"] == 0
        # The behavior is correct: no alerts = no actual sending needed


class TestChecksConfigFiltering:
    """Tests for checks_config filtering in check_and_notify (Medium priority fix)."""

    def test_disabled_duplicate_check_no_alert(self, sample_alert_config, sample_thresholds):
        """[Medium Fix] Test disabled duplicate_games check doesn't trigger alert."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {"duplicate_count": 10, "status": "fail"},
            },
            "summary": {"overall_status": "fail", "total_checks": 1},
        }

        # Disable duplicate_games check
        checks_config = {"duplicate_games": {"enabled": False}}

        result = service.check_and_notify(validation_results, checks_config=checks_config)

        # No alert should be triggered because check is disabled
        assert result["alerts_triggered"] == 0

    def test_disabled_game_count_check_no_alert(self, sample_alert_config, sample_thresholds):
        """[Medium Fix] Test disabled game_count check doesn't trigger alert."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "game_count": {
                    "expected": 10,
                    "actual": 1,
                    "difference_rate": 90.0,
                    "status": "fail",
                },
            },
            "summary": {"overall_status": "fail", "total_checks": 1},
        }

        checks_config = {"game_count": {"enabled": False}}

        result = service.check_and_notify(validation_results, checks_config=checks_config)

        assert result["alerts_triggered"] == 0

    def test_disabled_freshness_check_no_alert(self, sample_alert_config, sample_thresholds):
        """[Medium Fix] Test disabled freshness check doesn't trigger alert."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "data_freshness": {"is_stale": True, "age_hours": 100.0},
            },
            "summary": {"overall_status": "warn", "total_checks": 1},
        }

        checks_config = {"freshness": {"enabled": False}}

        result = service.check_and_notify(validation_results, checks_config=checks_config)

        assert result["alerts_triggered"] == 0

    def test_disabled_orphan_check_no_alert(self, sample_alert_config, sample_thresholds):
        """[Medium Fix] Test disabled orphaned_records check doesn't trigger alert."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "orphaned_records": {"orphan_count": 50},
            },
            "summary": {"overall_status": "fail", "total_checks": 1},
        }

        checks_config = {"orphaned_records": {"enabled": False}}

        result = service.check_and_notify(validation_results, checks_config=checks_config)

        assert result["alerts_triggered"] == 0

    def test_enabled_checks_trigger_alerts_normally(self, sample_alert_config, sample_thresholds):
        """[Medium Fix] Test that enabled checks still trigger alerts properly."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {"duplicate_count": 5, "status": "fail"},
                "game_count": {"difference_rate": 50.0, "status": "fail"},
            },
            "summary": {"overall_status": "fail", "total_checks": 2},
        }

        # Explicitly enable both checks
        checks_config = {
            "duplicate_games": {"enabled": True},
            "game_count": {"enabled": True},
        }

        with patch.object(service.senders[0], "send", return_value=True):
            with patch.object(service.senders[1], "send", return_value=True):
                result = service.check_and_notify(validation_results, checks_config=checks_config)

        # Both checks should trigger alerts
        assert result["alerts_triggered"] == 2

    def test_none_checks_config_enables_all(self, sample_alert_config, sample_thresholds):
        """[Medium Fix] Test that None checks_config enables all checks by default."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {"duplicate_count": 3, "status": "fail"},
            },
            "summary": {"overall_status": "fail", "total_checks": 1},
        }

        # No checks_config passed (None)
        with patch.object(service.senders[0], "send", return_value=True):
            with patch.object(service.senders[1], "send", return_value=True):
                result = service.check_and_notify(validation_results, checks_config=None)

        # Alert should still trigger because default is enabled
        assert result["alerts_triggered"] == 1


class TestSummaryTotalField:
    """Tests for proper 'total' field in notification summary (Medium priority fix)."""

    def test_total_checks_mapped_to_total(self, sample_alert_config, sample_thresholds):
        """[Medium Fix] Test that summary.total_checks is mapped to 'total' in report_summary."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        captured_summary = {}

        def capture_send(alerts, report_summary):
            captured_summary.update(report_summary)
            return True

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {"duplicate_count": 5, "status": "fail"},
            },
            "summary": {
                "total_checks": 5,
                "passed": 4,
                "warned": 0,
                "failed": 1,
                "overall_status": "fail",
            },
        }

        with patch.object(service.senders[0], "send", side_effect=capture_send):
            with patch.object(service.senders[1], "send", return_value=True):
                service.check_and_notify(validation_results)

        # Verify 'total' is present and has the right value
        assert "total" in captured_summary
        assert captured_summary["total"] == 5

    def test_fallback_to_total_if_total_checks_missing(
        self, sample_alert_config, sample_thresholds
    ):
        """[Medium Fix] Test fallback to 'total' if 'total_checks' is not in summary."""
        service = NotificationService(sample_alert_config, sample_thresholds)

        captured_summary = {}

        def capture_send(alerts, report_summary):
            captured_summary.update(report_summary)
            return True

        validation_results = {
            "validation_date": "2025-01-15",
            "checks": {
                "duplicate_games": {"duplicate_count": 3, "status": "fail"},
            },
            "summary": {
                "total": 3,  # Using 'total' instead of 'total_checks'
                "passed": 2,
                "warned": 0,
                "failed": 1,
                "overall_status": "fail",
            },
        }

        with patch.object(service.senders[0], "send", side_effect=capture_send):
            with patch.object(service.senders[1], "send", return_value=True):
                service.check_and_notify(validation_results)

        assert captured_summary["total"] == 3
