# NBA Predictor - Quick Start Guide

## Installation

```bash
# Install dependencies
make install

# Install dev dependencies (for testing)
make install-dev

# Configure environment
cp .env.example .env
# Edit .env and set STATPAL_ACCESS_KEY
```

## Basic Usage

### 1. Predict Tomorrow's Games

```bash
python -m src.predict
# or
make run-predict
```

### 2. Launch Dashboard

```bash
streamlit run dashboard/app.py
# or
make run-dashboard
```

### 3. Run Tests

```bash
pytest
# or
make test
```

## Code Examples

### Calculate Elo Win Probability

```python
from src.db import DatabaseRepository
from src.elo import EloEngine

db = DatabaseRepository()
elo = EloEngine(db_repo=db)

# Calculate P0 for a matchup
home_win_prob, home_elo, away_elo = elo.calculate_p0(
    home_team_id=1,
    away_team_id=2,
    season=2024
)

print(f"Home win probability: {home_win_prob:.1%}")
```

### Extract Features

```python
from src.features import InjuryFeatureExtractor, RosterPowerExtractor

injury_extractor = InjuryFeatureExtractor()
roster_extractor = RosterPowerExtractor()

# Get injury features
injury_features = injury_extractor.extract_features(
    home_team_id=1,
    away_team_id=2
)

# Get roster features
roster_features = roster_extractor.extract_features(
    home_team_id=1,
    away_team_id=2
)

print(f"Injury impact diff: {injury_features['injury_impact_diff']:.2f}")
print(f"Roster power diff: {roster_features['roster_power_diff']:.2f}")
```

### Train ML Model

```python
from src.models import ModelTrainer
import pandas as pd
import numpy as np

# Prepare data (from database or CSV)
X = pd.DataFrame(...)  # features
y = np.array(...)      # outcomes (1=home win, 0=away win)
p0 = np.array(...)     # Elo base probabilities

# Train model
trainer = ModelTrainer(
    model_type="lightgbm",
    use_residual=True  # Predict deviation from Elo
)

metrics = trainer.train(X, y, p0=p0)
trainer.save()

print(f"Test accuracy: {metrics['test_accuracy']:.3f}")
```

### Make Predictions

```python
from src.models import ModelPredictor
from pathlib import Path

# Load trained model
predictor = ModelPredictor(
    model_path=Path("models/lightgbm_residual_model.pkl")
)

# Predict single game
features = {
    "injury_impact_diff": -2.0,
    "roster_power_diff": 5.0,
    "h2h_advantage": 1.5,
    "rest_advantage": 1,
    # ... other features
}

prob = predictor.predict_probability(
    features=features,
    p0=0.64  # Elo base probability
)

print(f"Final win probability: {prob:.1%}")
```

## Project Structure Overview

```
src/
├── statpal/      # API client (caching, retry, backoff)
├── db/           # Database (SQLAlchemy ORM + repository)
├── elo/          # Elo rating system (P0 calculation)
├── features/     # Feature extractors (5 types)
├── models/       # ML models (train/predict/ensemble)
├── predict/      # Prediction runner (entry point)
└── eval/         # Evaluation metrics

dashboard/        # Streamlit UI
configs/          # YAML configuration
tests/            # Test suite
```

## Workflow

1. **Data Collection**: StatPal API fetches games, teams, players
2. **Elo P0**: Calculate base win probability from team ratings
3. **Features**: Extract injury, roster, H2H, rest, rolling stats
4. **ML Correction**: Apply trained model to adjust P0
5. **Storage**: Save predictions to database
6. **Evaluation**: Track accuracy, log loss, calibration

## Configuration

Edit `.env` or `configs/default.yaml`:

```yaml
# Elo settings
elo:
  initial_rating: 1500.0
  k_factor: 20.0
  home_advantage: 100.0

# Model settings
model:
  type: "lightgbm"  # logistic, lightgbm, xgboost
  use_residual_correction: true
```

## Development

```bash
# Format code
make format

# Run linting
make lint

# Clean cache
make clean
```

## Need Help?

See full documentation in [README.md](README.md)
