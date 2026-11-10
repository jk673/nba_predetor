"""
Tests for the evening Proto collection: open rounds, unsettled rounds and the polling loop.

All tests are offline; the Betman client is replaced with a fake.
"""

import copy
import json
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scripts import collect_proto
from scripts.collect_proto import collect_once, run_loop
from src.betman.client import BetmanBlockedError
from src.db.repository import DatabaseRepository

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "betman"
KST = ZoneInfo("Asia/Seoul")
# Round 260133 was captured with 13 settled and 6 unsettled NBA lines.
NOW = datetime(2026, 11, 10, 10, 0, tzinfo=UTC)  # 19:00 KST


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def settled(payload: dict) -> dict:
    """The same round after every game has finished with a home win."""
    payload = copy.deepcopy(payload)
    keys = payload["compSchedules"]["keys"]
    for row in payload["compSchedules"]["datas"]:
        if row[keys.index("gameResult")] is None:
            row[keys.index("gameResult")] = "0"
            row[keys.index("mchScore")] = "110:100"
    return payload


class FakeClient:
    def __init__(self, open_rounds=(), rounds=None, blocked=False):
        self.open_rounds = list(open_rounds)
        self.rounds = dict(rounds or {})
        self.blocked = blocked
        self.calls = []

    def list_open_rounds(self):
        if self.blocked:
            raise BetmanBlockedError("connection reset")
        return list(self.open_rounds)

    def get_round(self, gm_ts, now=None, use_cache=True):
        self.calls.append((gm_ts, use_cache))
        return self.rounds[gm_ts]


@pytest.fixture
def repo(tmp_path):
    return DatabaseRepository(f"sqlite:///{tmp_path}/collect.db")


def poll_snapshots(repo, gm_ts):
    return [
        s
        for line in repo.get_proto_lines(gm_ts)
        for s in repo.get_proto_snapshots(line.id)
        if s.source == "poll"
    ]


def test_collect_once_stores_open_round_with_poll_snapshot(repo):
    client = FakeClient([260133], {260133: load_fixture("round_post_revamp.json")})

    stats = collect_once(client, repo, NOW)

    assert stats.lines == 19
    assert client.calls == [(260133, False)]
    polls = poll_snapshots(repo, 260133)
    assert len(polls) == 6  # only lines without a result
    assert {s.observed_at for s in polls} == {NOW.replace(tzinfo=None)}


def test_collect_once_adds_a_poll_snapshot_per_cycle(repo):
    client = FakeClient([260133], {260133: load_fixture("round_post_revamp.json")})

    collect_once(client, repo, NOW)
    collect_once(client, repo, NOW + timedelta(minutes=15))

    assert len(poll_snapshots(repo, 260133)) == 12


def test_collect_once_refreshes_unsettled_rounds_without_cache(repo):
    payload = load_fixture("round_post_revamp.json")
    client = FakeClient([260133], {260133: payload})
    collect_once(client, repo, NOW)
    assert sum(line.result is None for line in repo.get_proto_lines(260133)) == 6

    # Two days later the round is closed and its games have been played.
    later = NOW + timedelta(days=2)
    client = FakeClient([], {260133: settled(payload)})
    collect_once(client, repo, later)

    assert client.calls == [(260133, False)]
    assert all(line.result is not None for line in repo.get_proto_lines(260133))
    assert len(poll_snapshots(repo, 260133)) == 6  # no new poll for a closed round


def test_collect_once_same_round_open_and_unsettled_is_fetched_once(repo):
    payload = load_fixture("round_post_revamp.json")
    client = FakeClient([260133], {260133: payload})
    collect_once(client, repo, NOW)

    client = FakeClient([260133], {260133: payload})
    collect_once(client, repo, NOW + timedelta(days=1))

    assert client.calls == [(260133, False)]


def test_collect_once_can_skip_unsettled_refresh(repo):
    payload = load_fixture("round_post_revamp.json")
    collect_once(FakeClient([260133], {260133: payload}), repo, NOW)

    client = FakeClient([], {260133: settled(payload)})
    collect_once(client, repo, NOW + timedelta(days=2), refresh_unsettled=False)

    assert client.calls == []


def test_collect_once_ignores_unsettled_rounds_older_than_two_weeks(repo):
    payload = load_fixture("round_post_revamp.json")
    collect_once(FakeClient([260133], {260133: payload}), repo, NOW)

    client = FakeClient([], {260133: settled(payload)})
    collect_once(client, repo, NOW + timedelta(days=30))

    assert client.calls == []


def test_collect_once_with_no_open_rounds_returns_zero_stats(repo):
    stats = collect_once(FakeClient(), repo, NOW)

    assert (stats.lines, stats.snapshots_added) == (0, 0)


def kst(hour, minute):
    return datetime(2026, 11, 10, hour, minute, tzinfo=KST)


def test_run_loop_stops_at_until_time(repo):
    client = FakeClient([260133], {260133: load_fixture("round_post_revamp.json")})
    times = iter([kst(21, 40), kst(21, 55), kst(22, 10)])
    sleeps = []

    cycles = run_loop(
        client, repo, 900, time(22, 0), sleep_func=sleeps.append, now_func=lambda: next(times)
    )

    assert cycles == 2
    assert sleeps == [900, 900]


def test_run_loop_refreshes_unsettled_rounds_only_in_the_first_cycle(repo):
    payload = load_fixture("round_post_revamp.json")
    collect_once(FakeClient([260133], {260133: payload}), repo, NOW)
    client = FakeClient([], {260133: payload})  # closed, results still missing
    start = datetime(2026, 11, 12, 18, 0, tzinfo=KST)
    times = iter([start, start + timedelta(minutes=15), start + timedelta(hours=5)])

    cycles = run_loop(
        client, repo, 900, time(22, 0), sleep_func=lambda s: None, now_func=lambda: next(times)
    )

    assert cycles == 2
    assert client.calls == [(260133, False)]


def test_run_loop_survives_blocked_cycle(repo):
    client = FakeClient(blocked=True)
    times = iter([kst(21, 40), kst(21, 55), kst(22, 10)])

    cycles = run_loop(
        client, repo, 900, time(22, 0), sleep_func=lambda s: None, now_func=lambda: next(times)
    )

    assert cycles == 2


def test_main_without_loop_runs_once_and_returns_zero(monkeypatch, repo):
    client = FakeClient([260133], {260133: load_fixture("round_post_revamp.json")})
    monkeypatch.setattr(collect_proto, "BetmanClient", lambda **kwargs: client)
    monkeypatch.setattr(collect_proto, "DatabaseRepository", lambda: repo)

    assert collect_proto.main([]) == 0
    assert len(repo.get_proto_lines(260133)) == 19


def test_main_without_loop_returns_2_when_blocked(monkeypatch, repo):
    monkeypatch.setattr(collect_proto, "BetmanClient", lambda **kwargs: FakeClient(blocked=True))
    monkeypatch.setattr(collect_proto, "DatabaseRepository", lambda: repo)

    assert collect_proto.main([]) == 2


def test_main_rejects_bad_until_time():
    with pytest.raises(SystemExit):
        collect_proto.main(["--loop", "--until", "25:99"])


# --- review fixes -------------------------------------------------------------


def test_run_loop_started_after_stop_time_still_collects(repo):
    client = FakeClient([260133], {260133: load_fixture("round_post_revamp.json")})
    late = datetime(2026, 11, 10, 22, 30, tzinfo=KST)
    times = iter([late, late + timedelta(hours=23, minutes=35)])  # next day 22:05

    cycles = run_loop(
        client, repo, 900, time(22, 0), sleep_func=lambda s: None, now_func=lambda: next(times)
    )

    assert cycles == 1
    assert len(repo.get_proto_lines(260133)) == 19


class FlakyClient(FakeClient):
    """Fails the first listing, then behaves."""

    def __init__(self, *args, error, **kwargs):
        super().__init__(*args, **kwargs)
        self.error = error

    def list_open_rounds(self):
        if self.error is not None:
            error, self.error = self.error, None
            raise error
        return super().list_open_rounds()


def test_run_loop_retries_unsettled_refresh_after_a_failed_first_cycle(repo):
    payload = load_fixture("round_post_revamp.json")
    collect_once(FakeClient([260133], {260133: payload}), repo, NOW)
    client = FlakyClient([], {260133: settled(payload)}, error=BetmanBlockedError("reset"))
    start = datetime(2026, 11, 12, 18, 0, tzinfo=KST)
    times = iter([start, start + timedelta(minutes=15), start + timedelta(hours=5)])

    cycles = run_loop(
        client, repo, 900, time(22, 0), sleep_func=lambda s: None, now_func=lambda: next(times)
    )

    assert cycles == 2
    assert client.calls == [(260133, False)]
    assert all(line.result is not None for line in repo.get_proto_lines(260133))


def test_run_loop_survives_unexpected_error(repo):
    client = FlakyClient([], {}, error=RuntimeError("database is locked"))
    times = iter([kst(21, 40), kst(21, 55), kst(22, 10)])

    cycles = run_loop(
        client, repo, 900, time(22, 0), sleep_func=lambda s: None, now_func=lambda: next(times)
    )

    assert cycles == 2


def test_main_reports_skipped_rows(monkeypatch, repo, capsys):
    payload = load_fixture("round_post_revamp.json")
    keys = payload["compSchedules"]["keys"]
    moneyline = next(r for r in payload["compSchedules"]["datas"] if r[keys.index("handi")] == 21)
    moneyline[keys.index("homeId")] = "EAST"
    client = FakeClient([260133], {260133: payload})
    monkeypatch.setattr(collect_proto, "BetmanClient", lambda **kwargs: client)
    monkeypatch.setattr(collect_proto, "DatabaseRepository", lambda: repo)

    assert collect_proto.main([]) == 0
    assert "unknown_team=1" in capsys.readouterr().out
