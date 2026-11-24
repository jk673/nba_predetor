"""
Tests for the Elo probability of a Proto line as of its purchase moment.
"""

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from src.betting.probabilities import elo_home_probs
from src.db.repository import DatabaseRepository
from src.elo.engine import EloEngine


@pytest.fixture
def repo(tmp_path):
    return DatabaseRepository(f"sqlite:///{tmp_path}/probs.db")


def add_game(repo, game_id, day, home, away, home_score, away_score, season=2023):
    repo.upsert_game(
        {
            "game_id": game_id,
            "date": day,
            "season": season,
            "home_team_id": repo.get_or_create_team(abbr=home).id,
            "away_team_id": repo.get_or_create_team(abbr=away).id,
            "home_score": home_score,
            "away_score": away_score,
            "status": "Finished",
        }
    )


def line(line_id, game_id, tipoff):
    return SimpleNamespace(id=line_id, game_id=game_id, tipoff_utc=tipoff, sale_end_utc=tipoff)


def sunday_prob(repo, friday_score):
    """Home probability of a Sunday game bought on Friday evening (KST)."""
    add_game(repo, 1, date(2023, 11, 15), "bos", "det", 110, 100)  # Wed: known by Friday
    add_game(repo, 2, date(2023, 11, 17), "bos", "det", *friday_score)  # Fri night ET
    add_game(repo, 3, date(2023, 11, 19), "bos", "ny", 105, 100)  # Sun ET
    sunday = line(30, 3, datetime(2023, 11, 20, 0, 30))  # Mon 09:30 KST -> bought Fri 20:00 KST
    probs, seasons = elo_home_probs(repo, EloEngine(db_repo=repo), [sunday], [2023])
    assert seasons == {3: 2023}
    return probs[30]


def test_probability_ignores_games_played_after_the_purchase_moment(repo, tmp_path):
    other = DatabaseRepository(f"sqlite:///{tmp_path}/other.db")

    assert sunday_prob(repo, (120, 100)) == sunday_prob(other, (90, 100))


def test_probability_uses_games_finished_before_the_purchase_moment(repo):
    engine = EloEngine(db_repo=repo)
    fresh = engine.calculate_p0(1, 2, 2023)[0]  # two unrated teams

    assert sunday_prob(repo, (120, 100)) > fresh  # the Wednesday win counts


def test_lines_outside_the_seasons_or_without_a_game_get_no_probability(repo):
    add_game(repo, 1, date(2024, 11, 13), "bos", "det", 110, 100, season=2024)
    lines = [line(10, 1, datetime(2024, 11, 14, 0, 30)), line(11, None, datetime(2023, 11, 16))]

    probs, seasons = elo_home_probs(repo, EloEngine(db_repo=repo), lines, [2023])

    assert probs == {} and seasons == {}
