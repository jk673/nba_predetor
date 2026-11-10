"""
Walk-forward backtest of the Elo baseline.

Every game is predicted with ratings rebuilt from games strictly before its
date, through the same ``EloEngine.replay_before`` path the live predictor
uses. There is no fitted model and therefore no train/validation split: each
prediction is out-of-sample by construction. See docs/evaluation/elo_baseline.md.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import date
from itertools import groupby

import numpy as np

from ..db.repository import DatabaseRepository
from ..elo.engine import EloEngine
from .metrics import calculate_calibration, evaluate_predictions

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BacktestPrediction:
    """One pre-game prediction and the outcome it is scored against."""

    game_id: int
    date: date
    season: int
    home_team_id: int
    away_team_id: int
    home_elo: float
    away_elo: float
    home_win_prob: float
    home_win: int
    history_games: int


def _is_scoreable(game) -> bool:
    """A game can be scored only if it finished with a winner."""
    return (
        game.is_completed
        and game.home_score is not None
        and game.away_score is not None
        and game.home_score != game.away_score
    )


def backtest_elo(
    repo: DatabaseRepository,
    engine: EloEngine,
    seasons: list[int],
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[BacktestPrediction]:
    """
    Predict every completed game using only games from earlier dates.

    All games on one date are predicted from the same ratings (those as of the
    previous day), so same-day results never inform each other.

    Args:
        repo: Database repository holding the games
        engine: Elo engine; its parameters define the model being evaluated
        seasons: Seasons (start year) to evaluate
        start_date: First game date to score; earlier games still feed ratings
        end_date: Last game date to score

    Returns:
        Predictions in chronological order
    """
    predictions: list[BacktestPrediction] = []
    for season in sorted(seasons):
        games = [
            g
            for g in repo.get_season_games(season, date.max)
            if _is_scoreable(g)
            and (start_date is None or g.date >= start_date)
            and (end_date is None or g.date <= end_date)
        ]
        for day, day_games in groupby(games, key=lambda g: g.date):
            history = engine.replay_before(season, day)
            for game in day_games:
                prob, home_elo, away_elo = engine.calculate_p0(
                    game.home_team_id, game.away_team_id, season
                )
                predictions.append(
                    BacktestPrediction(
                        game_id=game.game_id,
                        date=game.date,
                        season=season,
                        home_team_id=game.home_team_id,
                        away_team_id=game.away_team_id,
                        home_elo=home_elo,
                        away_elo=away_elo,
                        home_win_prob=prob,
                        home_win=int(game.home_score > game.away_score),
                        history_games=history,
                    )
                )
    return predictions


def _metrics(probs: np.ndarray, actuals: np.ndarray) -> dict[str, float]:
    if len(set(actuals.tolist())) < 2:
        raise ValueError("Need both home wins and home losses to compute metrics")
    return {k: float(v) for k, v in evaluate_predictions(probs, actuals).items()}


def summarize(predictions: list[BacktestPrediction], n_bins: int = 10) -> dict:
    """
    Compute metrics for a backtest, overall and per season, with reference baselines.

    Baselines (no information about the teams):
    - coin_flip: 50% for every game
    - always_home: accuracy from always picking the home team

    Raises:
        ValueError: If there are no predictions or only one outcome class
    """
    if not predictions:
        raise ValueError("No predictions to summarize")

    probs = np.array([p.home_win_prob for p in predictions])
    actuals = np.array([p.home_win for p in predictions])

    by_season = {}
    for season in sorted({p.season for p in predictions}):
        mask = np.array([p.season == season for p in predictions])
        by_season[str(season)] = _metrics(probs[mask], actuals[mask])

    centers, observed, counts = calculate_calibration(probs, actuals, n_bins=n_bins)
    calibration = [
        {"predicted": float(c), "observed": float(o), "count": int(n)}
        for c, o, n in zip(centers, observed, counts, strict=True)
        if n > 0
    ]

    coin = np.full(len(actuals), 0.5)
    return {
        "overall": _metrics(probs, actuals),
        "by_season": by_season,
        "baselines": {
            "coin_flip": {
                "accuracy": 0.5,
                "log_loss": float(-np.log(0.5)),
                "brier_score": float(np.mean((coin - actuals) ** 2)),
            },
            "always_home": {"accuracy": float(actuals.mean())},
        },
        "calibration": calibration,
        "first_date": min(p.date for p in predictions).isoformat(),
        "last_date": max(p.date for p in predictions).isoformat(),
    }


def predictions_to_rows(predictions: list[BacktestPrediction]) -> list[dict]:
    """Flatten predictions to plain dicts (dates as ISO strings) for CSV/JSON output."""
    return [{**asdict(p), "date": p.date.isoformat()} for p in predictions]
