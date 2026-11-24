"""
Parsing of Betman Proto (프로토 승부식) round responses.

Only NBA win/loss (일반 승패) lines are kept; handicap, under/over, odd/even and
other sports are ignored (docs/PRD.md section 6). The response format is
described in docs/data_sources/betman.md.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from src.teams import resolve_team_abbr

logger = logging.getLogger(__name__)

NBA_LEAGUE_CODE = "BK002"

# `handi` code of the win/loss market: 0 before the April 2026 revamp, 21 after it.
# After the revamp code 0 belongs to other markets (e.g. 승N패), so a code alone is
# not enough: see _is_moneyline.
MONEYLINE_CODES: frozenset[int] = frozenset({0, 21})
PRE_REVAMP_MONEYLINE_CODE = 0
POST_REVAMP_MONEYLINE_CODE = 21
MONEYLINE_NAME = "일반 승패"  # betTypNm of the win/loss market; empty before the revamp

# gameResult codes of a win/loss line. Anything else that is set means the line was voided.
RESULT_HOME = "0"
RESULT_AWAY = "2"

# sgl codes that allow buying the game on its own (한경기구매).
SINGLE_ALLOWED_CODES: frozenset[str] = frozenset({"1", "2"})

# Betman timestamps without an offset (CHG_DTM) are Korean time.
KST = ZoneInfo("Asia/Seoul")


@dataclass(frozen=True)
class ProtoLine:
    """One NBA win/loss line of a Proto round."""

    gm_ts: int
    match_seq: int
    tipoff_utc: datetime
    sale_end_utc: datetime
    home_abbr: str
    away_abbr: str
    home_odds: float
    away_odds: float
    single_allowed: bool
    result: str | None  # "home" | "away" | "void" | None (no result yet)
    home_score: int | None
    away_score: int | None


@dataclass(frozen=True)
class OddsChange:
    """One odds change Betman announced for a line while it was on sale."""

    match_seq: int
    changed_at_utc: datetime
    home_odds_before: float
    away_odds_before: float
    home_odds_after: float
    away_odds_after: float


@dataclass(frozen=True)
class ProtoRound:
    """The NBA win/loss content of one Proto round."""

    gm_ts: int
    sale_start_utc: datetime | None
    sale_end_utc: datetime | None
    lines: list[ProtoLine]
    changes: list[OddsChange]
    skipped: Counter = field(default_factory=Counter)
    total_rows: int = 0
    # match_seq of win/loss rows that are listed without odds: cancelled lines.
    voided_seqs: list[int] = field(default_factory=list)


def _from_epoch_ms(value: Any) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC)


def _parse_change_time(value: str) -> datetime:
    """CHG_DTM is YYYYMMDDHHMMSS plus optional microseconds, in Korean time."""
    text = str(value)
    fmt = "%Y%m%d%H%M%S%f" if len(text) > 14 else "%Y%m%d%H%M%S"
    return datetime.strptime(text, fmt).replace(tzinfo=KST).astimezone(UTC)


def _parse_result(row: dict[str, Any]) -> str | None:
    if str(row.get("gameReject") or "0") != "0" or str(row.get("buyReject") or "0") != "0":
        return "void"
    code = row.get("gameResult")
    if code is None or code == "":
        return None
    code = str(code)
    if code == RESULT_HOME:
        return "home"
    if code == RESULT_AWAY:
        return "away"
    return "void"


def _parse_scores(value: Any) -> tuple[int | None, int | None]:
    """mchScore is "home:away"."""
    try:
        home, away = str(value).split(":")
        return int(home), int(away)
    except (TypeError, ValueError):
        return None, None


def _is_moneyline(row: dict[str, Any]) -> bool:
    """
    Whether a row is a plain two-way win/loss line.

    The market code depends on the era: 21 after the April 2026 revamp, 0 before
    it (when betTypNm was empty). Rows with a draw price or a handicap value are
    other markets whatever their code.
    """
    name = row.get("betTypNm")
    code = row.get("handi")
    if name:
        if name != MONEYLINE_NAME or code != POST_REVAMP_MONEYLINE_CODE:
            return False
    elif code not in MONEYLINE_CODES:
        return False
    return not row.get("drawAllot") and not row.get("winHandi") and not row.get("loseHandi")


def _parse_line(
    gm_ts: int, row: dict[str, Any], skipped: Counter, voided_seqs: list[int]
) -> ProtoLine | None:
    home_abbr = resolve_team_abbr(row.get("homeId"))
    away_abbr = resolve_team_abbr(row.get("awayId"))
    if home_abbr is None or away_abbr is None:
        logger.warning(
            "Round %s match %s: unknown team code (%r vs %r); line skipped",
            gm_ts,
            row.get("matchSeq"),
            row.get("homeId"),
            row.get("awayId"),
        )
        skipped["unknown_team"] += 1
        return None
    home_odds = float(row.get("winAllot") or 0.0)
    away_odds = float(row.get("loseAllot") or 0.0)
    if home_odds <= 0 or away_odds <= 0:
        skipped["no_odds"] += 1
        voided_seqs.append(int(row["matchSeq"]))
        return None
    if row.get("gameDate") is None or row.get("endDate") is None:
        skipped["no_time"] += 1
        return None
    home_score, away_score = _parse_scores(row.get("mchScore"))
    return ProtoLine(
        gm_ts=gm_ts,
        match_seq=int(row["matchSeq"]),
        tipoff_utc=_from_epoch_ms(row["gameDate"]),
        sale_end_utc=_from_epoch_ms(row["endDate"]),
        home_abbr=home_abbr,
        away_abbr=away_abbr,
        home_odds=home_odds,
        away_odds=away_odds,
        single_allowed=str(row.get("sgl")) in SINGLE_ALLOWED_CODES,
        result=_parse_result(row),
        home_score=home_score,
        away_score=away_score,
    )


def _parse_changes(payload: dict[str, Any], match_seqs: set[int]) -> list[OddsChange]:
    changes = []
    for item in payload.get("tooltipList") or []:
        if item.get("GM_SEQ") not in match_seqs:
            continue
        odds = [
            item.get(key) or 0
            for key in ("BCHG_W_ODDS", "BCHG_L_ODDS", "ACHG_W_ODDS", "ACHG_L_ODDS")
        ]
        if min(odds) <= 0 or not item.get("CHG_DTM"):
            continue
        changes.append(
            OddsChange(
                match_seq=int(item["GM_SEQ"]),
                changed_at_utc=_parse_change_time(item["CHG_DTM"]),
                home_odds_before=odds[0] / 100,
                away_odds_before=odds[1] / 100,
                home_odds_after=odds[2] / 100,
                away_odds_after=odds[3] / 100,
            )
        )
    return sorted(changes, key=lambda change: change.changed_at_utc)


def parse_round(payload: dict[str, Any]) -> ProtoRound:
    """
    Extract the NBA win/loss lines and their odds changes from one round response.

    Lines whose teams are not NBA teams or that carry no odds are left out and
    counted in ``skipped``. A line that was rejected or settled as anything
    other than a home or away win has result "void".
    """
    lottery = payload.get("currentLottery") or {}
    gm_ts = int(payload.get("gmTs") or lottery.get("gmTs") or 0)
    schedules = payload.get("compSchedules") or {}
    keys = schedules.get("keys") or []
    rows = [dict(zip(keys, row, strict=False)) for row in schedules.get("datas") or []]

    nba_rows = [row for row in rows if row.get("leagueCode") == NBA_LEAGUE_CODE]
    moneyline_rows = sorted(
        (row for row in nba_rows if _is_moneyline(row)), key=lambda row: row["matchSeq"]
    )
    if nba_rows and not moneyline_rows:
        logger.warning(
            "Round %s has %d NBA rows but no moneyline rows (handi codes seen: %s)",
            gm_ts,
            len(nba_rows),
            sorted({row.get("handi") for row in nba_rows}),
        )

    skipped: Counter = Counter()
    voided_seqs: list[int] = []
    lines: list[ProtoLine] = []
    seen_games: dict[tuple, int] = {}
    for row in moneyline_rows:
        line = _parse_line(gm_ts, row, skipped, voided_seqs)
        if line is None:
            continue
        game_key = (line.home_abbr, line.away_abbr, line.tipoff_utc)
        if game_key in seen_games:
            logger.warning(
                "Round %s: match %s is a second win/loss row for the game of match %s; skipped",
                gm_ts,
                line.match_seq,
                seen_games[game_key],
            )
            skipped["duplicate"] += 1
            continue
        seen_games[game_key] = line.match_seq
        lines.append(line)

    return ProtoRound(
        gm_ts=gm_ts,
        sale_start_utc=_from_epoch_ms(lottery.get("saleStartDate")),
        sale_end_utc=_from_epoch_ms(lottery.get("saleEndDate")),
        lines=lines,
        changes=_parse_changes(payload, {line.match_seq for line in lines}),
        skipped=skipped,
        total_rows=len(rows),
        voided_seqs=voided_seqs,
    )
