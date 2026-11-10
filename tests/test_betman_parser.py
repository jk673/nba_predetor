"""
Tests for parsing Betman Proto round responses into NBA win/loss lines.

Fixtures are trimmed copies of real responses: round 250140 (November 2025,
before the April 2026 revamp) and round 260133 (November 2026, after it).
"""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from src.betman.parser import MONEYLINE_CODES, parse_round

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "betman"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def by_seq(parsed, match_seq: int):
    matches = [line for line in parsed.lines if line.match_seq == match_seq]
    assert len(matches) == 1, f"expected one line for match_seq {match_seq}, got {len(matches)}"
    return matches[0]


def set_row(payload: dict, match_seq: int, **columns) -> None:
    """Overwrite columns of the row with this matchSeq."""
    keys = payload["compSchedules"]["keys"]
    seq_index = keys.index("matchSeq")
    for row in payload["compSchedules"]["datas"]:
        if row[seq_index] == match_seq:
            for column, value in columns.items():
                row[keys.index(column)] = value
            return
    raise AssertionError(f"no row with matchSeq {match_seq}")


def set_column(payload: dict, column: str, func) -> None:
    """Apply func(row_dict, value) to one column of every row."""
    keys = payload["compSchedules"]["keys"]
    index = keys.index(column)
    for row in payload["compSchedules"]["datas"]:
        row[index] = func(dict(zip(keys, row, strict=True)), row[index])


def test_parse_round_keeps_only_nba_moneyline_lines():
    r = parse_round(load_fixture("round_250140.json"))
    assert r.gm_ts == 250140
    assert [line.match_seq for line in r.lines] == [120, 124, 128, 132, 136, 140, 144, 148, 152]
    assert r.total_rows == 39


def test_parse_round_reads_odds_teams_and_result():
    line = by_seq(parse_round(load_fixture("round_250140.json")), 120)
    assert line.gm_ts == 250140
    assert (line.home_abbr, line.away_abbr) == ("bos", "det")
    assert (line.home_odds, line.away_odds) == (1.84, 1.65)
    assert line.tipoff_utc == datetime(2025, 11, 26, 22, 0, tzinfo=UTC)
    assert line.sale_end_utc == datetime(2025, 11, 26, 14, 0, tzinfo=UTC)
    assert (line.result, line.home_score, line.away_score) == ("home", 117, 114)
    assert line.single_allowed is False


def test_parse_round_away_win_single_allowed_and_alias():
    r = parse_round(load_fixture("round_250140.json"))
    gs = by_seq(r, 144)
    assert (gs.result, gs.home_score, gs.away_score, gs.single_allowed) == ("away", 100, 104, True)
    assert by_seq(r, 152).away_abbr == "phx"  # Betman writes "PHO"


def test_parse_round_reads_odds_changes_in_utc_order():
    r = parse_round(load_fixture("round_250140.json"))
    bos = [c for c in r.changes if c.match_seq == 120]
    assert len(bos) == 1
    assert (bos[0].home_odds_before, bos[0].away_odds_before) == (2.11, 1.48)
    assert (bos[0].home_odds_after, bos[0].away_odds_after) == (1.84, 1.65)
    assert bos[0].changed_at_utc.strftime("%Y-%m-%d %H:%M") == "2025-11-26 11:15"  # 20:15 KST
    assert bos[0].changed_at_utc.tzinfo is not None
    gs = [c for c in r.changes if c.match_seq == 144]
    assert [c.home_odds_after for c in gs] == [1.68, 1.58, 1.41, 1.49]
    assert r.changes == sorted(r.changes, key=lambda c: c.changed_at_utc)
    assert {c.match_seq for c in r.changes} <= {line.match_seq for line in r.lines}
    assert r.sale_start_utc == datetime(2025, 11, 26, 4, 10, tzinfo=UTC)


def test_parse_round_post_revamp_fixture_has_one_line_per_game():
    r = parse_round(load_fixture("round_post_revamp.json"))
    assert 21 in MONEYLINE_CODES
    assert len(r.lines) == 19
    assert len({(line.home_abbr, line.away_abbr, line.tipoff_utc) for line in r.lines}) == 19
    mil = by_seq(r, 3601)
    assert (mil.home_abbr, mil.away_abbr, mil.home_odds, mil.away_odds) == (
        "mil",
        "bos",
        5.32,
        1.04,
    )
    assert (mil.result, mil.home_score, mil.away_score, mil.single_allowed) == (
        "away",
        97,
        117,
        True,
    )
    assert by_seq(r, 3593).away_abbr == "utah"  # Betman writes "UTA"
    assert sum(line.result is None for line in r.lines) == 6  # not played when captured
    assert not r.skipped


def test_parse_round_warns_when_nba_rows_exist_but_no_moneyline(caplog):
    payload = load_fixture("round_250140.json")
    set_column(payload, "handi", lambda row, value: 99 if value == 0 else value)
    with caplog.at_level(logging.WARNING):
        r = parse_round(payload)
    assert r.lines == []
    assert "NBA rows but no moneyline" in caplog.text


def test_parse_round_void_and_unbettable_rows():
    payload = load_fixture("round_250140.json")
    set_row(payload, match_seq=124, gameResult="4")  # void
    set_row(payload, match_seq=128, winAllot=0.0, loseAllot=0.0)
    set_row(payload, match_seq=132, homeId="EAST")  # All-Star and the like
    set_row(payload, match_seq=136, gameResult=None, mchScore=None)  # not played yet
    set_row(payload, match_seq=140, gameReject="1")
    r = parse_round(payload)
    seqs = [line.match_seq for line in r.lines]
    assert by_seq(r, 124).result == "void"
    assert 128 not in seqs and r.skipped["no_odds"] == 1
    assert 132 not in seqs and r.skipped["unknown_team"] == 1
    assert (by_seq(r, 136).result, by_seq(r, 136).home_score) == (None, None)
    assert by_seq(r, 140).result == "void"


def test_parse_round_empty_payload():
    r = parse_round({"gmTs": 130020, "compSchedules": {"keys": [], "datas": []}})
    assert r.gm_ts == 130020
    assert (r.lines, r.changes, r.total_rows, r.sale_start_utc) == ([], [], 0, None)
