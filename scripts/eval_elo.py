#!/usr/bin/env python3
"""
Evaluate the Elo baseline on stored games with a walk-forward backtest.

Usage:
    python -m scripts.eval_elo [--seasons 2025 2026] [--start-date YYYY-MM-DD]
                               [--end-date YYYY-MM-DD] [--runs-dir runs]

Writes runs/<timestamp>_elo_v1/metrics.json and predictions.csv.
See docs/evaluation/elo_baseline.md for the method.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from src.db.repository import DatabaseRepository
from src.db.schema import GameRecord
from src.elo.engine import EloEngine
from src.eval.backtest import backtest_elo, predictions_to_rows, summarize

logger = logging.getLogger(__name__)

MODEL_NAME = "elo_v1"


def stored_seasons(repo: DatabaseRepository) -> list[int]:
    """Seasons that have at least one game in the database."""
    with repo.get_session() as session:
        return sorted(row[0] for row in session.query(GameRecord.season).distinct())


def write_run(run_dir: Path, metrics: dict, rows: list[dict]) -> None:
    """Write metrics.json and predictions.csv into run_dir."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    with (run_dir / "predictions.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def format_report(metrics: dict) -> str:
    """Human-readable summary of a metrics dict."""

    def line(label: str, m: dict) -> str:
        return (
            f"{label:<12} n={int(m['n_samples']):>5}  acc={m['accuracy']:.3f}  "
            f"log_loss={m['log_loss']:.4f}  brier={m['brier_score']:.4f}  auc={m['auc_roc']:.3f}"
        )

    base = metrics["baselines"]
    lines = [
        f"Elo baseline ({metrics['model']}) {metrics['first_date']} -> {metrics['last_date']}",
        line("overall", metrics["overall"]),
        *(line(f"season {s}", m) for s, m in metrics["by_season"].items()),
        f"{'coin flip':<12} acc=0.500  log_loss={base['coin_flip']['log_loss']:.4f}  "
        f"brier={base['coin_flip']['brier_score']:.4f}",
        f"{'always home':<12} acc={base['always_home']['accuracy']:.3f}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None, repo: DatabaseRepository | None = None) -> int:
    parser = argparse.ArgumentParser(description="Walk-forward evaluation of the Elo baseline")
    parser.add_argument(
        "--seasons", type=int, nargs="+", default=None, help="Season start years (default: all)"
    )
    parser.add_argument("--start-date", type=date.fromisoformat, default=None)
    parser.add_argument("--end-date", type=date.fromisoformat, default=None)
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s - %(message)s")

    repo = repo or DatabaseRepository()
    engine = EloEngine(db_repo=repo)
    seasons = args.seasons or stored_seasons(repo)

    predictions = backtest_elo(repo, engine, seasons, args.start_date, args.end_date)
    if not predictions:
        print("No completed games to evaluate. Load games first: python -m scripts.backfill_espn")
        return 1

    metrics = {
        "model": MODEL_NAME,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "elo_params": {
            "initial_rating": engine.initial_rating,
            "k_factor": engine.k_factor,
            "home_advantage": engine.home_advantage,
            "use_mov": engine.use_mov,
            "season_start": "initial_rating (no carry-over)",
        },
        "seasons": seasons,
        **summarize(predictions),
    }

    run_dir = args.runs_dir / f"{datetime.now():%Y%m%d_%H%M%S}_{MODEL_NAME}"
    write_run(run_dir, metrics, predictions_to_rows(predictions))

    print(format_report(metrics))
    print(f"Run written to {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
