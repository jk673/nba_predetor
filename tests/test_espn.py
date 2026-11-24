"""
Tests for the ESPN data source: event parsing, scoreboard client and games backfill.

All tests are offline; HTTP is replaced with a fake session.
"""

import json
from datetime import date

import pytest
import requests

from scripts import backfill_espn
from scripts.backfill_espn import DEFAULT_START_DATE, ESPNBackfiller, resolve_date_range
from src.db.repository import DatabaseRepository
from src.espn.client import (
    ESPNClient,
    event_skip_reason,
    is_settled,
    normalize_espn_status,
    parse_event,
)
from src.utils.rate_limiter import RateLimiter


def make_event(
    event_id="401809244",
    tipoff="2025-10-22T02:00Z",
    home=("LAL", "109"),
    away=("GS", "119"),
    status="STATUS_FINAL",
    state="post",
    period=4,
    season_year=2026,
    season_type=2,
    competition_type="STD",
    venue="crypto.com Arena",
):
    """Build a minimal ESPN scoreboard event with the fields the parser reads."""
    return {
        "id": event_id,
        "date": tipoff,
        "season": {"year": season_year, "type": season_type},
        "competitions": [
            {
                "type": {"abbreviation": competition_type},
                "venue": {"fullName": venue},
                "status": {"period": period, "type": {"name": status, "state": state}},
                "competitors": [
                    {"homeAway": "home", "score": home[1], "team": {"abbreviation": home[0]}},
                    {"homeAway": "away", "score": away[1], "team": {"abbreviation": away[0]}},
                ],
            }
        ],
    }


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self):
        return self._payload


class FakeSession:
    """Returns a canned scoreboard per YYYYMMDD; records every request."""

    def __init__(self, by_day=None, fail_days=()):
        self.by_day = by_day or {}
        self.fail_days = set(fail_days)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        day = params["dates"]
        self.calls.append(day)
        if day in self.fail_days:
            return FakeResponse({}, status_code=404)
        return FakeResponse({"events": self.by_day.get(day, [])})


def make_client(session, cache_dir=None):
    return ESPNClient(
        cache_dir=cache_dir,
        session=session,
        rate_limiter=RateLimiter(interval_seconds=0, sleep_func=lambda _: None),
    )


@pytest.fixture
def repo():
    return DatabaseRepository(database_url="sqlite:///:memory:")


# ===== parse_event =====


def test_parse_event_final_game():
    game = parse_event(make_event())

    assert game == {
        "game_id": 401809244,
        "date": date(2025, 10, 21),  # 02:00 UTC on the 22nd is the 21st in US Eastern
        "season": 2025,  # ESPN season year 2026 = 2025-26, stored by start year
        "status": "Finished",
        "venue": "crypto.com Arena",
        "home_abbr": "lal",
        "away_abbr": "gs",
        "home_score": 109,
        "away_score": 119,
    }


def test_parse_event_overtime_status():
    game = parse_event(make_event(home=("OKC", "125"), away=("HOU", "124"), period=6))
    assert game["status"] == "After Over Time"
    assert (game["home_score"], game["away_score"]) == (125, 124)


def test_parse_event_scheduled_game_has_no_score():
    """ESPN reports '0'-'0' for games that have not started; that is not a result."""
    game = parse_event(
        make_event(
            status="STATUS_SCHEDULED", state="pre", period=0, home=("IND", "0"), away=("WSH", "0")
        )
    )
    assert game["status"] == "Scheduled"
    assert game["home_score"] is None
    assert game["away_score"] is None
    assert game["away_abbr"] == "wsh"


def test_parse_event_postponed_game_has_no_score():
    game = parse_event(make_event(status="STATUS_POSTPONED", period=0, home=("NY", "0")))
    assert game["status"] == "Postponed"
    assert game["home_score"] is None


def test_parse_event_in_progress_keeps_score():
    game = parse_event(make_event(status="STATUS_IN_PROGRESS", state="in", period=3))
    assert game["status"] == "In Progress"
    assert game["home_score"] == 109


@pytest.mark.parametrize("season_type", [2, 3, 5])
def test_regular_playin_and_postseason_are_included(season_type):
    assert event_skip_reason(make_event(season_type=season_type)) is None
    assert parse_event(make_event(season_type=season_type)) is not None


def test_preseason_is_skipped():
    event = make_event(season_type=1)
    assert event_skip_reason(event) == "season_type_1"
    assert parse_event(event) is None


def test_all_star_is_skipped():
    event = make_event(home=("STARS", "37"), away=("WORLD", "35"), competition_type="ALLSTAR")
    assert event_skip_reason(event) == "all_star"
    assert parse_event(event) is None


def test_non_nba_team_is_skipped():
    event = make_event(away=("MELB", "90"))
    assert event_skip_reason(event) == "non_nba_team"
    assert parse_event(event) is None


def test_event_without_both_sides_is_skipped():
    event = make_event()
    event["competitions"][0]["competitors"].pop()
    assert event_skip_reason(event) == "missing_competitor"


def test_unknown_status_is_passed_through():
    assert normalize_espn_status({"type": {"name": "STATUS_FORFEIT"}}) == "STATUS_FORFEIT"


# ===== ESPNClient =====


def test_client_requests_one_day(tmp_path):
    session = FakeSession({"20251021": [make_event()]})
    client = make_client(session)

    scoreboard = client.get_scoreboard(date(2025, 10, 21), today=date(2026, 11, 10))

    assert session.calls == ["20251021"]
    assert len(scoreboard["events"]) == 1


def test_client_caches_settled_past_day(tmp_path):
    session = FakeSession({"20251021": [make_event()]})
    client = make_client(session, cache_dir=tmp_path)

    first = client.get_scoreboard(date(2025, 10, 21), today=date(2026, 11, 10))
    second = client.get_scoreboard(date(2025, 10, 21), today=date(2026, 11, 10))

    assert session.calls == ["20251021"]  # second call served from cache
    assert first == second
    assert json.loads((tmp_path / "20251021.json").read_text()) == first


def test_client_does_not_cache_today_or_unsettled_days(tmp_path):
    scheduled = make_event(status="STATUS_SCHEDULED", state="pre", period=0)
    session = FakeSession({"20261110": [make_event()], "20261105": [scheduled]})
    client = make_client(session, cache_dir=tmp_path)
    today = date(2026, 11, 10)

    client.get_scoreboard(today, today=today)  # today: may still change
    client.get_scoreboard(date(2026, 11, 5), today=today)  # past but not settled

    assert list(tmp_path.iterdir()) == []


def test_client_raises_on_http_error():
    client = make_client(FakeSession(fail_days={"20251021"}))
    with pytest.raises(requests.exceptions.HTTPError):
        client.get_scoreboard(date(2025, 10, 21))


def test_is_settled():
    assert is_settled({"events": []})
    assert is_settled({"events": [make_event()]})
    assert not is_settled({"events": [make_event(), make_event(state="in")]})


# ===== ESPNBackfiller =====

TWO_DAYS = {
    "20251021": [
        make_event("1", home=("OKC", "125"), away=("HOU", "124"), period=6),
        make_event("2", home=("LAL", "109"), away=("GS", "119")),
    ],
    "20251022": [
        make_event("3", tipoff="2025-10-22T23:00Z", home=("NY", "119"), away=("CLE", "111")),
        make_event("4", tipoff="2025-10-22T23:30Z", season_type=1),
        make_event(
            "5", tipoff="2025-10-22T23:30Z", away=("WORLD", "1"), competition_type="ALLSTAR"
        ),
    ],
}


def test_backfill_stores_games_and_counts_skips(repo):
    backfiller = ESPNBackfiller(client=make_client(FakeSession(TWO_DAYS)), repo=repo)

    stats = backfiller.run(date(2025, 10, 21), date(2025, 10, 23))

    assert stats.ok
    assert stats.days_requested == 3
    assert (stats.games_inserted, stats.games_updated) == (3, 0)
    assert dict(stats.skipped) == {"season_type_1": 1, "all_star": 1}

    game = repo.get_game(3)
    assert game.date == date(2025, 10, 22)
    assert game.season == 2025
    assert (game.home_score, game.away_score) == (119, 111)
    assert repo.get_team_by_id(game.home_team_id).team_id == "ny"
    assert repo.get_team_by_id(game.away_team_id).team_id == "cle"
    assert repo.get_game(1).status == "After Over Time"


def test_backfill_is_idempotent_and_creates_no_duplicate_teams(repo):
    session = FakeSession(TWO_DAYS)
    ESPNBackfiller(client=make_client(session), repo=repo).run(
        date(2025, 10, 21), date(2025, 10, 22)
    )
    teams_before = len(repo.get_all_teams())

    stats = ESPNBackfiller(client=make_client(session), repo=repo).run(
        date(2025, 10, 21), date(2025, 10, 22)
    )

    assert (stats.games_inserted, stats.games_updated) == (0, 3)
    assert len(repo.get_all_teams()) == teams_before == 6
    assert repo.count_games_by_date(date(2025, 10, 21)) == 2


def test_backfill_updates_score_when_game_finishes(repo):
    scheduled = make_event("9", status="STATUS_SCHEDULED", state="pre", period=0, home=("LAL", "0"))
    ESPNBackfiller(client=make_client(FakeSession({"20251021": [scheduled]})), repo=repo).run(
        date(2025, 10, 21), date(2025, 10, 21)
    )
    assert repo.get_game(9).home_score is None

    ESPNBackfiller(client=make_client(FakeSession({"20251021": [make_event("9")]})), repo=repo).run(
        date(2025, 10, 21), date(2025, 10, 21)
    )
    game = repo.get_game(9)
    assert (game.status, game.home_score, game.away_score) == ("Finished", 109, 119)


def test_backfill_continues_after_failed_day_and_reports_it(repo, monkeypatch):
    monkeypatch.setattr("src.utils.retry.time.sleep", lambda _: None)
    session = FakeSession(TWO_DAYS, fail_days={"20251021"})

    stats = ESPNBackfiller(client=make_client(session), repo=repo).run(
        date(2025, 10, 21), date(2025, 10, 22)
    )

    assert not stats.ok
    assert stats.failed_days == [date(2025, 10, 21)]
    assert stats.games_inserted == 1
    assert "2025-10-21" in stats.summary()


def test_backfill_dry_run_writes_nothing():
    stats = ESPNBackfiller(client=make_client(FakeSession(TWO_DAYS)), repo=None).run(
        date(2025, 10, 21), date(2025, 10, 22)
    )
    assert stats.ok
    assert stats.games_inserted == 3


def test_backfill_rejects_reversed_range(repo):
    with pytest.raises(ValueError):
        ESPNBackfiller(client=make_client(FakeSession()), repo=repo).run(
            date(2025, 10, 22), date(2025, 10, 21)
        )


def test_main_dry_run_returns_zero(monkeypatch, capsys):
    monkeypatch.setattr(
        backfill_espn, "ESPNClient", lambda **kwargs: make_client(FakeSession(TWO_DAYS))
    )

    code = backfill_espn.main(
        ["--start-date", "2025-10-21", "--end-date", "2025-10-22", "--dry-run", "--no-cache"]
    )

    assert code == 0
    assert "Games inserted: 3" in capsys.readouterr().out


# ===== Date range selection =====

TODAY = date(2026, 11, 10)


def test_date_range_defaults_to_season_start_through_today():
    assert resolve_date_range(TODAY) == (DEFAULT_START_DATE, TODAY)


def test_date_range_window_around_today():
    assert resolve_date_range(TODAY, days=7, days_ahead=7) == (
        date(2026, 11, 3),
        date(2026, 11, 17),
    )


def test_date_range_explicit_dates_win_over_window():
    assert resolve_date_range(
        TODAY, start_date=date(2026, 1, 1), end_date=date(2026, 1, 5), days=7, days_ahead=7
    ) == (date(2026, 1, 1), date(2026, 1, 5))


@pytest.mark.parametrize("kwargs", [{"days": -1}, {"days_ahead": -1}])
def test_date_range_rejects_negative_window(kwargs):
    with pytest.raises(ValueError):
        resolve_date_range(TODAY, **kwargs)


def test_main_window_requests_days_around_today(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(backfill_espn, "ESPNClient", lambda **kwargs: make_client(session))
    monkeypatch.setattr(backfill_espn, "eastern_today", lambda: TODAY)

    code = backfill_espn.main(["--days", "1", "--days-ahead", "1", "--dry-run", "--no-cache"])

    assert code == 0
    assert session.calls == ["20261109", "20261110", "20261111"]


def test_parse_event_maps_relocated_franchises_to_current_teams():
    """Pre-2008 ESPN data labels Seattle and Vancouver; they are stored, not skipped."""
    event = make_event(
        tipoff="2001-01-16T03:00Z", home=("SEA", "111"), away=("VAN", "98"), season_year=2001
    )
    assert event_skip_reason(event) is None
    game = parse_event(event)
    assert (game["home_abbr"], game["away_abbr"], game["season"]) == ("okc", "mem", 2000)


def test_backfill_skips_duplicate_listing_and_scoreless_final(repo):
    """Old ESPN days can list one game twice, or as a 0-0 final; only the real game is stored."""
    events = [
        make_event("1", home=("DAL", "102"), away=("PHI", "83")),
        make_event("2", home=("DAL", "102"), away=("PHI", "83")),
        make_event("3", home=("CHI", "0"), away=("DET", "0")),
        make_event("4", home=("CHI", "83"), away=("DET", "110")),
    ]
    stats = ESPNBackfiller(client=make_client(FakeSession({"20251021": events})), repo=repo).run(
        date(2025, 10, 21), date(2025, 10, 21)
    )
    assert stats.games_inserted == 2
    assert stats.skipped["duplicate_matchup"] == 1
    assert stats.skipped["final_without_winner"] == 1
    assert repo.get_game(1) is not None and repo.get_game(4) is not None
    assert repo.get_game(2) is None and repo.get_game(3) is None
