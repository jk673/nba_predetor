"""
Tests for storing parsed Proto rounds: lines, odds snapshots and links to games.
"""

import json
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from src.betman.loader import store_round
from src.betman.parser import OddsChange, ProtoLine, ProtoRound, parse_round
from src.db.repository import DatabaseRepository

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "betman"
BOS_DET_GAME_ID = 401810001
TIPOFF = datetime(2025, 11, 26, 22, 0, tzinfo=UTC)  # 17:00 US Eastern, 26 November
SALE_START = datetime(2025, 11, 26, 4, 10, tzinfo=UTC)


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def naive(moment: datetime) -> datetime:
    """Datetimes are stored as naive UTC."""
    return moment.astimezone(UTC).replace(tzinfo=None)


@pytest.fixture
def repo(tmp_path):
    return DatabaseRepository(f"sqlite:///{tmp_path}/proto.db")


def add_game(repo, game_id, day, home, away, home_score=None, away_score=None, status="Scheduled"):
    return repo.upsert_game(
        {
            "game_id": game_id,
            "date": day,
            "season": 2025,
            "home_team_id": repo.get_or_create_team(abbr=home).id,
            "away_team_id": repo.get_or_create_team(abbr=away).id,
            "home_score": home_score,
            "away_score": away_score,
            "status": status,
        }
    )


def make_line(match_seq=1, tipoff=TIPOFF, home="bos", away="det", result=None, **overrides):
    values = {
        "gm_ts": 250140,
        "match_seq": match_seq,
        "tipoff_utc": tipoff,
        "sale_end_utc": tipoff,
        "home_abbr": home,
        "away_abbr": away,
        "home_odds": 1.84,
        "away_odds": 1.65,
        "single_allowed": False,
        "result": result,
        "home_score": None,
        "away_score": None,
    }
    values.update(overrides)
    return ProtoLine(**values)


def make_round(lines, changes=(), sale_start=SALE_START):
    return ProtoRound(
        gm_ts=250140,
        sale_start_utc=sale_start,
        sale_end_utc=None,
        lines=list(lines),
        changes=list(changes),
        skipped=Counter(),
        total_rows=len(lines),
    )


def one(records, **where):
    matches = [r for r in records if all(getattr(r, k) == v for k, v in where.items())]
    assert len(matches) == 1, f"expected one record for {where}, got {len(matches)}"
    return matches[0]


def snapshots(repo, line_id):
    return [
        (s.source, s.observed_at, s.home_odds, s.away_odds)
        for s in repo.get_proto_snapshots(line_id)
    ]


def test_store_round_inserts_lines_and_links_games(repo):
    add_game(repo, BOS_DET_GAME_ID, date(2025, 11, 26), "bos", "det", 117, 114, "Finished")

    stats = store_round(repo, parse_round(load_fixture("round_250140.json")))

    assert (stats.lines, stats.matched, stats.unmatched) == (9, 1, 8)
    lines = repo.get_proto_lines(250140)
    assert len(lines) == 9
    line = one(lines, match_seq=120)
    assert line.game_id == BOS_DET_GAME_ID
    assert (line.home_odds, line.away_odds, line.result) == (1.84, 1.65, "home")
    assert (line.home_score, line.away_score, line.single_allowed) == (117, 114, False)
    assert line.tipoff_utc == naive(TIPOFF)
    assert line.home_team_id == repo.get_team_by_abbreviation("bos").id
    assert one(lines, match_seq=124).game_id is None


def test_store_round_is_idempotent(repo):
    parsed = parse_round(load_fixture("round_250140.json"))

    first = store_round(repo, parsed)
    second = store_round(repo, parsed)

    assert len(repo.get_proto_lines(250140)) == 9
    assert first.snapshots_added > 0
    assert second.snapshots_added == 0


def test_store_round_writes_opening_and_change_snapshots(repo):
    store_round(repo, parse_round(load_fixture("round_250140.json")))
    lines = repo.get_proto_lines(250140)

    changed = snapshots(repo, one(lines, match_seq=120).id)
    assert [(s[0], s[2], s[3]) for s in changed] == [
        ("opening", 2.11, 1.48),
        ("change_notice", 1.84, 1.65),
    ]
    assert changed[0][1] == naive(SALE_START)
    assert changed[1][1].strftime("%Y-%m-%d %H:%M") == "2025-11-26 11:15"

    unchanged = snapshots(repo, one(lines, match_seq=124).id)
    assert unchanged == [("opening", naive(SALE_START), 2.92, 1.24)]


def test_store_round_without_sale_start_writes_no_opening_snapshot(repo):
    store_round(repo, make_round([make_line()], sale_start=None))

    assert snapshots(repo, repo.get_proto_lines(250140)[0].id) == []


def test_store_round_poll_snapshot_only_for_unsettled_lines(repo):
    observed = datetime(2025, 11, 26, 10, 0, tzinfo=UTC)
    parsed = make_round(
        [make_line(1, result=None), make_line(2, home="gs", away="hou", result="away")]
    )

    stats = store_round(repo, parsed, observed_at=observed)

    lines = repo.get_proto_lines(250140)
    assert ("poll", naive(observed), 1.84, 1.65) in snapshots(repo, one(lines, match_seq=1).id)
    assert all(s[0] != "poll" for s in snapshots(repo, one(lines, match_seq=2).id))
    assert stats.snapshots_added == 3  # two opening, one poll


def test_rematch_two_days_later_links_to_same_day_game_only(repo):
    add_game(repo, 1, date(2025, 11, 26), "bos", "det")
    add_game(repo, 2, date(2025, 11, 28), "bos", "det")

    store_round(repo, make_round([make_line(1, tipoff=TIPOFF)]))

    assert repo.get_proto_lines(250140)[0].game_id == 1


def test_line_is_not_linked_to_a_game_on_another_day(repo):
    add_game(repo, 2, date(2025, 11, 28), "bos", "det")

    stats = store_round(repo, make_round([make_line(1, tipoff=TIPOFF)]))

    assert repo.get_proto_lines(250140)[0].game_id is None
    assert (stats.matched, stats.unmatched) == (0, 1)


def test_late_tipoff_uses_us_eastern_date(repo):
    add_game(repo, 7, date(2025, 11, 26), "gs", "hou")
    late = datetime(2025, 11, 27, 3, 0, tzinfo=UTC)  # 22:00 US Eastern, 26 November

    store_round(repo, make_round([make_line(1, tipoff=late, home="gs", away="hou")]))

    assert repo.get_proto_lines(250140)[0].game_id == 7


def test_swapped_home_away_is_not_linked(repo):
    add_game(repo, 1, date(2025, 11, 26), "det", "bos")

    stats = store_round(repo, make_round([make_line(1)]))

    assert repo.get_proto_lines(250140)[0].game_id is None
    assert stats.unmatched == 1


def test_updated_round_overwrites_result_and_odds(repo):
    store_round(repo, make_round([make_line(1, result=None)]))
    settled = make_line(1, result="home", home_score=117, away_score=114, home_odds=1.7)

    store_round(repo, make_round([settled]))

    line = one(repo.get_proto_lines(250140), match_seq=1)
    assert (line.result, line.home_score, line.away_score, line.home_odds) == (
        "home",
        117,
        114,
        1.7,
    )


def test_game_link_is_filled_in_when_the_game_arrives_later(repo):
    store_round(repo, make_round([make_line(1)]))
    assert repo.get_proto_lines(250140)[0].game_id is None

    add_game(repo, 1, date(2025, 11, 26), "bos", "det")
    stats = store_round(repo, make_round([make_line(1)]))

    assert repo.get_proto_lines(250140)[0].game_id == 1
    assert stats.matched == 1


def test_change_snapshots_keep_every_change_of_a_line(repo):
    changes = [
        OddsChange(1, datetime(2025, 11, 26, 8, 28, tzinfo=UTC), 1.73, 1.75, 1.68, 1.80),
        OddsChange(1, datetime(2025, 11, 26, 23, 38, tzinfo=UTC), 1.68, 1.80, 1.58, 1.94),
    ]

    store_round(repo, make_round([make_line(1, home_odds=1.58, away_odds=1.94)], changes))

    assert [(s[0], s[2]) for s in snapshots(repo, repo.get_proto_lines(250140)[0].id)] == [
        ("opening", 1.73),
        ("change_notice", 1.68),
        ("change_notice", 1.58),
    ]


def test_get_unsettled_proto_rounds(repo):
    past = datetime(2025, 11, 26, 22, 0, tzinfo=UTC)
    future = datetime(2025, 11, 29, 22, 0, tzinfo=UTC)
    now = datetime(2025, 11, 27, 12, 0, tzinfo=UTC)
    store_round(repo, make_round([make_line(1, tipoff=past, result=None, gm_ts=250140)]))
    store_round(repo, make_round([make_line(1, tipoff=past, result="home", gm_ts=250141)]))
    store_round(repo, make_round([make_line(1, tipoff=future, result=None, gm_ts=250142)]))

    assert repo.get_unsettled_proto_rounds(now) == [250140]


def test_get_proto_lines_without_round_returns_all(repo):
    store_round(repo, make_round([make_line(1, gm_ts=250140)]))
    store_round(repo, make_round([make_line(1, gm_ts=250141)]))

    assert [line.gm_ts for line in repo.get_proto_lines()] == [250140, 250141]


# --- review fixes -------------------------------------------------------------


def make_round_ex(lines, changes=(), voided=(), skipped=None, total_rows=None):
    return ProtoRound(
        gm_ts=250140,
        sale_start_utc=SALE_START,
        sale_end_utc=None,
        lines=list(lines),
        changes=list(changes),
        skipped=Counter(skipped or {}),
        total_rows=len(lines) if total_rows is None else total_rows,
        voided_seqs=list(voided),
    )


def test_line_cancelled_after_collection_becomes_void(repo):
    store_round(repo, make_round_ex([make_line(1, result=None)]))

    stats = store_round(repo, make_round_ex([], voided=[1], total_rows=5))

    assert one(repo.get_proto_lines(250140), match_seq=1).result == "void"
    assert stats.voided == 1


def test_line_missing_from_refetched_round_becomes_void(repo):
    lines = [
        make_line(1, result=None),
        make_line(2, home="gs", away="hou", result=None),
        make_line(3, home="mia", away="mil", result="home"),
    ]
    store_round(repo, make_round_ex(lines))

    store_round(repo, make_round_ex([lines[0]], total_rows=4))

    stored = repo.get_proto_lines(250140)
    assert one(stored, match_seq=1).result is None
    assert one(stored, match_seq=2).result == "void"
    assert one(stored, match_seq=3).result == "home"  # settled lines are left alone


def test_empty_response_does_not_void_lines(repo):
    store_round(repo, make_round_ex([make_line(1, result=None)]))

    store_round(repo, make_round_ex([], total_rows=0))

    assert one(repo.get_proto_lines(250140), match_seq=1).result is None


def test_skipped_rows_are_carried_into_stats(repo):
    stats = store_round(repo, make_round_ex([make_line(1)], skipped={"unknown_team": 2}))

    assert stats.skipped["unknown_team"] == 2


def test_consistent_change_chain_has_no_breaks(repo):
    stats = store_round(repo, parse_round(load_fixture("round_250140.json")))

    assert stats.chain_breaks == 0


def test_broken_change_chain_is_counted(repo, caplog):
    changes = [
        OddsChange(1, datetime(2025, 11, 26, 8, 0, tzinfo=UTC), 1.73, 1.75, 1.68, 1.80),
        # "before" does not continue from the previous "after": a change is missing
        OddsChange(1, datetime(2025, 11, 26, 9, 0, tzinfo=UTC), 1.60, 1.90, 1.58, 1.94),
    ]
    line = make_line(1, home_odds=1.50, away_odds=2.10)  # nor does the last change match

    stats = store_round(repo, make_round_ex([line], changes))

    assert stats.chain_breaks == 2
    assert "250140" in caplog.text
