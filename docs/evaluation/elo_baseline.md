# Elo baseline evaluation

How the Elo baseline (`elo_v1`) is evaluated, and the first logged result.

## Method: walk-forward backtest

```bash
python -m scripts.eval_elo                      # all stored seasons
python -m scripts.eval_elo --seasons 2025 --start-date 2026-01-01
```

- Code: `src/eval/backtest.py`, `scripts/eval_elo.py`.
- For each game date, ratings are rebuilt from completed games **strictly before
  that date** with `EloEngine.replay_before` — the same code path the live
  predictor (`src/predict`) uses. All games on one date share the same ratings.
- **There is no train/validation split.** Elo has no fitted parameters here
  (K, home advantage etc. are fixed defaults), so every prediction is
  out-of-sample by construction. If those parameters are ever tuned, they must be
  tuned on earlier seasons than the ones reported.
- Label: `home_win = 1` if `home_score > away_score`. Only games with status
  `Finished` / `After Over Time` and both scores are scored. Postponed and
  scheduled games are neither scored nor used as history.
- Each season starts every team at the initial rating (no carry-over from the
  previous season), matching the predictor.
- Regular season, NBA Cup final, play-in and playoffs are all included; the
  `games` table has no season-type column.

Each run writes `runs/<timestamp>_elo_v1/` (gitignored):

- `metrics.json`: Elo parameters, overall and per-season accuracy / log loss /
  Brier / AUC, calibration bins, and reference baselines.
- `predictions.csv`: one row per game with pre-game ratings, probability and outcome.

Reference baselines: `coin_flip` (50% every game) and `always_home` (accuracy of
always picking the home team).

## Result: 2026-11-10 run

Data: ESPN games 2025-10-21 to 2026-11-09 (see `docs/data_sources/espn.md`).
Parameters: initial 1500, K = 20, home advantage = 100, margin-of-victory on.

| Slice | Games | Accuracy | Log loss | Brier | AUC |
|---|---|---|---|---|---|
| Overall | 1,476 | 0.645 | 0.6269 | 0.2188 | 0.720 |
| 2025-26 | 1,322 | 0.657 | 0.6207 | 0.2159 | 0.724 |
| 2026-27 (first 3 weeks) | 154 | 0.545 | 0.6798 | 0.2438 | 0.712 |
| Coin flip | – | 0.500 | 0.6931 | 0.2500 | – |
| Always home | – | 0.551 | – | – | – |

Observations:

- **Home wins are over-predicted.** Mean predicted home win probability is 0.63
  against an observed 0.55, and predicted exceeds observed in every calibration
  bin. A home advantage of 100 Elo points implies 64% for evenly rated teams.
- **Cold start is weak.** With ratings reset each season, the first three weeks
  of 2026-27 score 0.545 accuracy, below always-home (the sample is small: 154 games).

Neither parameter has been changed. Both are candidates for a later, separately
evaluated baseline revision.
