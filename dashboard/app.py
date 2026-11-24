"""
Streamlit dashboard for NBA predictions.

Run with: streamlit run dashboard/app.py
or: make run-dashboard
"""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

import pandas as pd
import streamlit as st

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.eval_profit import HOLDOUT_SEASONS
from src.db.repository import DatabaseRepository
from src.elo.engine import EloEngine

st.set_page_config(
    page_title="NBA Win Predictor",
    page_icon="🏀",
    layout="wide",
)


@st.cache_resource
def get_components():
    """Initialize components (cached)."""
    db_repo = DatabaseRepository()
    elo_engine = EloEngine(db_repo=db_repo)
    return db_repo, elo_engine


def show_performance():
    """Display saved reports from the offline evaluation commands."""
    runs = Path("runs")
    for title, pattern, command in (
        ("Elo prediction accuracy", "*_elo_v1/metrics.json", "eval_elo"),
        ("Elo return against Proto odds", "*_profit_elo_v1/report.json", "eval_profit"),
    ):
        st.subheader(title)
        path = max(runs.glob(pattern), default=None)
        if path is None:
            st.info(f"No report saved. Run `python -m scripts.{command}`.")
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            st.caption(f"Saved run · {path.parent.name}")
            if command == "eval_elo":
                overall = report["overall"]
                st.caption(
                    f"{report['first_date']} to {report['last_date']} · "
                    f"{int(overall['n_samples']):,} games"
                )
                cols = st.columns(4)
                cols[0].metric("Accuracy", f"{overall['accuracy']:.1%}")
                cols[1].metric("Log loss", f"{overall['log_loss']:.4f}")
                cols[2].metric("Brier score", f"{overall['brier_score']:.4f}")
                cols[3].metric("AUC-ROC", f"{overall['auc_roc']:.3f}")
            else:
                seasons = report["seasons"]
                summary = report["summary"]
                scope = "Development seasons"
                if report["holdout_included"]:
                    seasons = [year for year in seasons if year in HOLDOUT_SEASONS]
                    summary = report["holdout"]
                    scope = "Final hold-out seasons"
                st.caption(
                    f"{scope} · season start years {', '.join(map(str, seasons))} · "
                    f"{report['odds_mode']} odds · threshold {report['threshold']}"
                )
                rows = []
                for key, name in (
                    ("single", "Single"),
                    ("combo2", "2 games"),
                    ("combo3", "3 games"),
                ):
                    result = summary[key]["overall"]
                    roi = result["roi"]
                    rows.append(
                        {
                            "Selection": name,
                            "Slips": result["slips"],
                            "Returned / staked": f"{roi:.1%}" if roi is not None else "—",
                        }
                    )
                st.dataframe(pd.DataFrame(rows), hide_index=True)
        except (OSError, ValueError, KeyError, TypeError):
            st.warning(f"Could not read {path}. Recreate it with `python -m scripts.{command}`.")


def main():
    st.title("🏀 NBA Win Probability Predictor")
    st.markdown("*Powered by historical Elo ratings*")

    # Sidebar
    st.sidebar.header("Settings")

    # Date selector
    prediction_date = st.sidebar.date_input(
        "Select Date",
        value=datetime.now() + timedelta(days=1),
    )

    # Load components
    db_repo, elo_engine = get_components()

    # Main content
    tab1, tab2, tab3 = st.tabs(["📊 Predictions", "📈 Team Ratings", "🎯 Model Performance"])

    with tab1:
        st.header(f"Predictions for {prediction_date.strftime('%B %d, %Y')}")

        games = db_repo.get_games_by_date(prediction_date)
        status = db_repo.get_collection_status(prediction_date)
        for label, key in (
            ("Game rows last updated", "last_game"),
            ("Proto lines last updated", "last_odds"),
        ):
            timestamp = status[key]
            st.caption(
                f"{label} · {timestamp:%Y-%m-%d %H:%M} UTC" if timestamp else f"{label} · No data"
            )

        if status["schedule_end"]:
            st.caption(f"Last stored game date · {status['schedule_end']} (US Eastern)")
        if status["last_tipoff"]:
            st.caption(f"Last Proto game tip-off · {status['last_tipoff']:%Y-%m-%d %H:%M} UTC")

        # Get predictions for the date
        predictions = db_repo.get_predictions_by_date(prediction_date)

        st.write(
            f"{len(games)} games stored · {status['priced_games']} with linked Proto odds · "
            f"{len({p.game_id for p in predictions})} with saved predictions"
        )
        if predictions:
            # Display predictions in a table
            pred_data = []
            for pred in predictions:
                game = db_repo.get_game(cast(int, pred.game_id))
                if game:
                    home_team = db_repo.get_team_by_id(cast(int, game.home_team_id))
                    away_team = db_repo.get_team_by_id(cast(int, game.away_team_id))

                    pred_data.append(
                        {
                            "Game": f"{away_team.abbreviation if away_team else game.away_team_id} @ {home_team.abbreviation if home_team else game.home_team_id}",
                            "Home Win %": f"{pred.home_win_prob_ml * 100:.1f}%",
                            "Elo P0": f"{pred.home_win_prob_elo * 100:.1f}%",
                            "Model": pred.model_type,
                            "Home Elo": f"{pred.home_team_elo:.0f}",
                            "Away Elo": f"{pred.away_team_elo:.0f}",
                        }
                    )

            df = pd.DataFrame(pred_data)
            st.dataframe(df, use_container_width=True)
        elif not games:
            st.info("No games stored for this date.")
        elif any(game.status == "Scheduled" for game in games):
            st.info(f"Predictions pending. Run `python -m src.predict --date {prediction_date}`.")
        else:
            st.info("No saved predictions. There are no scheduled games awaiting prediction.")

    with tab2:
        st.header("Current Team Elo Ratings")

        # Get current season
        current_season = datetime.now().year
        if datetime.now().month < 7:  # NBA season spans calendar years
            current_season -= 1

        # Get all teams
        teams = db_repo.get_all_teams()

        if teams:
            elo_engine.replay_before(current_season, datetime.now().date())
            team_data = []
            for team in teams:
                elo = elo_engine.get_team_rating(cast(int, team.id), current_season)
                team_data.append(
                    {
                        "Team": team.name,
                        "Abbr": team.abbreviation,
                        "Conference": team.conference or "N/A",
                        "Elo Rating": round(elo, 1),
                    }
                )

            df = pd.DataFrame(team_data)
            df = df.sort_values("Elo Rating", ascending=False)
            st.dataframe(df, use_container_width=True)
        else:
            st.info("No team data available. Teams will be populated when fetching games.")

    with tab3:
        show_performance()

    # Footer
    st.sidebar.markdown("---")
    st.sidebar.markdown("### About")
    st.sidebar.markdown(
        """
    This dashboard displays NBA game win probabilities using:
    - **Elo P0**: Base probability from team Elo ratings
    - **Baseline**: Replayed from completed games before the prediction date
    
    Run `python -m src.predict` to generate predictions for tomorrow's games.
    """
    )


if __name__ == "__main__":
    main()
