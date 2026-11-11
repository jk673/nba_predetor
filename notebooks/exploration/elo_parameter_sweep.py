"""Elo number sweep (home advantage, K, threshold) against Proto odds, with accuracy vs the odds.

Exploratory, one-off analysis (PRD 5 D investigation, 2026-11-11). Not production code and not tested.
Results and how to read them: docs/status/2026-11-11-progress-and-findings.md

Run from the repository root:
    DATABASE_URL=sqlite:///<path>/nba_predictor.db NBA_DB=<path>/nba_predictor.db \
        PYTHONPATH=. python notebooks/exploration/elo_parameter_sweep.py
Uses tuning seasons only (before 2024-25). Do not point it at the held-out seasons.
"""

import logging
import math
import warnings

warnings.filterwarnings("ignore")
from src.betting.backtest import build_candidates, select_slips, summarize
from src.betting.probabilities import elo_home_probs
from src.db.repository import DatabaseRepository
from src.elo.engine import EloEngine

logging.disable(logging.CRITICAL)
repo = DatabaseRepository()
seasons = [s for s in repo.get_proto_line_seasons() if s < 2024]
lines = repo.get_proto_lines()
snaps = repo.get_proto_snapshots_by_line()


def ll(p, y):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return -(math.log(p) if y else math.log(1 - p))


for ha in (60, 80):
    for k in (8, 14, 20, 30):
        eng = EloEngine(db_repo=repo, home_advantage=ha)
        eng.k_factor = float(k)
        hp, sbg = elo_home_probs(repo, eng, lines, seasons)
        e = m = n = 0
        acc_e = acc_m = 0
        for l in lines:
            if l.id in hp and l.result in ("home", "away"):
                y = l.result == "home"
                pm = (1 / l.home_odds) / (1 / l.home_odds + 1 / l.away_odds)
                e += ll(hp[l.id], y)
                m += ll(pm, y)
                n += 1
                acc_e += (hp[l.id] > 0.5) == y
                acc_m += (pm > 0.5) == y
        cands, _ = build_candidates(lines, snaps, hp, sbg)
        out = []
        for th in (1.05, 1.10, 1.20):
            s = summarize(select_slips(cands, threshold=th), n_boot=200)
            out.append(
                " ".join(
                    f"{kind[:2]+kind[-1]}:{s[kind]['overall']['slips']}/{(s[kind]['overall']['roi'] or 0):.2f}"
                    for kind in s
                )
            )
        print(
            f"HA={ha} K={k} n={n} ll_elo={e/n:.4f} ll_mkt={m/n:.4f} acc_elo={acc_e/n:.3f} acc_mkt={acc_m/n:.3f} | "
            + " | ".join(out),
            flush=True,
        )
