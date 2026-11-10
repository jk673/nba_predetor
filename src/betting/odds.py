"""
The moment a Proto line would have been bought, and the odds on sale then.

The owner buys on weekday evenings (docs/PRD.md section 4), so a line is priced
at 20:00 Korean time on the last weekday before its deadline. All datetimes are
naive UTC, as stored in the database.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
PURCHASE_TIME_KST = time(20, 0)
SATURDAY = 5


def purchase_moment(sale_end_utc: datetime, tipoff_utc: datetime) -> datetime:
    """
    Latest weekday 20:00 KST strictly before both the sale end and the tip-off.

    Args:
        sale_end_utc: When the line stops being sold (naive UTC)
        tipoff_utc: When the game starts (naive UTC)

    Returns:
        The purchase moment as naive UTC
    """
    deadline = min(sale_end_utc, tipoff_utc).replace(tzinfo=UTC).astimezone(KST)
    moment = datetime.combine(deadline.date(), PURCHASE_TIME_KST, tzinfo=KST)
    while moment >= deadline or moment.weekday() >= SATURDAY:
        moment -= timedelta(days=1)
    return moment.astimezone(UTC).replace(tzinfo=None)


def odds_at(snapshots: Iterable[Any], moment: datetime) -> tuple[float, float] | None:
    """
    Home and away odds of a line at ``moment``: its last snapshot at or before it.

    Returns None when the line has no snapshot that early, i.e. it was not on
    sale yet.
    """
    earlier = [s for s in snapshots if s.observed_at <= moment]
    if not earlier:
        return None
    last = max(earlier, key=lambda s: s.observed_at)
    return last.home_odds, last.away_odds
