#!/usr/bin/env python3
"""
Collect the Betman Proto rounds currently on sale (NBA win/loss odds).

Usage:
    python -m scripts.collect_proto                       # once
    python -m scripts.collect_proto --loop [--every 900] [--until 22:00]
    make evening                                          # every 15 min until 22:00 KST

Each cycle stores the odds of every NBA win/loss line on sale together with
the time they were seen, so that later validation can use the odds that were
actually available in the evening (docs/PRD.md section 4). The first cycle
also fills in results of rounds whose games have been played since the last
run. Games themselves come from ESPN (scripts/backfill_espn.py).

Exit codes: 0 ok, 2 Betman is not answering (single run only; a loop keeps going).
See docs/data_sources/betman.md.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time as time_module
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from src.betman.client import DEFAULT_INTERVAL_SECONDS, BetmanBlockedError, BetmanClient
from src.betman.loader import StoreStats, store_round
from src.betman.parser import parse_round
from src.db.repository import DatabaseRepository

logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")
DEFAULT_EVERY_SECONDS = 900.0

# Results are looked up for rounds whose games started within this window.
UNSETTLED_MAX_AGE = timedelta(days=14)

EXIT_OK = 0
EXIT_BLOCKED = 2


def collect_once(
    client: BetmanClient,
    repo: DatabaseRepository,
    now: datetime,
    refresh_unsettled: bool = True,
) -> StoreStats:
    """
    Store the rounds on sale, and optionally refresh rounds still missing results.

    - Rounds on sale: fetched fresh; every line without a result gets a "poll"
      odds snapshot at ``now``.
    - Rounds no longer on sale that have a line whose game started in the last
      14 days without a result: fetched fresh to pick up results.

    Raises:
        BetmanBlockedError: Betman did not answer normally
    """
    stats = StoreStats()
    open_rounds = client.list_open_rounds()
    for gm_ts in open_rounds:
        parsed = parse_round(client.get_round(gm_ts, now=now, use_cache=False))
        stats.add(store_round(repo, parsed, observed_at=now))

    if refresh_unsettled:
        for gm_ts in repo.get_unsettled_proto_rounds(now, max_age=UNSETTLED_MAX_AGE):
            if gm_ts in open_rounds:
                continue
            parsed = parse_round(client.get_round(gm_ts, now=now, use_cache=False))
            stats.add(store_round(repo, parsed))
    return stats


def run_loop(
    client: BetmanClient,
    repo: DatabaseRepository,
    every_seconds: float,
    until: time | None,
    sleep_func: Callable[[float], None] | None = None,
    now_func: Callable[[], datetime] | None = None,
) -> int:
    """
    Collect repeatedly until the Korean time of day reaches ``until``.

    A cycle that fails because Betman is not answering is logged and skipped.
    Rounds missing results are refreshed in the first cycle only.

    Args:
        every_seconds: Pause between cycles
        until: Korean time of day to stop at; None runs until interrupted
        sleep_func: Sleep function (injectable for tests); defaults to time.sleep
        now_func: Clock (injectable for tests); defaults to the current UTC time

    Returns:
        Number of cycles run
    """
    sleep_func = sleep_func or time_module.sleep
    now_func = now_func or (lambda: datetime.now(UTC))
    cycles = 0
    while True:
        now = now_func()
        if until is not None and now.astimezone(KST).time() >= until:
            return cycles
        try:
            stats = collect_once(client, repo, now, refresh_unsettled=cycles == 0)
            logger.info(
                f"Cycle {cycles + 1}: {stats.lines} lines, {stats.snapshots_added} new snapshots"
            )
        except BetmanBlockedError as e:
            logger.warning(f"Cycle {cycles + 1}: Betman is not answering ({e}); will try again")
        cycles += 1
        sleep_func(every_seconds)


def _parse_time(value: str) -> time:
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"expected HH:MM, got {value!r}") from e


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Betman Proto odds currently on sale")
    parser.add_argument("--loop", action="store_true", help="Keep collecting until --until")
    parser.add_argument(
        "--every",
        type=float,
        default=DEFAULT_EVERY_SECONDS,
        help="Seconds between cycles with --loop (default: 900)",
    )
    parser.add_argument(
        "--until",
        type=_parse_time,
        default=None,
        help="Korean time of day to stop at with --loop, HH:MM (default: run until interrupted)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL_SECONDS,
        help="Seconds between requests (default: 20)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    client = BetmanClient(interval_seconds=args.interval)
    repo = DatabaseRepository()

    if args.loop:
        cycles = run_loop(client, repo, args.every, args.until)
        logger.info(f"Stopped after {cycles} cycles")
        return EXIT_OK

    try:
        stats = collect_once(client, repo, datetime.now(UTC))
    except BetmanBlockedError as e:
        logger.error(f"Betman is not answering: {e}")
        return EXIT_BLOCKED
    print(
        f"Lines stored: {stats.lines} (linked to a game: {stats.matched}, "
        f"not linked: {stats.unmatched}); new odds snapshots: {stats.snapshots_added}"
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
