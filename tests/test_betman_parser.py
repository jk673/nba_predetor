"""Parse synthetic NBA win/loss rounds in both Betman wire formats."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.betman.parser import MONEYLINE_CODES, parse_round

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "betman"
LEGACY = "synthetic_legacy_190901.json"
POST_REVAMP = "synthetic_post_revamp_310902.json"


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
    r = parse_round(load_fixture(LEGACY))
    assert r.gm_ts == 190901
    assert r.total_rows == 5
    assert [line.match_seq for line in r.lines] == [711, 723, 747]
    assert not r.skipped  # other leagues and markets are filtered before team lookup


def test_parse_round_reads_odds_teams_and_result():
    line = by_seq(parse_round(load_fixture(LEGACY)), 711)
    assert line.gm_ts == 190901
    assert (line.home_abbr, line.away_abbr) == ("orl", "no")
    assert (line.home_odds, line.away_odds) == (2.63, 1.37)
    assert line.tipoff_utc == datetime(2019, 8, 8, 21, 40, tzinfo=UTC)
    assert line.sale_end_utc == datetime(2019, 8, 8, 21, 10, tzinfo=UTC)
    assert (line.result, line.home_score, line.away_score) == ("home", 131, 89)
    assert line.single_allowed is False


def test_parse_round_away_win_single_allowed_and_alias():
    line = by_seq(parse_round(load_fixture(LEGACY)), 723)
    assert (line.home_abbr, line.away_abbr) == ("min", "phx")
    assert (line.result, line.home_score, line.away_score) == ("away", 83, 129)
    assert line.single_allowed is True


def test_parse_round_reads_odds_changes_in_utc_order():
    r = parse_round(load_fixture(LEGACY))
    assert r.sale_start_utc == datetime(2019, 8, 8, 3, tzinfo=UTC)
    assert r.sale_end_utc == datetime(2019, 8, 9, 1, 15, tzinfo=UTC)
    # Input is out of order and includes a change for a discarded market.
    assert [(c.match_seq, c.changed_at_utc) for c in r.changes] == [
        (747, datetime(2019, 8, 8, 6, tzinfo=UTC)),
        (711, datetime(2019, 8, 8, 10, 37, 12, 345678, tzinfo=UTC)),
        (747, datetime(2019, 8, 8, 15, 17, 5, tzinfo=UTC)),
    ]
    assert all(c.changed_at_utc.tzinfo is UTC for c in r.changes)
    assert [(c.home_odds_before, c.away_odds_before) for c in r.changes] == [
        (2.31, 1.47),
        (2.77, 1.33),
        (2.39, 1.43),
    ]
    assert [(c.home_odds_after, c.away_odds_after) for c in r.changes] == [
        (2.39, 1.43),
        (2.63, 1.37),
        (2.47, 1.39),
    ]


def test_parse_round_post_revamp_fixture_has_one_line_per_game():
    r = parse_round(load_fixture(POST_REVAMP))
    assert 21 in MONEYLINE_CODES
    assert r.gm_ts == 310902
    assert r.total_rows == 4
    assert [line.match_seq for line in r.lines] == [821, 835, 859]
    assert len({(line.home_abbr, line.away_abbr, line.tipoff_utc) for line in r.lines}) == 3
    settled = by_seq(r, 821)
    assert (settled.home_abbr, settled.away_abbr) == ("ind", "utah")
    assert (settled.home_odds, settled.away_odds) == (3.73, 1.21)
    assert (settled.result, settled.home_score, settled.away_score) == ("away", 87, 133)
    assert settled.single_allowed is True
    for seq in (835, 859):
        line = by_seq(r, seq)
        assert (line.result, line.home_score, line.away_score) == (None, None, None)
    assert not r.skipped


def test_parse_round_warns_when_nba_rows_exist_but_no_moneyline(caplog):
    payload = load_fixture(LEGACY)
    set_column(payload, "handi", lambda row, value: 99 if value == 0 else value)
    with caplog.at_level(logging.WARNING):
        r = parse_round(payload)
    assert r.lines == []
    assert "NBA rows but no moneyline" in caplog.text


@pytest.mark.parametrize("columns", [{"gameResult": "4"}, {"gameReject": "1"}, {"buyReject": "1"}])
def test_parse_round_void_result_or_rejection(columns):
    payload = load_fixture(LEGACY)
    set_row(payload, match_seq=711, **columns)
    assert by_seq(parse_round(payload), 711).result == "void"


def test_parse_round_empty_payload():
    r = parse_round({"gmTs": 130020, "compSchedules": {"keys": [], "datas": []}})
    assert r.gm_ts == 130020
    assert (r.lines, r.changes, r.total_rows, r.sale_start_utc) == ([], [], 0, None)


# --- review fixes -------------------------------------------------------------


def add_row(payload: dict, base_seq: int, **columns) -> None:
    """Append a copy of the row with matchSeq base_seq, with some columns changed."""
    keys = payload["compSchedules"]["keys"]
    seq_index = keys.index("matchSeq")
    base = next(row for row in payload["compSchedules"]["datas"] if row[seq_index] == base_seq)
    row = list(base)
    for column, value in columns.items():
        row[keys.index(column)] = value
    payload["compSchedules"]["datas"].append(row)


@pytest.mark.parametrize("columns", [{"handi": 0}, {"betTypNm": "승N패"}])
def test_post_revamp_requires_both_moneyline_code_and_name(columns):
    payload = load_fixture(POST_REVAMP)
    set_row(payload, 821, **columns)

    assert [line.match_seq for line in parse_round(payload).lines] == [835, 859]


def test_pre_revamp_three_way_row_is_not_a_moneyline():
    payload = load_fixture(LEGACY)
    set_row(payload, match_seq=711, drawAllot=3.5)

    assert 711 not in [line.match_seq for line in parse_round(payload).lines]


def test_row_with_handicap_values_is_not_a_moneyline():
    payload = load_fixture(LEGACY)
    set_row(payload, match_seq=711, winHandi=1.5, loseHandi=-1.5)

    assert 711 not in [line.match_seq for line in parse_round(payload).lines]


def test_duplicate_moneyline_rows_for_one_game_keep_one_and_count(caplog):
    payload = load_fixture(LEGACY)
    add_row(payload, 711, matchSeq=9002, winAllot=1.5, loseAllot=2.4)

    with caplog.at_level(logging.WARNING):
        r = parse_round(payload)

    assert [line.match_seq for line in r.lines] == [711, 723, 747]
    assert r.skipped["duplicate"] == 1
    assert "9002" in caplog.text


def test_zero_odds_row_is_reported_as_voided():
    payload = load_fixture(LEGACY)
    set_row(payload, match_seq=747, winAllot=0.0, loseAllot=0.0, gameResult="4")

    r = parse_round(payload)

    assert r.skipped == {"no_odds": 1}
    assert r.voided_seqs == [747]
    assert [c.match_seq for c in r.changes] == [711]
    assert 747 not in [line.match_seq for line in r.lines]


def test_row_without_times_is_skipped():
    payload = load_fixture(LEGACY)
    set_row(payload, match_seq=723, gameDate=None)

    r = parse_round(payload)

    assert 723 not in [line.match_seq for line in r.lines]
    assert r.skipped["no_time"] == 1


def test_unknown_team_code_is_logged(caplog):
    payload = load_fixture(LEGACY)
    set_row(payload, match_seq=723, homeId="EAST")

    with caplog.at_level(logging.WARNING):
        r = parse_round(payload)

    assert r.skipped == {"unknown_team": 1}
    assert [line.match_seq for line in r.lines] == [711, 747]
    assert "EAST" in caplog.text
