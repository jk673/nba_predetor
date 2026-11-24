#!/usr/bin/env python3
"""
Backfill historical Betman Proto rounds (NBA win/loss odds and results).

Usage:
    python -m scripts.backfill_proto [--year-from 2014] [--year-to YEAR]
                                     [--interval SECONDS] [--dry-run]

Rounds are numbered YY0NNN. Each year is walked from round 1 upward until ten
round numbers in a row do not exist. Requests are spaced 20 seconds apart, and
closed rounds are cached under data/raw/betman/rounds/, so the command can be
stopped at any time and run again: rounds already received are not requested
twice. If Betman stops answering, the run waits ten minutes, tries once more
and then stops with exit code 2; run the same command again later.

Exit codes: 0 finished, 1 some rounds could not be processed, 2 blocked.
See docs/data_sources/betman.md.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from src.betman.client import (
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_PACE_FILE,
    BetmanBlockedError,
    BetmanClient,
    has_rows,
)
from src.betman.loader import store_round
from src.betman.parser import parse_round
from src.db.repository import DatabaseRepository

logger = logging.getLogger(__name__)

# Betman's archive of past rounds starts around 2014.
DEFAULT_YEAR_FROM = 2014

# A year is finished when this many round numbers in a row do not exist ...
EMPTY_ROUNDS_TO_STOP = 10
# ... but before the first existing round of a year, look this far: the archive
# starts partway through its first year.
LEADING_EMPTY_ROUNDS_TO_STOP = 60

BLOCK_COOLDOWN_SECONDS = 600

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BLOCKED = 2


def round_number(year: int, sequence: int) -> int:
    """Round number (gmTs) of the sequence-th round of a year: YY0NNN."""
    return (year % 100) * 10000 + sequence


@dataclass
class ProtoBackfillStats:
    """Counters for one backfill run."""

    rounds_fetched: int = 0
    rounds_from_cache: int = 0
    rounds_empty: int = 0
    rounds_failed: int = 0
    lines: int = 0
    matched: int = 0
    unmatched: int = 0
    blocked: bool = False
    failed_rounds: list[int] = field(default_factory=list)
    skipped: Counter = field(default_factory=Counter)  # rows left out, by reason
    rounds_by_year: dict[int, int] = field(default_factory=dict)  # rounds that exist
    voided: int = 0
    chain_breaks: int = 0

    def summary(self) -> str:
        lines = [
            f"Rounds requested: {self.rounds_fetched} (not existing: {self.rounds_empty})",
            f"Rounds from disk: {self.rounds_from_cache}",
            f"Rounds failed:    {self.rounds_failed}",
            f"Lines stored:     {self.lines}",
            f"  linked to a game:     {self.matched}",
            f"  not linked to a game: {self.unmatched}",
            "Rows skipped: "
            + (", ".join(f"{k}={v}" for k, v in sorted(self.skipped.items())) or "none"),
            f"Lines marked void: {self.voided}",
            f"Gaps in odds-change history: {self.chain_breaks}",
            "Rounds found per year: "
            + (", ".join(f"{y}: {n}" for y, n in sorted(self.rounds_by_year.items())) or "none"),
        ]
        if self.failed_rounds:
            lines.append("Failed rounds: " + ", ".join(str(r) for r in self.failed_rounds))
        if self.blocked:
            lines.append("Stopped: Betman is not answering. Run the same command again later.")
        return "\n".join(lines)


class ProtoBackfiller:
    """Walks Proto rounds year by year, newest year first, and stores their NBA lines."""

    def __init__(
        self,
        client: BetmanClient,
        repo: DatabaseRepository | None,
        sleep_func: Callable[[float], None] | None = None,
    ):
        """
        Args:
            client: Betman client
            repo: Database repository; None means dry run (parse only, no writes)
            sleep_func: Sleep function (injectable for tests); defaults to time.sleep
        """
        self.client = client
        self.repo = repo
        self.sleep_func = sleep_func or time.sleep
        self.stats = ProtoBackfillStats()

    def _fetch(self, gm_ts: int, now: datetime | None) -> dict | None:
        """Fetch one round; on a block wait once and retry. None means still blocked."""
        try:
            return self.client.get_round(gm_ts, now=now)
        except BetmanBlockedError as e:
            logger.warning(
                f"Round {gm_ts}: blocked ({e}); waiting {BLOCK_COOLDOWN_SECONDS}s before one retry"
            )
        self.sleep_func(BLOCK_COOLDOWN_SECONDS)
        try:
            return self.client.get_round(gm_ts, now=now)
        except BetmanBlockedError as e:
            logger.error(f"Round {gm_ts}: still blocked ({e}); stopping")
            return None

    def _process(self, gm_ts: int, payload: dict) -> None:
        try:
            parsed = parse_round(payload)
            if self.repo is None:
                self.stats.lines += len(parsed.lines)
                self.stats.skipped.update(parsed.skipped)
                return
            stored = store_round(self.repo, parsed)
        except Exception as e:
            logger.error(f"Round {gm_ts} failed: {type(e).__name__}: {e}")
            self.stats.rounds_failed += 1
            self.stats.failed_rounds.append(gm_ts)
            return
        self.stats.lines += stored.lines
        self.stats.matched += stored.matched
        self.stats.unmatched += stored.unmatched
        self.stats.skipped.update(stored.skipped)
        self.stats.voided += stored.voided
        self.stats.chain_breaks += stored.chain_breaks

    def _run_year(self, year: int, now: datetime | None) -> bool:
        """Walk one year's rounds. Returns False if the run was blocked."""
        seen_round = False
        empty_in_a_row = 0
        sequence = 0
        while True:
            limit = EMPTY_ROUNDS_TO_STOP if seen_round else LEADING_EMPTY_ROUNDS_TO_STOP
            if empty_in_a_row >= limit:
                return True
            sequence += 1
            gm_ts = round_number(year, sequence)
            from_cache = self.client.is_cached(gm_ts)
            payload = self._fetch(gm_ts, now)
            if payload is None:
                self.stats.blocked = True
                return False
            if from_cache:
                self.stats.rounds_from_cache += 1
            else:
                self.stats.rounds_fetched += 1
            if not has_rows(payload):
                if not from_cache:
                    self.stats.rounds_empty += 1
                empty_in_a_row += 1
                continue
            seen_round = True
            empty_in_a_row = 0
            self.stats.rounds_by_year[year] = self.stats.rounds_by_year.get(year, 0) + 1
            self._process(gm_ts, payload)

    def run(self, year_from: int, year_to: int, now: datetime | None = None) -> ProtoBackfillStats:
        """Backfill every round of the years year_to down to year_from."""
        if year_to < year_from:
            raise ValueError(f"year_to {year_to} is before year_from {year_from}")
        for year in range(year_to, year_from - 1, -1):
            logger.info(f"Year {year}: starting ({self.stats.lines} lines so far)")
            if not self._run_year(year, now):
                break
        return self.stats


def main(argv: list[str] | None = None) -> int:
    this_year = datetime.now(ZoneInfo("Asia/Seoul")).year
    parser = argparse.ArgumentParser(description="Backfill Betman Proto NBA win/loss odds")
    parser.add_argument(
        "--year-from", type=int, default=DEFAULT_YEAR_FROM, help="Oldest year (default: 2014)"
    )
    parser.add_argument(
        "--year-to", type=int, default=this_year, help="Newest year (default: this year)"
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL_SECONDS,
        help="Seconds between requests (default: 20)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Parse only; no database writes")
    args = parser.parse_args(argv)
    if args.year_to < args.year_from:
        parser.error("--year-to must not be before --year-from")

    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    client = BetmanClient(interval_seconds=args.interval, pace_file=DEFAULT_PACE_FILE)
    repo = None if args.dry_run else DatabaseRepository()
    logger.info(f"Proto backfill {args.year_to} -> {args.year_from} (dry_run={args.dry_run})")
    stats = ProtoBackfiller(client, repo).run(args.year_from, args.year_to, now=datetime.now(UTC))
    print(stats.summary())
    if stats.blocked:
        return EXIT_BLOCKED
    return EXIT_FAILED if stats.rounds_failed else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
