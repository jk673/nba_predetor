"""
Storing parsed Proto rounds: lines, odds snapshots and links to games.

A line is linked to the game with the same home team, the same away team and
the same US Eastern calendar day as its tip-off (the convention of
``games.date``). No neighbouring days are tried: the same two teams can meet
again within days, and a wrong link would attach odds to the wrong game.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from src.betman.parser import ProtoLine, ProtoRound
from src.db.repository import DatabaseRepository

logger = logging.getLogger(__name__)

GAME_DATE_TZ = ZoneInfo("America/New_York")

SOURCE_OPENING = "opening"
SOURCE_CHANGE = "change_notice"
SOURCE_POLL = "poll"


@dataclass
class StoreStats:
    """Counters for stored rounds."""

    lines: int = 0
    matched: int = 0
    unmatched: int = 0
    snapshots_added: int = 0
    voided: int = 0  # stored lines marked void because Betman withdrew them
    chain_breaks: int = 0  # gaps found in the announced odds-change history
    skipped: Counter = field(default_factory=Counter)  # rows the parser left out, by reason

    def add(self, other: StoreStats) -> None:
        self.lines += other.lines
        self.matched += other.matched
        self.unmatched += other.unmatched
        self.snapshots_added += other.snapshots_added
        self.voided += other.voided
        self.chain_breaks += other.chain_breaks
        self.skipped.update(other.skipped)

    def skipped_text(self) -> str:
        return ", ".join(f"{k}={v}" for k, v in sorted(self.skipped.items())) or "none"


def _chain_breaks(line: ProtoLine, changes: list) -> int:
    """
    Count gaps in a line's change history.

    Each change should start from the odds the previous one ended with, and the
    last one should end with the line's current odds. A gap means the opening
    odds or the odds at some moment cannot be trusted for this line.
    """
    breaks = 0
    previous: tuple[float, float] | None = None
    for change in changes:
        before = (round(change.home_odds_before, 2), round(change.away_odds_before, 2))
        if previous is not None and before != previous:
            breaks += 1
        previous = (round(change.home_odds_after, 2), round(change.away_odds_after, 2))
    if previous is not None and previous != (round(line.home_odds, 2), round(line.away_odds, 2)):
        breaks += 1
    return breaks


def _naive_utc(moment: datetime) -> datetime:
    """Datetimes are stored as naive UTC."""
    return moment.astimezone(UTC).replace(tzinfo=None)


def _line_data(repo: DatabaseRepository, line: ProtoLine, team_ids: dict[str, int]) -> dict:
    for abbr in (line.home_abbr, line.away_abbr):
        if abbr not in team_ids:
            team_ids[abbr] = repo.get_or_create_team(abbr=abbr).id
    home_team_id, away_team_id = team_ids[line.home_abbr], team_ids[line.away_abbr]
    game = repo.find_game_by_teams(
        line.tipoff_utc.astimezone(GAME_DATE_TZ).date(), home_team_id, away_team_id
    )
    return {
        "gm_ts": line.gm_ts,
        "match_seq": line.match_seq,
        "game_id": game.game_id if game is not None else None,
        "tipoff_utc": _naive_utc(line.tipoff_utc),
        "sale_end_utc": _naive_utc(line.sale_end_utc),
        "home_team_id": home_team_id,
        "away_team_id": away_team_id,
        "home_odds": line.home_odds,
        "away_odds": line.away_odds,
        "single_allowed": line.single_allowed,
        "result": line.result,
        "home_score": line.home_score,
        "away_score": line.away_score,
    }


def store_round(
    repo: DatabaseRepository, parsed: ProtoRound, observed_at: datetime | None = None
) -> StoreStats:
    """
    Store the lines of one parsed round and their odds history.

    Safe to repeat: lines are upserted and snapshots already stored are skipped.

    Snapshots written per line:
    - "opening": odds when the round went on sale (the odds before the line's
      first announced change, or its current odds if it never changed).
      Skipped when the round's sale start is unknown.
    - "change_notice": one per announced change, with the odds after it.
    - "poll": the current odds at ``observed_at``, only when ``observed_at``
      is given and the line has no result yet.

    A stored line without a result is marked "void" when the round now lists it
    without odds, or no longer lists it at all (unless the response has no rows).
    """
    stats = StoreStats()
    stats.skipped.update(parsed.skipped)
    team_ids: dict[str, int] = {}
    changes_by_seq: dict[int, list] = {}
    for change in parsed.changes:
        changes_by_seq.setdefault(change.match_seq, []).append(change)

    for line in parsed.lines:
        data = _line_data(repo, line, team_ids)
        record = repo.upsert_proto_line(data)
        stats.lines += 1
        if data["game_id"] is None:
            stats.unmatched += 1
        else:
            stats.matched += 1

        changes = changes_by_seq.get(line.match_seq, [])
        breaks = _chain_breaks(line, changes)
        if breaks:
            logger.warning(
                "Round %s match %s: odds-change history has %d gap(s)",
                line.gm_ts,
                line.match_seq,
                breaks,
            )
            stats.chain_breaks += breaks
        snapshots: list[tuple[datetime, float, float, str]] = []
        if parsed.sale_start_utc is not None:
            if changes:
                opening = (changes[0].home_odds_before, changes[0].away_odds_before)
            else:
                opening = (line.home_odds, line.away_odds)
            snapshots.append((parsed.sale_start_utc, *opening, SOURCE_OPENING))
        snapshots.extend(
            (c.changed_at_utc, c.home_odds_after, c.away_odds_after, SOURCE_CHANGE) for c in changes
        )
        if observed_at is not None and line.result is None:
            snapshots.append((observed_at, line.home_odds, line.away_odds, SOURCE_POLL))

        for moment, home_odds, away_odds, source in snapshots:
            if repo.add_proto_snapshot(record.id, _naive_utc(moment), home_odds, away_odds, source):
                stats.snapshots_added += 1

    # Lines Betman withdrew after we stored them must not stay looking bettable.
    for match_seq in parsed.voided_seqs:
        if repo.void_proto_line(parsed.gm_ts, match_seq):
            stats.voided += 1
    if parsed.total_rows > 0:
        keep = {line.match_seq for line in parsed.lines} | set(parsed.voided_seqs)
        stats.voided += repo.void_missing_proto_lines(parsed.gm_ts, keep)
    return stats
