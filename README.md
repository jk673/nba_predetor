# NBA Predictor

NBA game win probability system that ingests StatPal data (plus optional nba_api/nbainjuries fallbacks) into a local database, computes Elo baselines, optionally applies ML corrections, and serves predictions via a CLI runner and Streamlit dashboard.

## Goals and pipeline

1. Ingest games, standings, rosters, player stats, and injuries from StatPal (with optional nba_api/nbainjuries sources).
2. Store data in SQLite (default) or another SQLAlchemy-supported database.
3. Compute Elo ratings and base win probability (P0).
4. Build matchup features (injury, roster power, head to head, rest, rolling stats).
5. Optionally apply ML corrections when a trained model artifact is available.
6. Persist predictions and surface them in the dashboard.

## Current capabilities

- StatPal API client with retry, backoff, and caching.
- nba_api and nbainjuries clients for standings and injuries (optional).
- Batch collection scripts (daily, backfill, standings, player stats, injuries).
- SQLite schema plus Alembic migrations and DDL-based initializer.
- Elo engine and feature extractors for H2H, rest, roster power, injuries, and rolling stats.
- Prediction runner and Streamlit dashboard.
- Data validation, reporting, and alerting pipeline (HTML/JSON reports, Slack/email alerts).

Note on ML: the prediction runner expects a `src/models/predictor.py` module and a model artifact at `models/<type>_<mode>_model.pkl`. That module is not present in this repo yet, so Elo-only predictions are the default unless you supply those pieces.

## Repository layout

```
src/
  statpal/          StatPal API client and Pydantic models
  nba_api_client/   nba_api + nbainjuries adapters (optional sources)
  db/               SQLAlchemy schema, repository, DDL scripts, init helpers
  elo/              Elo calculator and engine
  features/         Feature extractors (injury, roster, H2H, rest, rolling)
  predict/          Prediction runner (python -m src.predict)
  eval/             Metrics utilities
  utils/            Retry, rate limiting, hashing
  validation/       Data quality checks, reports, alerting
  teams.py          Team mapping helpers

scripts/
  backfill_schedule.py       Full season schedule ingest
  backfill_elo.py            Elo backfill for historical games
  collect_daily.py           Incremental daily game results ingest
  collect_standings.py       Standings ingest
  daily_automated_collection.py  End to end daily pipeline
  ingest/                    Players, player stats, injuries ingest
  init_elo.py                Seed Elo ratings for a season
  validate_daily.py          Daily validation with reports and alerts
  db/migrate.py              Alembic wrapper CLI

dashboard/           Streamlit app
configs/             YAML configs (model defaults, validation settings)
alembic/             Migrations
reports/             Validation reports (JSON/HTML)
tests/               Pytest suite
docs/                Architecture, schema, migrations, and references
STATPAL_API.md       StatPal API reference
```

## Setup

Python 3.12.3 is recommended (minimum 3.9 per `pyproject.toml`).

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

## Configuration

Create a `.env` file with the settings you need:

```bash
STATPAL_ACCESS_KEY=your_api_key
STATPAL_BASE_URL=https://api.statpal.com
DATABASE_URL=sqlite:///./nba_predictor.db
SEASON=2024
MODEL_TYPE=lightgbm
USE_RESIDUAL_CORRECTION=true
```

Additional config files:

- `configs/default.yaml` for Elo, feature, and model defaults.
- `configs/validation.yaml` for validation thresholds and alerts.

Alert-related environment variables (used by validation alerts):

```bash
ALERT_ENABLE_SLACK=true
ALERT_SLACK_WEBHOOK_URL=optional_webhook
ALERT_ENABLE_EMAIL=false
ALERT_EMAIL_RECIPIENTS=a@b.com,c@d.com
ALERT_SMTP_HOST=smtp.example.com
ALERT_SMTP_USER=alerts@example.com
ALERT_SMTP_PASSWORD=secret
```

## Data collection

Backfill a full season schedule:

```bash
python -m scripts.backfill_schedule --season 2024
```

Incremental daily results:

```bash
python -m scripts.collect_daily --days 7
```

Roster, stats, and injuries:

```bash
python -m scripts.ingest.players
python -m scripts.ingest.player_stats
python -m scripts.ingest.injuries
```

Standings:

```bash
python -m scripts.collect_standings
python -m scripts.collect_standings --source nba_api
```

End to end daily pipeline (rate limited):

```bash
python -m scripts.daily_automated_collection
```

Elo initialization/backfill:

```bash
python -m scripts.init_elo --season 2024
python -m scripts.backfill_elo --season 2024
```

## Validation and reporting

Run daily validation checks:

```bash
python -m scripts.validate_daily --date 2025-01-15 --expected-games 10
```

Or use the main validator directly:

```bash
python -m src.validation.main_validator --config configs/validation.yaml
```

## Prediction and dashboard

Run predictions for the next day (uses Elo P0, ML correction if available):

```bash
python -m src.predict
```

Launch the dashboard:

```bash
streamlit run dashboard/app.py
```

## Database migrations

```bash
python -m scripts.db.migrate upgrade
python -m scripts.db.migrate generate "Add new table"
```

## Tests and quality

```bash
ruff format .
ruff check .
pytest -q
```

## Docs

- `STATPAL_API.md` for StatPal endpoint references.
- `docs/ARCHITECTURE.md` for system overview.
- `docs/schema/schema_design.md` for schema details.
- `docs/migrations/README.md` for Alembic usage and migration workflows.
