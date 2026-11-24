#!/usr/bin/env python3
"""
Backfill NBA games (schedule and results) from ESPN into the games table.

Usage:
    python -m scripts.backfill_espn [--start-date YYYY-MM-DD] [--end-date YYYY-MM-DD]
                                    [--days N] [--days-ahead M]
                                    [--dry-run] [--no-cache] [--interval SECONDS]

Defaults cover the 2025-26 season through today (US Eastern). For a routine
update use a window around today, e.g. ``--days 7 --days-ahead 7`` refreshes the
last week's results and stores the coming week's schedule. Re-running is safe:
games are upserted by ESPN event id. See docs/data_sources/espn.md.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from src.db.repository import DatabaseRepository
from src.espn.client import ESPNClient, eastern_today, event_skip_reason, parse_event

logger = logging.getLogger(__name__)

# 1 October precedes opening night; preseason games in between are skipped by season type.
DEFAULT_START_DATE = date(2025, 10, 1)
FINAL_STATUSES = frozenset({"Finished", "After Over Time"})


@dataclass
class BackfillStats:
    """Counters for one backfill run."""

    days_requested: int = 0
    days_failed: int = 0
    games_inserted: int = 0
    games_updated: int = 0
    games_failed: int = 0
    skipped: Counter = field(default_factory=Counter)
    failed_days: list[date] = field(default_factory=list)

    @property
    def games_stored(self) -> int:
        return self.games_inserted + self.games_updated

    @property
    def ok(self) -> bool:
        return self.days_failed == 0 and self.games_failed == 0

    def summary(self) -> str:
        skipped = ", ".join(f"{k}={v}" for k, v in sorted(self.skipped.items())) or "none"
        lines = [
            f"Days requested: {self.days_requested} (failed: {self.days_failed})",
            f"Games inserted: {self.games_inserted}",
            f"Games updated:  {self.games_updated}",
            f"Games failed:   {self.games_failed}",
            f"Events skipped: {skipped}",
        ]
        if self.failed_days:
            lines.append("Failed days: " + ", ".join(d.isoformat() for d in self.failed_days))
        return "\n".join(lines)


class ESPNBackfiller:
    """Loads ESPN scoreboards day by day and upserts the games they contain."""

    def __init__(
        self,
        client: ESPNClient,
        repo: DatabaseRepository | None,
    ):
        """
        Args:
            client: ESPN client
            repo: Database repository; None means dry run (parse only, no writes)
        """
        self.client = client
        self.repo = repo
        self.stats = BackfillStats()
        self._team_pk: dict[str, int] = {}

    def _team_id(self, abbr: str) -> int:
        if abbr not in self._team_pk:
            self._team_pk[abbr] = self.repo.get_or_create_team(abbr=abbr).id
        return self._team_pk[abbr]

    def _store(self, game: dict) -> None:
        if self.repo is None:
            self.stats.games_inserted += 1
            return
        existed = self.repo.get_game(game["game_id"]) is not None
        self.repo.upsert_game(
            {
                "game_id": game["game_id"],
                "date": game["date"],
                "season": game["season"],
                "home_team_id": self._team_id(game["home_abbr"]),
                "away_team_id": self._team_id(game["away_abbr"]),
                "home_score": game["home_score"],
                "away_score": game["away_score"],
                "status": game["status"],
                "venue": game["venue"],
            }
        )
        if existed:
            self.stats.games_updated += 1
        else:
            self.stats.games_inserted += 1

    def process_day(self, day: date) -> None:
        """Fetch one day's scoreboard and store its games."""
        self.stats.days_requested += 1
        try:
            scoreboard = self.client.get_scoreboard(day)
        except Exception as e:
            logger.error(f"{day}: fetch failed: {type(e).__name__}: {e}")
            self.stats.days_failed += 1
            self.stats.failed_days.append(day)
            return

        # ESPN's older data occasionally lists a game twice under a second
        # event id, sometimes as a 0-0 final. Keep one row per matchup per day.
        seen: set[tuple[str, str]] = set()
        for event in scoreboard.get("events") or []:
            try:
                reason = event_skip_reason(event)
                if reason is not None:
                    self.stats.skipped[reason] += 1
                    continue
                game = parse_event(event)
                if game["status"] in FINAL_STATUSES and game["home_score"] == game["away_score"]:
                    self.stats.skipped["final_without_winner"] += 1
                    continue
                matchup = (game["home_abbr"], game["away_abbr"])
                if matchup in seen:
                    self.stats.skipped["duplicate_matchup"] += 1
                    continue
                seen.add(matchup)
                self._store(game)
            except Exception as e:
                logger.error(f"{day}: event {event.get('id')} failed: {type(e).__name__}: {e}")
                self.stats.games_failed += 1

    def run(self, start_date: date, end_date: date) -> BackfillStats:
        """Backfill every day from start_date to end_date inclusive."""
        if end_date < start_date:
            raise ValueError(f"end_date {end_date} is before start_date {start_date}")
        day = start_date
        while day <= end_date:
            self.process_day(day)
            if day.day == 1:
                logger.info(f"Reached {day}: {self.stats.games_stored} games so far")
            day += timedelta(days=1)
        return self.stats


def resolve_date_range(
    today: date,
    start_date: date | None = None,
    end_date: date | None = None,
    days: int | None = None,
    days_ahead: int = 0,
) -> tuple[date, date]:
    """
    Work out the inclusive date range to load.

    Explicit start/end dates win. Otherwise the range runs from ``days`` days
    before today (or the default season start) to ``days_ahead`` days after today.
    """
    if days is not None and days < 0:
        raise ValueError("--days must be >= 0")
    if days_ahead < 0:
        raise ValueError("--days-ahead must be >= 0")
    if start_date is None:
        start_date = today - timedelta(days=days) if days is not None else DEFAULT_START_DATE
    if end_date is None:
        end_date = today + timedelta(days=days_ahead)
    return start_date, end_date


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill NBA games from ESPN")
    parser.add_argument(
        "--start-date",
        type=date.fromisoformat,
        default=None,
        help=f"First game date, YYYY-MM-DD (default: {DEFAULT_START_DATE}, or see --days)",
    )
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=None,
        help="Last game date, YYYY-MM-DD (default: today, US Eastern, plus --days-ahead)",
    )
    parser.add_argument("--days", type=int, default=None, help="Start this many days before today")
    parser.add_argument(
        "--days-ahead", type=int, default=0, help="End this many days after today (default: 0)"
    )
    parser.add_argument("--dry-run", action="store_true", help="Parse only; no database writes")
    parser.add_argument("--no-cache", action="store_true", help="Do not read or write raw cache")
    parser.add_argument(
        "--interval", type=float, default=0.3, help="Seconds between requests (default: 0.3)"
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    try:
        start_date, end_date = resolve_date_range(
            eastern_today(), args.start_date, args.end_date, args.days, args.days_ahead
        )
    except ValueError as e:
        parser.error(str(e))
    client_kwargs = {"interval_seconds": args.interval}
    if args.no_cache:
        client_kwargs["cache_dir"] = None
    client = ESPNClient(**client_kwargs)
    repo = None if args.dry_run else DatabaseRepository()

    logger.info(f"ESPN backfill {start_date} -> {end_date} (dry_run={args.dry_run})")
    stats = ESPNBackfiller(client=client, repo=repo).run(start_date, end_date)
    print(stats.summary())
    return 0 if stats.ok else 1


if __name__ == "__main__":
    sys.exit(main())
