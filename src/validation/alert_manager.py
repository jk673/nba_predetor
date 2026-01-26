"""
[NBA11-107] Alert manager module alias.

This module re-exports from alerts.py for backward compatibility
with the requested file structure.
"""

from .alerts import (
    Alert,
    AlertConfig,
    AlertManager,
    AlertSender,
    EmailAlertSender,
    SlackAlertSender,
)

__all__ = [
    "AlertManager",
    "AlertConfig",
    "Alert",
    "AlertSender",
    "EmailAlertSender",
    "SlackAlertSender",
]
