"""
Tests for choosing the purchase moment of a Proto line and the odds on sale then.
"""

from datetime import datetime
from types import SimpleNamespace

from src.betting.odds import odds_at, purchase_moment


def utc(*args):
    return datetime(*args)  # naive UTC, as stored


def snap(observed_at, home, away, source="change_notice"):
    return SimpleNamespace(observed_at=observed_at, home_odds=home, away_odds=away, source=source)


def test_purchase_moment_is_the_weekday_evening_before_the_deadline():
    # Game tips off Thu 2025-11-27 09:00 KST (00:00 UTC); sale ends 10 minutes earlier.
    moment = purchase_moment(utc(2025, 11, 26, 23, 50), utc(2025, 11, 27, 0, 0))

    assert moment == utc(2025, 11, 26, 11, 0)  # Wed 20:00 KST


def test_purchase_moment_skips_the_weekend():
    # Game on Mon 2025-12-01 09:00 KST: Sunday and Saturday evenings are not used.
    moment = purchase_moment(utc(2025, 11, 30, 23, 50), utc(2025, 12, 1, 0, 0))

    assert moment == utc(2025, 11, 28, 11, 0)  # Fri 20:00 KST


def test_purchase_moment_same_day_when_deadline_is_after_eight_pm():
    # Sale ends Wed 22:00 KST: that same evening at 20:00 still works.
    moment = purchase_moment(utc(2025, 11, 26, 13, 0), utc(2025, 11, 26, 23, 0))

    assert moment == utc(2025, 11, 26, 11, 0)


def test_purchase_moment_must_be_strictly_before_the_deadline():
    # Sale ends exactly Wed 20:00 KST: go back to Tuesday.
    moment = purchase_moment(utc(2025, 11, 26, 11, 0), utc(2025, 11, 27, 0, 0))

    assert moment == utc(2025, 11, 25, 11, 0)


def test_purchase_moment_uses_tipoff_when_it_is_before_sale_end():
    moment = purchase_moment(utc(2025, 11, 28, 0, 0), utc(2025, 11, 27, 0, 0))

    assert moment == utc(2025, 11, 26, 11, 0)


def test_odds_at_returns_the_last_snapshot_at_or_before_the_moment():
    snapshots = [
        snap(utc(2025, 11, 24, 5, 0), 2.11, 1.50, "opening"),
        snap(utc(2025, 11, 26, 11, 0), 1.95, 1.60),
        snap(utc(2025, 11, 26, 11, 15), 1.84, 1.65),
    ]

    assert odds_at(snapshots, utc(2025, 11, 26, 11, 0)) == (1.95, 1.60)
    assert odds_at(snapshots, utc(2025, 11, 26, 10, 59)) == (2.11, 1.50)
    assert odds_at(snapshots, utc(2025, 11, 27, 0, 0)) == (1.84, 1.65)


def test_odds_at_is_none_when_the_line_was_not_on_sale_yet():
    snapshots = [snap(utc(2025, 11, 26, 12, 0), 2.11, 1.50, "opening")]

    assert odds_at(snapshots, utc(2025, 11, 26, 11, 0)) is None
    assert odds_at([], utc(2025, 11, 26, 11, 0)) is None


def test_odds_at_does_not_depend_on_input_order():
    snapshots = [
        snap(utc(2025, 11, 26, 11, 15), 1.84, 1.65),
        snap(utc(2025, 11, 24, 5, 0), 2.11, 1.50, "opening"),
    ]

    assert odds_at(snapshots, utc(2025, 11, 26, 0, 0)) == (2.11, 1.50)
