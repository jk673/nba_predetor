#!/usr/bin/env python3
"""
Report how well stored Proto odds cover the stored games.

Usage:
    python -m scripts.proto_coverage [--runs-dir runs]

Prints one row per season and writes runs/<timestamp>_proto_coverage/coverage.json.
Read-only: nothing in the database is changed. See docs/data_sources/betman.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from src.betman.coverage import SeasonCoverage, season_coverage, unmatched_lines
from src.db.repository import DatabaseRepository

RUN_NAME = "proto_coverage"


def format_report(seasons: list[SeasonCoverage], unmatched: int) -> str:
    header = (
        f"{'season':<8}{'games':>7}{'with odds':>11}{'lines':>7}{'single':>8}"
        f"{'margin':>8}{'mismatch':>10}{'OT games':>10}{'OT mismatch':>13}"
        f"{'score diff':>12}{'void':>6}{'no result':>11}"
    )
    rows = [header]
    for s in seasons:
        margin = f"{s.mean_overround:.3f}" if s.mean_overround is not None else "-"
        rows.append(
            f"{s.season:<8}{s.games:>7}{s.games_with_line:>11}{s.lines:>7}{s.single_allowed:>8}"
            f"{margin:>8}{s.result_mismatches:>10}{s.overtime_games:>10}{s.overtime_mismatches:>13}"
            f"{s.score_mismatches:>12}{s.void_lines:>6}{s.unsettled_lines:>11}"
        )
    rows.append(f"Lines not linked to a game: {unmatched}")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Proto odds coverage report")
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)

    repo = DatabaseRepository()
    seasons = season_coverage(repo)
    unmatched = unmatched_lines(repo)

    run_dir = args.runs_dir / f"{datetime.now():%Y%m%d_%H%M%S}_{RUN_NAME}"
    run_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "seasons": [asdict(s) for s in seasons],
        "unmatched_lines": len(unmatched),
        "unmatched_by_round": _count_by_round(unmatched),
    }
    (run_dir / "coverage.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(format_report(seasons, len(unmatched)))
    print(f"Run written to {run_dir}")
    return 0


def _count_by_round(lines: list) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in lines:
        counts[str(line.gm_ts)] = counts.get(str(line.gm_ts), 0) + 1
    return counts


if __name__ == "__main__":
    sys.exit(main())
