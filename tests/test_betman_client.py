"""
Tests for the Betman Proto client: request format, pacing, raw cache and block detection.

All tests are offline; HTTP is replaced with a fake session.
"""

import gzip
import json
from datetime import UTC, datetime, timedelta

import pytest
import requests

from src.betman import client as betman_client
from src.betman.client import BetmanBlockedError, BetmanClient

NOW = datetime(2026, 11, 11, 9, 0, tzinfo=UTC)
OK = {"statusCode": "S"}


def epoch_ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def round_payload(gm_ts: int, sale_end: datetime, rows: int = 1) -> dict:
    return {
        "gmTs": gm_ts,
        "rsMsg": OK,
        "currentLottery": {"gmTs": gm_ts, "saleEndDate": epoch_ms(sale_end)},
        "compSchedules": {"keys": ["matchSeq"], "datas": [[i] for i in range(rows)]},
    }


def empty_payload(gm_ts: int) -> dict:
    """What Betman returns for a round number that does not exist."""
    return {"gmTs": gm_ts, "alertAndForwardList": [], "rsMsg": OK}


class FakeResponse:
    def __init__(self, payload=None, status_code=200, text=None):
        self._payload = payload
        self.status_code = status_code
        self._text = text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self):
        if self._text is not None:
            raise ValueError("not JSON")
        return self._payload


class FakeSession:
    """Answers POSTs from a dict keyed by gmTs (or 'list'); records every request."""

    def __init__(self, responses=None, error=None):
        self.responses = responses or {}
        self.error = error
        self.requests = []

    @property
    def calls(self) -> int:
        return len(self.requests)

    def post(self, url, json=None, headers=None, timeout=None):
        self.requests.append({"url": url, "json": json, "headers": headers})
        if self.error is not None:
            raise self.error
        key = json.get("gmTs", "list")
        response = self.responses[key]
        return response if isinstance(response, FakeResponse) else FakeResponse(response)


class CountingLimiter:
    def __init__(self):
        self.waits = 0

    def wait(self):
        self.waits += 1
        return 0.0


def make_client(session, cache_dir=None, limiter=None):
    return BetmanClient(
        cache_dir=cache_dir,
        session=session,
        rate_limiter=limiter or CountingLimiter(),
        retry_delay=0.0,
    )


def test_get_round_posts_documented_body_and_headers(tmp_path):
    session = FakeSession({250140: round_payload(250140, NOW - timedelta(days=300))})
    make_client(session, tmp_path).get_round(250140, now=NOW)

    call = session.requests[0]
    assert call["url"] == "https://www.betman.co.kr/buyPsblGame/gameInfoInq.do"
    assert call["json"] == {
        "gmId": "G101",
        "gmTs": 250140,
        "gameYear": "",
        "_sbmInfo": {"_sbmInfo": {"debugMode": "false"}},
    }
    headers = call["headers"]
    assert headers["X-Requested-With"] == "XMLHttpRequest"
    assert headers["Content-Type"] == "application/json; charset=UTF-8"
    assert headers["Origin"] == "https://www.betman.co.kr"
    assert headers["Referer"].endswith("gameSlip.do?gmId=G101&gmTs=250140")
    assert "Chrome" in headers["User-Agent"]


def test_get_round_caches_closed_round_and_does_not_refetch(tmp_path):
    payload = round_payload(250140, NOW - timedelta(hours=73))
    session = FakeSession({250140: payload})
    client = make_client(session, tmp_path)

    first = client.get_round(250140, now=NOW)
    second = client.get_round(250140, now=NOW)

    assert first == second == payload
    assert session.calls == 1 and client.is_cached(250140)
    cached = tmp_path / "250140.json.gz"
    assert cached.exists()
    assert json.loads(gzip.decompress(cached.read_bytes())) == payload


def test_get_round_does_not_cache_recent_round(tmp_path):
    session = FakeSession({260133: round_payload(260133, NOW - timedelta(hours=71))})
    client = make_client(session, tmp_path)

    client.get_round(260133, now=NOW)
    client.get_round(260133, now=NOW)

    assert not client.is_cached(260133) and session.calls == 2


def test_get_round_caches_empty_round_only_for_past_years(tmp_path):
    session = FakeSession({240200: empty_payload(240200), 260200: empty_payload(260200)})
    client = make_client(session, tmp_path)

    client.get_round(240200, now=NOW)
    client.get_round(260200, now=NOW)

    assert client.is_cached(240200) and not client.is_cached(260200)


def test_get_round_use_cache_false_always_fetches(tmp_path):
    session = FakeSession({250140: round_payload(250140, NOW - timedelta(days=300))})
    client = make_client(session, tmp_path)

    client.get_round(250140, now=NOW)
    client.get_round(250140, now=NOW, use_cache=False)

    assert session.calls == 2


def test_get_round_without_cache_dir_never_caches():
    session = FakeSession({250140: round_payload(250140, NOW - timedelta(days=300))})
    client = make_client(session, cache_dir=None)

    client.get_round(250140, now=NOW)

    assert not client.is_cached(250140)


def test_cache_write_is_atomic(tmp_path, monkeypatch):
    def broken_replace(src, dst):
        raise OSError("disk went away")

    monkeypatch.setattr(betman_client.os, "replace", broken_replace)
    session = FakeSession({250140: round_payload(250140, NOW - timedelta(days=300))})

    with pytest.raises(OSError):
        make_client(session, tmp_path).get_round(250140, now=NOW)

    assert list(tmp_path.iterdir()) == []


def test_blocked_when_connection_fails_after_retries(tmp_path):
    session = FakeSession(error=requests.exceptions.ConnectionError("reset"))

    with pytest.raises(BetmanBlockedError):
        make_client(session, tmp_path).get_round(250140, now=NOW)

    assert session.calls == 2  # first try plus one retry
    assert list(tmp_path.iterdir()) == []


def test_blocked_when_response_is_not_json(tmp_path):
    session = FakeSession({250140: FakeResponse(text="<html>blocked</html>")})

    with pytest.raises(BetmanBlockedError):
        make_client(session, tmp_path).get_round(250140, now=NOW)


def test_blocked_when_status_code_is_not_success(tmp_path):
    session = FakeSession({250140: {"rsMsg": {"statusCode": "E"}}})

    with pytest.raises(BetmanBlockedError):
        make_client(session, tmp_path).get_round(250140, now=NOW)


def test_blocked_when_http_error(tmp_path):
    session = FakeSession({250140: FakeResponse({}, status_code=403)})

    with pytest.raises(BetmanBlockedError):
        make_client(session, tmp_path).get_round(250140, now=NOW)


def test_list_open_rounds_returns_only_g101(tmp_path):
    listing = {
        "rsMsg": OK,
        "protoGames": [
            {"gmId": "G101", "gmTs": 260133},
            {"gmId": "G102", "gmTs": 260122},
        ],
    }
    session = FakeSession({"list": listing})

    assert make_client(session, tmp_path).list_open_rounds() == [260133]
    call = session.requests[0]
    assert call["url"] == ("https://www.betman.co.kr/buyPsblGame/inqCacheBuyAbleGameInfoList.do")
    assert call["json"] == {"_sbmInfo": {"_sbmInfo": {"debugMode": "false"}}}


def test_list_open_rounds_with_no_proto_games(tmp_path):
    session = FakeSession({"list": {"rsMsg": OK, "protoGames": []}})

    assert make_client(session, tmp_path).list_open_rounds() == []


def test_requests_are_paced(tmp_path):
    limiter = CountingLimiter()
    session = FakeSession({250140: round_payload(250140, NOW - timedelta(days=300))})
    client = make_client(session, tmp_path, limiter=limiter)

    client.get_round(250140, now=NOW)  # network
    client.get_round(250140, now=NOW)  # cache hit

    assert limiter.waits == 1


def test_default_interval_is_twenty_seconds():
    assert BetmanClient(cache_dir=None).rate_limiter.interval_seconds == 20.0


# --- review fixes -------------------------------------------------------------


def test_every_attempt_is_paced(tmp_path):
    limiter = CountingLimiter()
    session = FakeSession(error=requests.exceptions.ConnectionError("reset"))

    with pytest.raises(BetmanBlockedError):
        make_client(session, tmp_path, limiter=limiter).get_round(250140, now=NOW)

    assert session.calls == 2  # first try plus one retry
    assert limiter.waits == session.calls


def test_corrupt_cache_file_is_replaced(tmp_path):
    payload = round_payload(250140, NOW - timedelta(days=300))
    (tmp_path / "250140.json.gz").write_bytes(b"not gzip at all")
    session = FakeSession({250140: payload})

    assert make_client(session, tmp_path).get_round(250140, now=NOW) == payload
    assert session.calls == 1
    assert json.loads(gzip.decompress((tmp_path / "250140.json.gz").read_bytes())) == payload


def test_empty_response_that_is_not_the_missing_round_shape_is_not_cached(tmp_path):
    odd = {
        "gmTs": 240200,
        "rsMsg": OK,
        "currentLottery": {"gmTs": 240200},
        "compSchedules": {"keys": ["matchSeq"], "datas": []},
    }
    client = make_client(FakeSession({240200: odd}), tmp_path)

    client.get_round(240200, now=NOW)

    assert not client.is_cached(240200)


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def test_shared_pacer_spaces_requests_across_processes(tmp_path):
    clock = FakeClock()
    path = tmp_path / "pace" / ".last_request"
    backfill = betman_client.SharedPacer(path, 20.0, time_func=clock.time, sleep_func=clock.sleep)
    evening = betman_client.SharedPacer(path, 20.0, time_func=clock.time, sleep_func=clock.sleep)

    backfill.wait()
    clock.now += 5
    evening.wait()
    clock.now += 30
    backfill.wait()

    assert clock.sleeps == [15.0]


def test_shared_pacer_ignores_unreadable_file(tmp_path):
    clock = FakeClock()
    path = tmp_path / ".last_request"
    path.write_text("garbage", encoding="utf-8")

    betman_client.SharedPacer(path, 20.0, time_func=clock.time, sleep_func=clock.sleep).wait()

    assert clock.sleeps == []
    assert float(path.read_text(encoding="utf-8")) == clock.now


def test_client_with_pace_file_uses_shared_pacer(tmp_path):
    client = BetmanClient(cache_dir=None, pace_file=tmp_path / ".last_request")

    assert isinstance(client.rate_limiter, betman_client.SharedPacer)
    assert client.rate_limiter.interval_seconds == 20.0
