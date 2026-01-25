"""
[NBA11-106] Report generator module alias.

This module re-exports from reporter.py for backward compatibility
with the requested file structure.
"""

from .reporter import (
    DailyReport,
    ValidationReporter,
    ValidationResult,
)

__all__ = [
    "ValidationReporter",
    "ValidationResult",
    "DailyReport",
]
