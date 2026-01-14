# NBA Predictor 🏀

NBA win probability prediction system combining **Elo ratings (P0)** with **ML-based corrections** from injury data, roster strength, head-to-head matchups, rest advantages, and rolling statistics.

## Architecture

The system follows a modular **Elo + ML correction** approach:

1. **Elo Engine** calculates base win probability (P0) from team ratings
2. **Feature Extractors** gather contextual data (injuries, roster, H2H, rest, form)
3. **ML Models** apply corrections to P0 (Logistic Regression, LightGBM, XGBoost)
4. **Residual Mode** predicts deviations from Elo baseline for better calibration

## Project Structure

```
nba_predetor/
├── src/
│   ├── statpal/          # StatPal API client (retry, backoff, caching)
│   │   ├── client.py     # API client with exponential backoff
│   │   └── models.py     # Pydantic data models
│   ├── db/               # Database layer (SQLAlchemy)
│   │   ├── schema.py     # ORM models
│   │   └── repository.py # Repository pattern for data access
│   ├── elo/              # Elo rating system
│   │   ├── calculator.py # Elo formulas
│   │   └── engine.py     # Elo rating engine (P0 calculation)
│   ├── features/         # Feature engineering
│   │   ├── injury.py     # Injury impact features
│   │   ├── roster.py     # Roster power features
│   │   ├── h2h.py        # Head-to-head features
│   │   ├── rest.py       # Rest/back-to-back features
│   │   └── rolling.py    # Rolling stats features
│   ├── models/           # ML models
│   │   ├── trainer.py    # Model training
│   │   ├── predictor.py  # Inference
│   │   └── ensemble.py   # Ensemble predictions
│   ├── predict/          # Prediction runner
│   │   ├── __init__.py   # Tomorrow's game predictor
│   │   └── __main__.py   # Entry point (python -m src.predict)
│   └── eval/             # Evaluation metrics
│       └── metrics.py    # Accuracy, log loss, Brier score, calibration
├── dashboard/            # Streamlit dashboard
│   └── app.py            # Interactive UI
├── configs/              # Configuration files
│   └── default.yaml      # Default settings
├── tests/                # Test suite
│   ├── test_imports.py
│   ├── test_elo.py
│   └── test_db.py
├── .env.example          # Environment variables template
├── pyproject.toml        # Project dependencies
├── Makefile              # Common commands
└── README.md             # This file
```

## Installation

### Prerequisites

- Python 3.9+
- pip

### Setup

1. **Clone the repository**
   ```bash
   git clone https://github.com/jk673/nba_predetor.git
   cd nba_predetor
   ```

2. **Install dependencies**
   ```bash
   make install
   # or
   pip install -e .
   ```

3. **Install development dependencies** (optional)
   ```bash
   make install-dev
   # or
   pip install -e ".[dev]"
   ```

4. **Configure environment**
   ```bash
   cp .env.example .env
   # Edit .env and set STATPAL_ACCESS_KEY
   ```

## Usage

### Running Predictions

Predict tomorrow's games:
```bash
python -m src.predict
# or
make run-predict
```

The prediction pipeline:
1. Fetches tomorrow's games from StatPal API
2. Calculates Elo P0 for each matchup
3. Extracts features (injury, roster, H2H, rest, rolling)
4. Applies ML correction (if model trained)
5. Saves predictions to database

### Dashboard

Launch the interactive Streamlit dashboard:
```bash
streamlit run dashboard/app.py
# or
make run-dashboard
```

Features:
- View predictions for upcoming games
- Browse team Elo ratings
- Track model performance metrics

### Training Models

```python
from src.db.repository import DatabaseRepository
from src.models.trainer import ModelTrainer
import pandas as pd

# Load training data (from database)
db_repo = DatabaseRepository()
# ... prepare features and labels ...

# Train model
trainer = ModelTrainer(model_type="lightgbm", use_residual=True)
metrics = trainer.train(X, y, p0=elo_probs)
trainer.save()

print(f"Test accuracy: {metrics['test_accuracy']:.3f}")
print(f"Test log loss: {metrics['test_logloss']:.3f}")
```

### Updating Elo Ratings

```python
from src.db.repository import DatabaseRepository
from src.elo.engine import EloEngine

db_repo = DatabaseRepository()
elo_engine = EloEngine(db_repo=db_repo)

# Update after a game
new_home_elo, new_away_elo = elo_engine.update_ratings(
    home_team_id=1,
    away_team_id=2,
    home_score=110,
    away_score=105,
    season=2024,
    game_id=12345,
)
```

## Configuration

### Environment Variables (.env)

```bash
# StatPal API
STATPAL_ACCESS_KEY=your_api_key_here
STATPAL_BASE_URL=https://api.statpal.com

# Database
DATABASE_URL=sqlite:///./nba_predictor.db

# Elo Settings
ELO_K_FACTOR=20
ELO_INITIAL_RATING=1500

# Features
USE_INJURY_FEATURES=true
USE_ROSTER_FEATURES=true
USE_H2H_FEATURES=true
USE_REST_FEATURES=true
USE_ROLLING_FEATURES=true

# Model
MODEL_TYPE=lightgbm  # logistic, lightgbm, xgboost
USE_RESIDUAL_CORRECTION=true

# Logging
LOG_LEVEL=INFO
```

### YAML Configuration (configs/default.yaml)

See `configs/default.yaml` for detailed model hyperparameters and feature settings.

## Development

### Running Tests

```bash
make test
# or
pytest
```

### Code Quality

```bash
# Format code
make format

# Run linting
make lint

# Type checking
mypy src/
```

### Project Commands

```bash
make help              # Show all available commands
make install           # Install dependencies
make test              # Run tests
make lint              # Run linting
make format            # Format code
make clean             # Clean cache files
make run-predict       # Run prediction
make run-dashboard     # Run dashboard
```

## API Structure

### StatPal API Client

```python
from src.statpal import StatPalClient

client = StatPalClient()

# Get games
games = client.get_games(date=datetime(2024, 1, 15))

# Get team roster
players = client.get_team_roster(team_id=1)

# Get injured players
injured = client.get_injured_players(team_id=1)
```

Features:
- Automatic retry with exponential backoff
- Response caching (configurable TTL)
- Environment-based configuration

### Database Repository

```python
from src.db import DatabaseRepository

db = DatabaseRepository()

# Teams
team = db.get_team(team_id=1)
all_teams = db.get_all_teams()

# Games
game = db.get_game(game_id=12345)
team_games = db.get_team_games(team_id=1, season=2024)

# Elo ratings
latest_elo = db.get_latest_elo(team_id=1, season=2024)
db.save_elo_rating(team_id=1, rating=1520.5, season=2024)

# Predictions
db.save_prediction(prediction_data)
predictions = db.get_predictions_by_date(date)
```

## Model Types

### Logistic Regression
- Fast baseline model
- Good for understanding feature importance
- Less prone to overfitting

### LightGBM (Default)
- Gradient boosting decision trees
- Fast training and inference
- Handles non-linear relationships

### XGBoost
- Alternative gradient boosting
- Robust performance
- More hyperparameter control

### Residual Mode

When `use_residual=True`, models predict the **deviation from Elo P0**:
- Target = Actual Outcome - Elo P0
- Prediction = Elo P0 + ML Residual
- Better calibration by anchoring to Elo baseline

## Evaluation Metrics

- **Accuracy**: Percentage of correct predictions
- **Log Loss**: Probabilistic loss (lower is better)
- **Brier Score**: Mean squared error of probabilities (lower is better)
- **AUC-ROC**: Discriminative ability (higher is better)
- **Calibration**: Do predicted probabilities match observed frequencies?

## Module Entry Points

All modules support `python -m` execution:

```bash
# Prediction runner
python -m src.predict

# Custom training script (if created)
python -m src.models.train

# Evaluation script (if created)
python -m src.eval
```

## License

MIT License - see LICENSE file

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make changes with tests
4. Run `make test` and `make lint`
5. Submit a pull request

## Acknowledgments

- StatPal API for NBA data
- Elo rating system for chess adapted to basketball
- LightGBM and XGBoost for gradient boosting implementations
