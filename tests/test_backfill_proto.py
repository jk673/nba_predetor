"""
Tests for the historical Proto round backfill: round walking, resuming and block handling.

All tests are offline; the Betman client is replaced with a fake.
"""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts import backfill_proto
from scripts.backfill_proto import (
    BLOCK_COOLDOWN_SECONDS,
    EMPTY_ROUNDS_TO_STOP,
    ProtoBackfiller,
    round_number,
)
from src.betman.client import BetmanBlockedError
from src.db.repository import DatabaseRepository

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "betman" / "synthetic_legacy_190901.json").read_text(
        encoding="utf-8"
    )
)
NOW = datetime(2026, 11, 11, 9, 0, tzinfo=UTC)
BLOCK = "block"


def round_payload(gm_ts: int) -> dict:
    """Give the synthetic legacy round the number requested by the fake client."""
    payload = copy.deepcopy(FIXTURE)
    payload["gmTs"] = gm_ts
    payload["currentLottery"]["gmTs"] = gm_ts
    return payload


def empty_payload(gm_ts: int) -> dict:
    return {"gmTs": gm_ts, "rsMsg": {"statusCode": "S"}}


class FakeClient:
    """Serves rounds from a dict; a list value is consumed one response per call."""

    def __init__(self, rounds=None, cached=()):
        self.rounds = dict(rounds or {})
        self.cached = set(cached)
        self.calls = []

    def is_cached(self, gm_ts):
        return gm_ts in self.cached

    def get_round(self, gm_ts, now=None, use_cache=True):
        self.calls.append(gm_ts)
        response = self.rounds.get(gm_ts)
        if isinstance(response, list):
            response = response.pop(0) if response else None
        if response == BLOCK:
            raise BetmanBlockedError("connection reset")
        return response if response is not None else empty_payload(gm_ts)


@pytest.fixture
def repo(tmp_path):
    return DatabaseRepository(f"sqlite:///{tmp_path}/backfill.db")


def make_backfiller(client, repo=None):
    sleeps = []
    return ProtoBackfiller(client, repo, sleep_func=sleeps.append), sleeps


def test_round_number_is_two_digit_year_then_sequence():
    assert round_number(2019, 901) == 190901
    assert round_number(2014, 3) == 140003


def test_run_walks_rounds_until_ten_consecutive_empty(repo):
    client = FakeClient({n: round_payload(n) for n in (250001, 250002, 250003)})
    backfiller, _ = make_backfiller(client, repo)

    stats = backfiller.run(2025, 2025, now=NOW)

    assert client.calls == list(range(250001, 250014))
    assert (stats.rounds_fetched, stats.rounds_empty, stats.lines) == (13, 10, 9)
    assert {line.gm_ts for line in repo.get_proto_lines()} == {250001, 250002, 250003}
    assert EMPTY_ROUNDS_TO_STOP == 10


def test_gap_shorter_than_ten_does_not_stop_the_year(repo):
    client = FakeClient({n: round_payload(n) for n in (250001, 250002, 250003, 250009)})
    backfiller, _ = make_backfiller(client, repo)

    backfiller.run(2025, 2025, now=NOW)

    assert 250009 in {line.gm_ts for line in repo.get_proto_lines()}
    assert client.calls[-1] == 250019


def test_leading_empty_rounds_do_not_end_the_year_early(repo):
    # The archive starts partway through its first year: rounds 1..14 do not exist.
    client = FakeClient({140015: round_payload(140015)})
    backfiller, _ = make_backfiller(client, repo)

    backfiller.run(2014, 2014, now=NOW)

    assert {line.gm_ts for line in repo.get_proto_lines()} == {140015}
    assert client.calls[-1] == 140025


def test_year_with_no_rounds_at_all_stops_after_leading_limit():
    client = FakeClient()
    backfiller, _ = make_backfiller(client)

    stats = backfiller.run(2013, 2013, now=NOW)

    assert len(client.calls) == backfill_proto.LEADING_EMPTY_ROUNDS_TO_STOP
    assert stats.lines == 0


def test_rounds_are_iterated_newest_year_first():
    client = FakeClient({240001: round_payload(240001), 250001: round_payload(250001)})
    backfiller, _ = make_backfiller(client)

    backfiller.run(2024, 2025, now=NOW)

    assert client.calls[0] == 250001
    assert client.calls.index(250001) < client.calls.index(240001)


def test_block_cools_down_once_then_continues():
    client = FakeClient({250001: [BLOCK, round_payload(250001)]})
    backfiller, sleeps = make_backfiller(client)

    stats = backfiller.run(2025, 2025, now=NOW)

    assert sleeps == [BLOCK_COOLDOWN_SECONDS] and BLOCK_COOLDOWN_SECONDS == 600
    assert client.calls[:2] == [250001, 250001]
    assert not stats.blocked and stats.lines == 3


def test_second_consecutive_block_stops_the_run():
    client = FakeClient({250001: round_payload(250001), 250002: [BLOCK, BLOCK]})
    backfiller, sleeps = make_backfiller(client)

    stats = backfiller.run(2024, 2025, now=NOW)

    assert stats.blocked
    assert client.calls == [250001, 250002, 250002]
    assert sleeps == [BLOCK_COOLDOWN_SECONDS]


def test_rerun_counts_cached_rounds_separately():
    client = FakeClient({n: round_payload(n) for n in (250001, 250002)}, cached={250001, 250002})
    backfiller, _ = make_backfiller(client)

    stats = backfiller.run(2025, 2025, now=NOW)

    assert (stats.rounds_from_cache, stats.rounds_fetched) == (2, 10)


def test_dry_run_writes_nothing(repo):
    client = FakeClient({250001: round_payload(250001)})
    backfiller, _ = make_backfiller(client, repo=None)

    stats = backfiller.run(2025, 2025, now=NOW)

    assert stats.lines == 3
    assert repo.get_proto_lines() == []


def test_one_broken_round_does_not_stop_the_run(repo):
    broken = round_payload(250001)
    keys = broken["compSchedules"]["keys"]
    broken["compSchedules"]["datas"][0][keys.index("gameDate")] = "not-a-time"
    client = FakeClient({250001: broken, 250002: round_payload(250002)})
    backfiller, _ = make_backfiller(client, repo)

    stats = backfiller.run(2025, 2025, now=NOW)

    assert stats.rounds_failed == 1 and stats.failed_rounds == [250001]
    assert {line.gm_ts for line in repo.get_proto_lines()} == {250002}


def test_summary_reports_unmatched_lines(repo):
    client = FakeClient({250001: round_payload(250001)})
    backfiller, _ = make_backfiller(client, repo)

    summary = backfiller.run(2025, 2025, now=NOW).summary()

    assert "Lines stored:     3" in summary
    assert "not linked to a game: 3" in summary


def test_main_returns_2_when_blocked(monkeypatch, tmp_path):
    client = FakeClient({260001: [BLOCK, BLOCK]})
    monkeypatch.setattr(backfill_proto, "BetmanClient", lambda **kwargs: client)
    monkeypatch.setattr(backfill_proto.time, "sleep", lambda seconds: None)

    assert backfill_proto.main(["--year-from", "2026", "--year-to", "2026", "--dry-run"]) == 2


def test_main_dry_run_returns_0(monkeypatch):
    client = FakeClient({260001: round_payload(260001)})
    monkeypatch.setattr(backfill_proto, "BetmanClient", lambda **kwargs: client)

    assert backfill_proto.main(["--year-from", "2026", "--year-to", "2026", "--dry-run"]) == 0


def test_main_rejects_reversed_years():
    with pytest.raises(SystemExit):
        backfill_proto.main(["--year-from", "2026", "--year-to", "2025", "--dry-run"])


# --- review fixes -------------------------------------------------------------


def test_summary_reports_skipped_rows_and_rounds_per_year(repo):
    payload = round_payload(250001)
    keys = payload["compSchedules"]["keys"]
    payload["compSchedules"]["datas"][0][keys.index("homeId")] = "EAST"
    client = FakeClient({250001: payload, 250002: round_payload(250002)})
    backfiller, _ = make_backfiller(client, repo)

    stats = backfiller.run(2025, 2025, now=NOW)
    summary = stats.summary()

    assert stats.rounds_by_year == {2025: 2}
    assert "2025: 2" in summary
    assert "unknown_team=1" in summary


def test_main_uses_the_shared_pace_file(monkeypatch):
    seen = {}

    def fake_client(**kwargs):
        seen.update(kwargs)
        return FakeClient({260001: round_payload(260001)})

    monkeypatch.setattr(backfill_proto, "BetmanClient", fake_client)

    backfill_proto.main(["--year-from", "2026", "--year-to", "2026", "--dry-run"])

    assert seen["pace_file"] == backfill_proto.DEFAULT_PACE_FILE
