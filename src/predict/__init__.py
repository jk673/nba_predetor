"""
Tomorrow's games prediction runner.

Run with: python -m src.predict
"""

import logging
import os
from datetime import datetime, timedelta

from dotenv import load_dotenv

from ..db.repository import DatabaseRepository
from ..elo.engine import EloEngine
from ..features.h2h import HeadToHeadExtractor
from ..features.injury import InjuryFeatureExtractor
from ..features.rest import RestAdvantageExtractor
from ..features.rolling import RollingStatsExtractor
from ..features.roster import RosterPowerExtractor
from ..models.predictor import ModelPredictor
from ..nba_api_client import NbaApiClient

load_dotenv()

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


class TomorrowPredictor:
    """
    Predict outcomes for tomorrow's games.

    Combines Elo P0 with ML feature-based corrections.
    """

    def __init__(self):
        """Initialize predictor with all components."""
        self.api_client = NbaApiClient(rate_limit_seconds=0.6)
        self.db_repo = DatabaseRepository()
        self.elo_engine = EloEngine(db_repo=self.db_repo)

        # Feature extractors
        self.injury_extractor = InjuryFeatureExtractor(api_client=self.api_client)
        self.roster_extractor = RosterPowerExtractor(api_client=self.api_client)
        self.h2h_extractor = HeadToHeadExtractor(db_repo=self.db_repo)
        self.rest_extractor = RestAdvantageExtractor(db_repo=self.db_repo)
        self.rolling_extractor = RollingStatsExtractor(db_repo=self.db_repo)

        # ML predictor (load default model if exists)
        model_type = os.getenv("MODEL_TYPE", "lightgbm")
        use_residual = os.getenv("USE_RESIDUAL_CORRECTION", "true").lower() == "true"
        model_dir = "models"
        mode = "residual" if use_residual else "direct"
        model_path = f"{model_dir}/{model_type}_{mode}_model.pkl"

        self.ml_predictor = None
        if os.path.exists(model_path):
            self.ml_predictor = ModelPredictor(model_path)
            logger.info(f"Loaded ML model: {model_path}")
        else:
            logger.warning(f"No ML model found at {model_path}. Using Elo P0 only.")

    def predict_game(
        self, game_id: int, home_team_id: int, away_team_id: int, game_date: datetime, season: int
    ):
        """
        Predict outcome for a single game.

        Args:
            game_id: Game ID
            home_team_id: Home team ID
            away_team_id: Away team ID
            game_date: Game date
            season: Season year

        Returns:
            Dictionary with prediction results
        """
        # Calculate P0 from Elo
        home_win_prob_elo, home_elo, away_elo = self.elo_engine.calculate_p0(
            home_team_id, away_team_id, season
        )

        logger.info(f"Game {game_id}: Elo P0 = {home_win_prob_elo:.3f}")

        # Extract features
        features = {}

        try:
            injury_features = self.injury_extractor.extract_features(home_team_id, away_team_id)
            features.update(injury_features)
        except Exception as e:
            logger.warning(f"Failed to extract injury features: {e}")

        try:
            roster_features = self.roster_extractor.extract_features(home_team_id, away_team_id)
            features.update(roster_features)
        except Exception as e:
            logger.warning(f"Failed to extract roster features: {e}")

        try:
            h2h_features = self.h2h_extractor.extract_features(home_team_id, away_team_id, season)
            features.update(h2h_features)
        except Exception as e:
            logger.warning(f"Failed to extract H2H features: {e}")

        try:
            rest_features = self.rest_extractor.extract_features(
                home_team_id, away_team_id, game_date, season
            )
            features.update(rest_features)
        except Exception as e:
            logger.warning(f"Failed to extract rest features: {e}")

        try:
            rolling_features = self.rolling_extractor.extract_features(
                home_team_id, away_team_id, season
            )
            features.update(rolling_features)
        except Exception as e:
            logger.warning(f"Failed to extract rolling features: {e}")

        # ML prediction (if model available)
        home_win_prob_ml = home_win_prob_elo  # Default to P0

        if self.ml_predictor:
            try:
                home_win_prob_ml = self.ml_predictor.predict_probability(
                    features, p0=home_win_prob_elo
                )
                logger.info(f"Game {game_id}: ML adjusted = {home_win_prob_ml:.3f}")
            except Exception as e:
                logger.warning(f"ML prediction failed: {e}. Using Elo P0.")

        # Save prediction to database
        prediction_data = {
            "game_id": game_id,
            "home_win_prob_elo": home_win_prob_elo,
            "home_win_prob_ml": home_win_prob_ml,
            "home_team_elo": home_elo,
            "away_team_elo": away_elo,
            "model_type": os.getenv("MODEL_TYPE", "lightgbm") if self.ml_predictor else "elo_only",
            **features,
        }

        self.db_repo.save_prediction(prediction_data)

        return {
            "game_id": game_id,
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "home_win_prob_elo": home_win_prob_elo,
            "home_win_prob_ml": home_win_prob_ml,
            "features": features,
        }

    def run(self, target_date: datetime | None = None):
        """
        Run predictions for all games on target date.

        Args:
            target_date: Date to predict (defaults to tomorrow)
        """
        if target_date is None:
            target_date = datetime.now() + timedelta(days=1)

        logger.info(f"Predicting games for {target_date.strftime('%Y-%m-%d')}")

        # Fetch games from nba_api
        games = self.api_client.get_games_for_date(target_date)

        if not games:
            logger.info("No games found for target date")
            return

        logger.info(f"Found {len(games)} games to predict")

        # Calculate season from target_date
        season = target_date.year if target_date.month >= 10 else target_date.year - 1

        # Predict each game
        for game in games:
            try:
                game_id = game.get("game_id")
                home_team_id = game.get("home_team_id")
                away_team_id = game.get("away_team_id")
                game_date = game.get("game_date", target_date)

                result = self.predict_game(
                    game_id,
                    home_team_id,
                    away_team_id,
                    game_date,
                    season,
                )

                print(f"\nGame {game_id}:")
                print(f"  Home Team: {home_team_id}")
                print(f"  Away Team: {away_team_id}")
                print(f"  Elo P0: {result['home_win_prob_elo']:.1%}")
                print(f"  ML Adjusted: {result['home_win_prob_ml']:.1%}")

            except Exception as e:
                logger.error(f"Failed to predict game {game.get('game_id')}: {e}")

        logger.info("Prediction run complete")


def main():
    """Main entry point."""
    predictor = TomorrowPredictor()
    predictor.run()


if __name__ == "__main__":
    main()
