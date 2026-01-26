# NBA Predictor - Quick Start Guide

## Installation

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .[dev]
```

Optional extras:

```bash
pip install -e .[dev,injuries]  # nbainjuries-based injury ingestion (requires Java 8+)
pip install nba_api            # standings via nba_api (--source nba_api)
```

## Configure environment

Create a `.env` file with at least:

```bash
STATPAL_ACCESS_KEY=your_api_key
DATABASE_URL=sqlite:///./nba_predictor.db
```

Optional:

```bash
STATPAL_BASE_URL=https://api.statpal.com
SEASON=2024
MODEL_TYPE=lightgbm
USE_RESIDUAL_CORRECTION=true
```

## Basic usage

### 1) Collect data

```bash
python -m scripts.backfill_schedule --season 2024
python -m scripts.collect_daily --days 7
python -m scripts.collect_standings
python -m scripts.collect_standings --source nba_api
python -m scripts.ingest.players
python -m scripts.ingest.player_stats
python -m scripts.ingest.injuries
```

### 1b) Initialize or backfill Elo

```bash
python -m scripts.init_elo --season 2024
python -m scripts.backfill_elo --season 2024
```

### 2) Predict tomorrow's games

```bash
python -m src.predict
```

### 3) Launch dashboard

```bash
streamlit run dashboard/app.py
```

### 4) Validate data

```bash
python -m scripts.validate_daily --date 2025-01-15 --expected-games 10
```

## Project structure overview

```
src/
  statpal/      API client (caching, retry, backoff)
  nba_api_client/  nba_api + nbainjuries adapters (optional sources)
  db/           Database (SQLAlchemy ORM + repository)
  elo/          Elo rating system (P0 calculation)
  features/     Feature extractors
  predict/      Prediction runner (entry point)
  eval/         Evaluation metrics
  utils/        Retry, rate limiting, hashing
  validation/   Data quality checks and alerting

scripts/        Collection, ingestion, validation, and migration CLIs
dashboard/      Streamlit UI
configs/        YAML configuration
tests/          Test suite
```

## Workflow

1. Data collection from StatPal.
2. Elo P0 computed from team ratings.
3. Features extracted (injury, roster, H2H, rest, rolling).
4. ML correction applied if a model artifact exists.
5. Predictions stored and served via dashboard.

## Development

```bash
ruff format .
ruff check .
pytest -q
```

## Need help?

See full documentation in `README.md`.
