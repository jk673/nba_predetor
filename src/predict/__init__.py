"""Offline Elo baseline predictions from previously collected games."""

import argparse
import logging
from datetime import date, datetime, timedelta

from ..db.repository import DatabaseRepository
from ..elo.engine import EloEngine
from ..features.h2h import HeadToHeadExtractor
from ..features.rest import RestAdvantageExtractor
from ..features.rolling import RollingStatsExtractor

logger = logging.getLogger(__name__)


class TomorrowPredictor:
    """Predict stored schedules with historical, date-bounded Elo ratings."""

    def __init__(self, db_repo: DatabaseRepository | None = None):
        self.db_repo = db_repo or DatabaseRepository()
        self.elo_engine = EloEngine(db_repo=self.db_repo)
        self.h2h_extractor = HeadToHeadExtractor(db_repo=self.db_repo)
        self.rest_extractor = RestAdvantageExtractor(db_repo=self.db_repo)
        self.rolling_extractor = RollingStatsExtractor(db_repo=self.db_repo)

    def predict_game(
        self,
        game_id: int,
        home_team_id: int,
        away_team_id: int,
        game_date: date | datetime,
        season: int,
    ):
        day = game_date.date() if isinstance(game_date, datetime) else game_date
        history_count = self.elo_engine.replay_before(season, day)
        p0, home_elo, away_elo = self.elo_engine.calculate_p0(home_team_id, away_team_id, season)
        features = {"history_games": history_count}
        features.update(
            self.h2h_extractor.extract_features(home_team_id, away_team_id, season, before_date=day)
        )
        features.update(
            self.rest_extractor.extract_features(home_team_id, away_team_id, day, season)
        )
        features.update(
            self.rolling_extractor.extract_features(
                home_team_id, away_team_id, season, before_date=day
            )
        )
        if not history_count:
            logger.warning("Game %s: no prior results; using initial Elo ratings", game_id)
        prediction = {
            "game_id": game_id,
            "home_win_prob_elo": p0,
            "home_win_prob_ml": p0,
            "home_team_elo": home_elo,
            "away_team_elo": away_elo,
            "model_type": "elo_v1",
            "features": features,
        }
        self.db_repo.save_prediction(prediction)
        return {**prediction, "home_team_id": home_team_id, "away_team_id": away_team_id}

    def run(self, target_date: date | datetime | None = None) -> list[dict]:
        target_date = target_date or date.today() + timedelta(days=1)
        games = self.db_repo.get_games_by_date(target_date)
        if not games:
            raise ValueError(
                f"No stored games for {target_date}. Collect the season schedule first: "
                f"python -m scripts.backfill_espn --start-date {target_date:%Y-%m-%d} "
                f"--end-date {target_date:%Y-%m-%d}"
            )
        results = []
        for game in games:
            if game.is_completed:
                continue
            results.append(
                self.predict_game(
                    game.game_id, game.home_team_id, game.away_team_id, game.date, game.season
                )
            )
        return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Predict stored NBA schedules with Elo")
    parser.add_argument(
        "--date", type=date.fromisoformat, default=None, help="YYYY-MM-DD (default: tomorrow)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        results = TomorrowPredictor().run(args.date)
    except Exception as exc:
        logger.error("Prediction failed: %s", exc)
        return 1
    for result in results:
        print(f"Game {result['game_id']}: home win {result['home_win_prob_elo']:.1%} (Elo)")
    if not results:
        logger.info("No unfinished games on the selected date")
    return 0
