#!/usr/bin/env python3
"""
Profit validation: what flat-stake Proto slips chosen by the Elo win
probabilities would have returned against the stored Proto odds.

Usage:
    python -m scripts.eval_profit [--threshold 1.05] [--odds evening|closing]
                                  [--seasons 2022 2023] [--final]
                                  [--k-factor 20] [--home-advantage 100]

The two most recent finished seasons (2024-25, 2025-26) are held out for the
final judgement and are only included with --final. Rules and how to read the
output: docs/evaluation/profit_validation.md (docs/PRD.md section 5 C).

Writes runs/<timestamp>_profit_elo_v1/report.json and bets.csv. bets.csv holds
Betman odds: keep it local.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from src.betting.backtest import (
    DEFAULT_THRESHOLD,
    KINDS,
    ODDS_MODES,
    Slip,
    build_candidates,
    select_slips,
    summarize,
)
from src.betting.probabilities import elo_home_probs
from src.db.repository import DatabaseRepository
from src.elo.engine import EloEngine

logger = logging.getLogger(__name__)

MODEL_NAME = "elo_v1"
# Seasons (start year) reserved for the final judgement: 2024-25 and 2025-26.
HOLDOUT_SEASONS = (2024, 2025)
# Without --final nothing from the first held-out season on is used: the model
# is chosen and tuned on earlier seasons only.
FIRST_HOLDOUT_SEASON = min(HOLDOUT_SEASONS)


def slip_rows(slips: list[Slip]) -> list[dict]:
    """One flat row per slip for bets.csv."""
    return [
        {
            "kind": s.kind,
            "season": s.season,
            "gm_ts": s.gm_ts,
            "bought_at_utc": s.moment.isoformat(sep=" "),
            "legs": " ".join(f"{leg.game_id}:{leg.side}@{leg.odds}" for leg in s.legs),
            "outcomes": " ".join(leg.outcome for leg in s.legs),
            "stake": s.stake,
            "payout": s.payout,
        }
        for s in slips
    ]


def format_report(report: dict) -> str:
    """Human-readable table of a report dict."""

    def row(label: str, t: dict) -> str:
        roi = "   -  " if t["roi"] is None else f"{t['roi']:.3f}"
        span = "" if t["roi_low"] is None else f"  (5%-95%: {t['roi_low']:.3f}-{t['roi_high']:.3f})"
        return (
            f"  {label:<8} slips={t['slips']:>5}  won={t['won']:>5}  "
            f"staked={t['staked']:>11,}  returned={t['returned']:>13,.0f}  roi={roi}{span}"
        )

    lines = [
        f"Profit validation ({report['model']}), seasons {report['seasons']}, "
        f"threshold {report['threshold']}, odds {report['odds_mode']}"
        + ("  [HOLD-OUT SEASONS INCLUDED]" if report["holdout_included"] else ""),
        f"Candidates: {report['candidates']}  skipped: {report['skipped'] or 'none'}",
    ]

    def block(summary: dict) -> None:
        for kind in KINDS:
            lines.append(kind)
            lines.append(row("overall", summary[kind]["overall"]))
            lines.extend(row(season, t) for season, t in summary[kind]["by_season"].items())

    if "holdout" in report:
        lines.append(f"=== HOLD-OUT JUDGEMENT: seasons {list(HOLDOUT_SEASONS)} only ===")
        block(report["holdout"])
        lines.append("=== All seasons pooled (not the judgement) ===")
    block(report["summary"])
    return "\n".join(lines)


def main(argv: list[str] | None = None, repo: DatabaseRepository | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profit validation against Proto odds")
    parser.add_argument("--seasons", type=int, nargs="+", default=None)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--odds", choices=ODDS_MODES, default="evening")
    parser.add_argument(
        "--final", action="store_true", help="Include the held-out seasons (final judgement only)"
    )
    parser.add_argument("--k-factor", type=float, help="Override ELO_K_FACTOR (default 20)")
    parser.add_argument("--home-advantage", type=float, default=100.0)
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s - %(message)s")

    if args.seasons and not args.final and max(args.seasons) >= FIRST_HOLDOUT_SEASON:
        parser.error(
            f"Seasons from {FIRST_HOLDOUT_SEASON} on are held out; pass --final to include them"
        )

    repo = repo or DatabaseRepository()
    seasons = args.seasons or repo.get_proto_line_seasons()
    if not args.final:
        seasons = [s for s in seasons if s < FIRST_HOLDOUT_SEASON]
    if not seasons:
        print("No Proto lines linked to games. Load them first: python -m scripts.backfill_proto")
        return 1

    engine = EloEngine(db_repo=repo, k_factor=args.k_factor, home_advantage=args.home_advantage)
    lines = repo.get_proto_lines()
    home_probs, season_by_game = elo_home_probs(repo, engine, lines, seasons)

    candidates, skipped = build_candidates(
        lines,
        repo.get_proto_snapshots_by_line(),
        home_probs,
        season_by_game,
        odds_mode=args.odds,
    )
    slips = select_slips(candidates, threshold=args.threshold)

    holdout_included = max(seasons) >= FIRST_HOLDOUT_SEASON
    report = {
        "model": MODEL_NAME,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "elo_params": {
            "initial_rating": engine.initial_rating,
            "k_factor": engine.k_factor,
            "home_advantage": engine.home_advantage,
            "use_mov": engine.use_mov,
        },
        "seasons": seasons,
        "holdout_included": holdout_included,
        "threshold": args.threshold,
        "odds_mode": args.odds,
        "candidates": len(candidates),
        "skipped": dict(skipped),
        "summary": summarize(slips),
    }

    if holdout_included:
        # The judgement is made on the held-out seasons alone, not on the pooled total.
        report["holdout"] = summarize([s for s in slips if s.season in HOLDOUT_SEASONS])

    run_dir = args.runs_dir / f"{datetime.now():%Y%m%d_%H%M%S_%f}_profit_{MODEL_NAME}"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    rows = slip_rows(slips)
    with (run_dir / "bets.csv").open("w", newline="", encoding="utf-8") as f:
        fields = ["kind", "season", "gm_ts", "bought_at_utc", "legs", "outcomes", "stake", "payout"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    print(format_report(report))
    print(f"Run written to {run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
