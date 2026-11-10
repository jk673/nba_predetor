"""Tests for the walk-forward Elo backtest and its CLI (offline, in-memory SQLite)."""

import csv
import json
from datetime import date

import pytest

from scripts import eval_elo
from src.db.repository import DatabaseRepository
from src.elo.calculator import calculate_win_probability
from src.elo.engine import EloEngine
from src.eval.backtest import backtest_elo, predictions_to_rows, summarize

# Probability when both teams still have the initial rating: home advantage only
P_EQUAL = calculate_win_probability(1500.0, 1500.0, 100.0)


@pytest.fixture
def repo():
    return DatabaseRepository(database_url="sqlite:///:memory:")


@pytest.fixture
def teams(repo):
    return [repo.get_or_create_team(abbr=a).id for a in ("bos", "lal", "ny", "gs")]


def add_game(repo, gid, day, home, away, hs, aws, status="Finished", season=2025):
    repo.upsert_game(
        dict(
            game_id=gid,
            date=day,
            season=season,
            home_team_id=home,
            away_team_id=away,
            home_score=hs,
            away_score=aws,
            status=status,
        )
    )


def run(repo, seasons=(2025,), **kwargs):
    return backtest_elo(repo, EloEngine(db_repo=repo), list(seasons), **kwargs)


def test_first_day_uses_initial_ratings_and_records_outcome(repo, teams):
    bos, lal, ny, gs = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 110, 100)
    add_game(repo, 2, date(2025, 10, 21), ny, gs, 90, 99)

    preds = run(repo)

    assert [p.game_id for p in preds] == [1, 2]
    assert all(p.home_win_prob == pytest.approx(P_EQUAL) for p in preds)
    assert all(p.history_games == 0 for p in preds)
    assert [p.home_win for p in preds] == [1, 0]


def test_same_day_games_do_not_inform_each_other(repo, teams):
    bos, lal, ny, gs = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 130, 90)
    # Same day, shares a team with game 1; must still see initial ratings
    add_game(repo, 2, date(2025, 10, 21), ny, bos, 100, 99)

    preds = run(repo)

    assert preds[1].home_win_prob == pytest.approx(P_EQUAL)


def test_later_day_uses_earlier_results(repo, teams):
    bos, lal, _, _ = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 130, 90)
    add_game(repo, 2, date(2025, 10, 23), bos, lal, 100, 101)

    second = run(repo)[1]

    assert second.history_games == 1
    assert second.home_elo > 1500 > second.away_elo
    assert second.home_win_prob > P_EQUAL


def test_prediction_does_not_depend_on_own_or_later_results(repo, teams):
    bos, lal, ny, gs = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 110, 100)
    add_game(repo, 2, date(2025, 10, 23), bos, ny, 100, 120)
    add_game(repo, 3, date(2025, 10, 25), lal, gs, 100, 120)
    before = run(repo)[1].home_win_prob

    # Flip the outcome of game 2 itself and of the later game 3
    add_game(repo, 2, date(2025, 10, 23), bos, ny, 140, 80)
    add_game(repo, 3, date(2025, 10, 25), lal, gs, 150, 80)

    assert run(repo)[1].home_win_prob == pytest.approx(before)


def test_unfinished_games_are_neither_scored_nor_used(repo, teams):
    bos, lal, ny, _ = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, None, None, status="Postponed")
    add_game(repo, 2, date(2025, 10, 22), bos, lal, None, None, status="Scheduled")
    add_game(repo, 3, date(2025, 10, 23), bos, ny, 100, 90)

    preds = run(repo)

    assert [p.game_id for p in preds] == [3]
    assert preds[0].history_games == 0


def test_each_season_starts_from_initial_ratings(repo, teams):
    bos, lal, _, _ = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 130, 90, season=2025)
    add_game(repo, 2, date(2026, 10, 20), bos, lal, 100, 90, season=2026)

    preds = run(repo, seasons=(2026, 2025))

    assert [p.season for p in preds] == [2025, 2026]
    assert preds[1].home_win_prob == pytest.approx(P_EQUAL)


def test_start_and_end_date_limit_scoring_but_keep_history(repo, teams):
    bos, lal, _, _ = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 130, 90)
    add_game(repo, 2, date(2025, 10, 23), bos, lal, 100, 101)
    add_game(repo, 3, date(2025, 10, 25), bos, lal, 100, 101)

    preds = run(repo, start_date=date(2025, 10, 23), end_date=date(2025, 10, 24))

    assert [p.game_id for p in preds] == [2]
    assert preds[0].history_games == 1


def test_summarize_reports_metrics_baselines_and_seasons(repo, teams):
    bos, lal, ny, gs = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 110, 100)
    add_game(repo, 2, date(2025, 10, 21), ny, gs, 90, 99)
    add_game(repo, 3, date(2026, 10, 20), bos, lal, 110, 100, season=2026)
    add_game(repo, 4, date(2026, 10, 20), ny, gs, 90, 99, season=2026)

    summary = summarize(run(repo, seasons=(2025, 2026)))

    assert summary["overall"]["n_samples"] == 4
    # Every prediction is P_EQUAL (>0.5, home pick); half the home teams won
    assert summary["overall"]["accuracy"] == pytest.approx(0.5)
    assert summary["overall"]["brier_score"] == pytest.approx((P_EQUAL**2 + (1 - P_EQUAL) ** 2) / 2)
    assert set(summary["by_season"]) == {"2025", "2026"}
    assert summary["baselines"]["always_home"]["accuracy"] == pytest.approx(0.5)
    assert summary["baselines"]["coin_flip"]["brier_score"] == pytest.approx(0.25)
    assert sum(b["count"] for b in summary["calibration"]) == 4
    assert (summary["first_date"], summary["last_date"]) == ("2025-10-21", "2026-10-20")


def test_summarize_rejects_empty_and_single_class(repo, teams):
    bos, lal, _, _ = teams
    with pytest.raises(ValueError):
        summarize([])
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 110, 100)
    with pytest.raises(ValueError):
        summarize(run(repo))


def test_cli_writes_metrics_and_predictions(repo, teams, tmp_path, capsys):
    bos, lal, ny, gs = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 110, 100)
    add_game(repo, 2, date(2025, 10, 21), ny, gs, 90, 99)

    code = eval_elo.main(["--runs-dir", str(tmp_path)], repo=repo)

    assert code == 0
    (run_dir,) = tmp_path.iterdir()
    assert run_dir.name.endswith("_elo_v1")
    metrics = json.loads((run_dir / "metrics.json").read_text())
    assert metrics["model"] == "elo_v1"
    assert metrics["seasons"] == [2025]
    assert metrics["elo_params"]["k_factor"] == 20.0
    assert metrics["overall"]["n_samples"] == 2
    with (run_dir / "predictions.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [r["game_id"] for r in rows] == ["1", "2"]
    assert rows[0]["date"] == "2025-10-21"
    assert "overall" in capsys.readouterr().out


def test_cli_returns_one_when_no_games(repo, tmp_path, capsys):
    assert eval_elo.main(["--runs-dir", str(tmp_path)], repo=repo) == 1
    assert list(tmp_path.iterdir()) == []
    assert "No completed games" in capsys.readouterr().out


def test_predictions_to_rows_serializes_dates(repo, teams):
    bos, lal, _, _ = teams
    add_game(repo, 1, date(2025, 10, 21), bos, lal, 110, 100)
    (row,) = predictions_to_rows(run(repo))
    assert row["date"] == "2025-10-21"
    assert row["home_win"] == 1
