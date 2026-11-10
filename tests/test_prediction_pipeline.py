"""Exercise baseline prediction with real SQLite records, without external APIs."""

import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from src.db.repository import DatabaseRepository
from src.features.rest import RestAdvantageExtractor
from src.predict import TomorrowPredictor


@pytest.fixture
def schedule(tmp_path):
    url = f"sqlite:///{tmp_path / 'baseline.db'}"
    repo = DatabaseRepository(url)
    home = repo.upsert_team({"team_id": "home", "name": "Home"})
    away = repo.upsert_team({"team_id": "away", "name": "Away"})
    for gid, day, hs, aws, status in [
        (101, 18, 110, 100, "Finished"),
        (102, 19, None, None, "Scheduled"),
        (103, 20, 80, 130, "Finished"),
    ]:
        repo.upsert_game(
            dict(
                game_id=gid,
                date=date(2026, 1, day),
                season=2025,
                home_team_id=home.id,
                away_team_id=away.id,
                home_score=hs,
                away_score=aws,
                status=status,
            )
        )
    return repo, home, away, url


def test_pipeline_replays_past_only_and_upserts(schedule):
    repo, home, away, _ = schedule
    predictor = TomorrowPredictor(repo)
    result = predictor.run(date(2026, 1, 19))[0]
    assert result["home_team_elo"] > 1500
    assert result["away_team_elo"] < 1500
    assert result["features"]["history_games"] == 1
    assert result["features"]["rolling_win_rate_home"] == 1.0
    assert result["features"]["h2h_advantage"] == 5.0
    assert result["features"]["is_back_to_back_home"] is True
    assert result["model_type"] == "elo_v1"
    assert predictor.run(date(2026, 1, 19)) == [result]
    records = repo.get_predictions_by_date(datetime(2026, 1, 19))
    assert len(records) == 1
    assert repo.get_predictions_by_game(102)[0].id == records[0].id
    assert repo.get_team_elo_history(home.id, 2025) == []
    repo.update_prediction_outcome(records[0].id, True)
    assert repo.get_predictions_by_game(102)[0].actual_home_win is True


def test_rest_date_types_and_consecutive_days(schedule):
    repo, home, _, _ = schedule
    extractor = RestAdvantageExtractor(repo)
    for day in (date(2026, 1, 19), datetime(2026, 1, 19)):
        assert extractor.get_days_since_last_game(home.id, day, 2025) == 0
        assert extractor.is_back_to_back(home.id, day, 2025)
    assert extractor.get_days_since_last_game(home.id, date(2026, 1, 20), 2025) == 1


def test_missing_schedule_is_explicit(schedule):
    repo, _, _, _ = schedule
    with pytest.raises(ValueError, match="Collect the season schedule"):
        TomorrowPredictor(repo).run(date(2026, 2, 1))
    assert TomorrowPredictor(repo).run(date(2026, 1, 18)) == []


def test_cli_predicts_and_returns_nonzero_for_missing_schedule(schedule):
    repo, _, _, url = schedule
    env = {**os.environ, "DATABASE_URL": url}
    command = [sys.executable, "-m", "src.predict", "--date"]
    success = subprocess.run(command + ["2026-01-19"], env=env, capture_output=True, text=True)
    assert success.returncode == 0, success.stderr
    assert "Game 102" in success.stdout
    assert len(repo.get_predictions_by_game(102)) == 1
    failure = subprocess.run(command + ["2026-02-01"], env=env, capture_output=True, text=True)
    assert failure.returncode == 1
    assert "No stored games" in failure.stderr


def test_prediction_rejects_unknown_game(schedule):
    repo, _, _, _ = schedule
    with pytest.raises(ValueError, match="unknown game"):
        repo.save_prediction({"game_id": 999, "model_type": "elo_v1"})


def test_dashboard_renders_saved_predictions(schedule, monkeypatch):
    from streamlit.testing.v1 import AppTest

    repo, _, _, url = schedule
    monkeypatch.setenv("DATABASE_URL", url)
    TomorrowPredictor(repo).run(date(2026, 1, 19))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")).run()
    app.date_input[0].set_value(date(2026, 1, 19)).run()
    assert not app.exception
    assert len(app.dataframe) >= 1
    assert app.dataframe[0].value.iloc[0]["Model"] == "elo_v1"
