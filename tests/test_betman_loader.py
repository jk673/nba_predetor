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
LEGACY = "synthetic_legacy_190901.json"
ROUND_ID = 190901
ORL_NO_GAME_ID = 9800711
TIPOFF = datetime(2019, 8, 8, 21, 40, tzinfo=UTC)  # 17:40 US Eastern, 8 August
SALE_START = datetime(2019, 8, 8, 3, 0, tzinfo=UTC)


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
            "season": 2019,
            "home_team_id": repo.get_or_create_team(abbr=home).id,
            "away_team_id": repo.get_or_create_team(abbr=away).id,
            "home_score": home_score,
            "away_score": away_score,
            "status": status,
        }
    )


def make_line(match_seq=1, tipoff=TIPOFF, home="orl", away="no", result=None, **overrides):
    values = {
        "gm_ts": ROUND_ID,
        "match_seq": match_seq,
        "tipoff_utc": tipoff,
        "sale_end_utc": tipoff,
        "home_abbr": home,
        "away_abbr": away,
        "home_odds": 2.63,
        "away_odds": 1.37,
        "single_allowed": False,
        "result": result,
        "home_score": None,
        "away_score": None,
    }
    values.update(overrides)
    return ProtoLine(**values)


def make_round(lines, changes=(), sale_start=SALE_START):
    return ProtoRound(
        gm_ts=ROUND_ID,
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
    add_game(repo, ORL_NO_GAME_ID, date(2019, 8, 8), "orl", "no", 131, 89, "Finished")

    stats = store_round(repo, parse_round(load_fixture(LEGACY)))

    assert (stats.lines, stats.matched, stats.unmatched) == (3, 1, 2)
    lines = repo.get_proto_lines(ROUND_ID)
    assert len(lines) == 3
    line = one(lines, match_seq=711)
    assert line.game_id == ORL_NO_GAME_ID
    assert (line.home_odds, line.away_odds, line.result) == (2.63, 1.37, "home")
    assert (line.home_score, line.away_score, line.single_allowed) == (131, 89, False)
    assert line.tipoff_utc == naive(TIPOFF)
    assert line.home_team_id == repo.get_team_by_abbreviation("orl").id
    assert line.away_team_id == repo.get_team_by_abbreviation("no").id
    assert one(lines, match_seq=723).game_id is None


def test_store_round_is_idempotent(repo):
    parsed = parse_round(load_fixture(LEGACY))

    first = store_round(repo, parsed)
    second = store_round(repo, parsed)

    assert len(repo.get_proto_lines(ROUND_ID)) == 3
    assert first.snapshots_added == 6  # three openings and three changes
    assert second.snapshots_added == 0


def test_store_round_writes_opening_and_change_snapshots(repo):
    store_round(repo, parse_round(load_fixture(LEGACY)))
    lines = repo.get_proto_lines(ROUND_ID)

    assert snapshots(repo, one(lines, match_seq=711).id) == [
        ("opening", naive(SALE_START), 2.77, 1.33),
        ("change_notice", datetime(2019, 8, 8, 10, 37, 12, 345678), 2.63, 1.37),
    ]
    assert snapshots(repo, one(lines, match_seq=723).id) == [
        ("opening", naive(SALE_START), 1.19, 3.87)
    ]


def test_store_round_without_sale_start_writes_no_opening_snapshot(repo):
    store_round(repo, make_round([make_line()], sale_start=None))

    assert snapshots(repo, repo.get_proto_lines(ROUND_ID)[0].id) == []


def test_store_round_poll_snapshot_only_for_unsettled_lines(repo):
    observed = datetime(2019, 8, 8, 10, 0, tzinfo=UTC)
    parsed = make_round(
        [make_line(1, result=None), make_line(2, home="tor", away="sa", result="away")]
    )

    stats = store_round(repo, parsed, observed_at=observed)

    lines = repo.get_proto_lines(ROUND_ID)
    assert ("poll", naive(observed), 2.63, 1.37) in snapshots(repo, one(lines, match_seq=1).id)
    assert all(s[0] != "poll" for s in snapshots(repo, one(lines, match_seq=2).id))
    assert stats.snapshots_added == 3  # two opening, one poll


def test_rematch_two_days_later_links_to_same_day_game_only(repo):
    add_game(repo, 1, date(2019, 8, 8), "orl", "no")
    add_game(repo, 2, date(2019, 8, 10), "orl", "no")

    store_round(repo, make_round([make_line(1, tipoff=TIPOFF)]))

    assert repo.get_proto_lines(ROUND_ID)[0].game_id == 1


def test_line_is_not_linked_to_a_game_on_another_day(repo):
    add_game(repo, 2, date(2019, 8, 10), "orl", "no")

    stats = store_round(repo, make_round([make_line(1, tipoff=TIPOFF)]))

    assert repo.get_proto_lines(ROUND_ID)[0].game_id is None
    assert (stats.matched, stats.unmatched) == (0, 1)


def test_late_tipoff_uses_us_eastern_date(repo):
    add_game(repo, 7, date(2019, 8, 8), "tor", "sa")
    late = datetime(2019, 8, 9, 3, 0, tzinfo=UTC)  # 23:00 US Eastern, 8 August

    store_round(repo, make_round([make_line(1, tipoff=late, home="tor", away="sa")]))

    assert repo.get_proto_lines(ROUND_ID)[0].game_id == 7


def test_swapped_home_away_is_not_linked(repo):
    add_game(repo, 1, date(2019, 8, 8), "no", "orl")

    stats = store_round(repo, make_round([make_line(1)]))

    assert repo.get_proto_lines(ROUND_ID)[0].game_id is None
    assert stats.unmatched == 1


def test_updated_round_overwrites_result_and_odds(repo):
    store_round(repo, make_round([make_line(1, result=None)]))
    settled = make_line(1, result="home", home_score=131, away_score=89, home_odds=1.7)

    store_round(repo, make_round([settled]))

    line = one(repo.get_proto_lines(ROUND_ID), match_seq=1)
    assert (line.result, line.home_score, line.away_score, line.home_odds) == (
        "home",
        131,
        89,
        1.7,
    )


def test_game_link_is_filled_in_when_the_game_arrives_later(repo):
    store_round(repo, make_round([make_line(1)]))
    assert repo.get_proto_lines(ROUND_ID)[0].game_id is None

    add_game(repo, 1, date(2019, 8, 8), "orl", "no")
    stats = store_round(repo, make_round([make_line(1)]))

    assert repo.get_proto_lines(ROUND_ID)[0].game_id == 1
    assert stats.matched == 1


def test_change_snapshots_keep_every_change_of_a_line(repo):
    store_round(repo, parse_round(load_fixture(LEGACY)))
    line = one(repo.get_proto_lines(ROUND_ID), match_seq=747)

    assert snapshots(repo, line.id) == [
        ("opening", naive(SALE_START), 2.31, 1.47),
        ("change_notice", datetime(2019, 8, 8, 6), 2.39, 1.43),
        ("change_notice", datetime(2019, 8, 8, 15, 17, 5), 2.47, 1.39),
    ]


def test_get_unsettled_proto_rounds(repo):
    past = datetime(2019, 8, 8, 21, 40, tzinfo=UTC)
    future = datetime(2019, 8, 11, 22, 0, tzinfo=UTC)
    now = datetime(2019, 8, 9, 12, 0, tzinfo=UTC)
    store_round(repo, make_round([make_line(1, tipoff=past, result=None, gm_ts=ROUND_ID)]))
    store_round(repo, make_round([make_line(1, tipoff=past, result="home", gm_ts=190902)]))
    store_round(repo, make_round([make_line(1, tipoff=future, result=None, gm_ts=190903)]))

    assert repo.get_unsettled_proto_rounds(now) == [ROUND_ID]


def test_get_proto_lines_without_round_returns_all(repo):
    store_round(repo, make_round([make_line(1, gm_ts=ROUND_ID)]))
    store_round(repo, make_round([make_line(1, gm_ts=190902)]))

    assert [line.gm_ts for line in repo.get_proto_lines()] == [ROUND_ID, 190902]


# --- review fixes -------------------------------------------------------------


def make_round_ex(lines, changes=(), voided=(), skipped=None, total_rows=None):
    return ProtoRound(
        gm_ts=ROUND_ID,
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

    assert one(repo.get_proto_lines(ROUND_ID), match_seq=1).result == "void"
    assert stats.voided == 1


def test_line_missing_from_refetched_round_becomes_void(repo):
    lines = [
        make_line(1, result=None),
        make_line(2, home="tor", away="sa", result=None),
        make_line(3, home="mia", away="mil", result="home"),
    ]
    store_round(repo, make_round_ex(lines))

    store_round(repo, make_round_ex([lines[0]], total_rows=4))

    stored = repo.get_proto_lines(ROUND_ID)
    assert one(stored, match_seq=1).result is None
    assert one(stored, match_seq=2).result == "void"
    assert one(stored, match_seq=3).result == "home"  # settled lines are left alone


def test_empty_response_does_not_void_lines(repo):
    store_round(repo, make_round_ex([make_line(1, result=None)]))

    store_round(repo, make_round_ex([], total_rows=0))

    assert one(repo.get_proto_lines(ROUND_ID), match_seq=1).result is None


def test_skipped_rows_are_carried_into_stats(repo):
    stats = store_round(repo, make_round_ex([make_line(1)], skipped={"unknown_team": 2}))

    assert stats.skipped["unknown_team"] == 2


def test_consistent_change_chain_has_no_breaks(repo):
    stats = store_round(repo, parse_round(load_fixture(LEGACY)))

    assert stats.chain_breaks == 0


def test_broken_change_chain_is_counted(repo, caplog):
    changes = [
        OddsChange(1, datetime(2019, 8, 8, 8, 0, tzinfo=UTC), 2.31, 1.47, 2.39, 1.43),
        # "before" does not continue from the previous "after": a change is missing
        OddsChange(1, datetime(2019, 8, 8, 9, 0, tzinfo=UTC), 2.41, 1.42, 2.47, 1.39),
    ]
    line = make_line(1, home_odds=1.50, away_odds=2.10)  # nor does the last change match

    stats = store_round(repo, make_round_ex([line], changes))

    assert stats.chain_breaks == 2
    assert str(ROUND_ID) in caplog.text
