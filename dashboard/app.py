"""
Streamlit dashboard for NBA predictions.

Run with: streamlit run dashboard/app.py
or: make run-dashboard
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

import pandas as pd
import streamlit as st

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.db.repository import DatabaseRepository
from src.elo.engine import EloEngine
from src.nba_api_client import NbaApiClient

st.set_page_config(
    page_title="NBA Win Predictor",
    page_icon="🏀",
    layout="wide",
)


@st.cache_resource
def get_components():
    """Initialize components (cached)."""
    api_client = NbaApiClient(rate_limit_seconds=0.6)
    db_repo = DatabaseRepository()
    elo_engine = EloEngine(db_repo=db_repo)
    return api_client, db_repo, elo_engine


def main():
    st.title("🏀 NBA Win Probability Predictor")
    st.markdown("*Powered by Elo ratings and ML feature corrections*")

    # Sidebar
    st.sidebar.header("Settings")

    # Date selector
    prediction_date = st.sidebar.date_input(
        "Select Date",
        value=datetime.now() + timedelta(days=1),
    )

    # Load components
    api_client, db_repo, elo_engine = get_components()

    # Main content
    tab1, tab2, tab3 = st.tabs(["📊 Predictions", "📈 Team Ratings", "🎯 Model Performance"])

    with tab1:
        st.header(f"Predictions for {prediction_date.strftime('%B %d, %Y')}")

        # Get predictions for the date
        predictions = db_repo.get_predictions_by_date(
            datetime.combine(prediction_date, datetime.min.time())
        )

        if predictions:
            # Display predictions in a table
            pred_data = []
            for pred in predictions:
                game = db_repo.get_game(cast(int, pred.game_id))
                if game:
                    home_team = db_repo.get_team(cast(int, game.home_team_id))
                    away_team = db_repo.get_team(cast(int, game.away_team_id))

                    pred_data.append(
                        {
                            "Game": f"{away_team.abbreviation if away_team else game.away_team_id} @ {home_team.abbreviation if home_team else game.home_team_id}",
                            "Home Win %": f"{pred.home_win_prob_ml * 100:.1f}%",
                            "Elo P0": f"{pred.home_win_prob_elo * 100:.1f}%",
                            "ML Adjust": f"{(pred.home_win_prob_ml - pred.home_win_prob_elo) * 100:+.1f}%",
                            "Home Elo": f"{pred.home_team_elo:.0f}",
                            "Away Elo": f"{pred.away_team_elo:.0f}",
                        }
                    )

            df = pd.DataFrame(pred_data)
            st.dataframe(df, use_container_width=True)
        else:
            st.info(
                f"No predictions available for {prediction_date}. Run the prediction pipeline first."
            )

            # Show sample game fetch
            if st.button("Fetch Games for This Date"):
                games = api_client.get_games_for_date(
                    datetime.combine(prediction_date, datetime.min.time())
                )
                if games:
                    st.success(f"Found {len(games)} games")
                    for game in games:
                        st.write(f"Game {game.get('game_id')}: {game.get('away_team_id')} @ {game.get('home_team_id')}")
                else:
                    st.warning("No games found for this date")

    with tab2:
        st.header("Current Team Elo Ratings")

        # Get current season
        current_season = datetime.now().year
        if datetime.now().month < 7:  # NBA season spans calendar years
            current_season -= 1

        # Get all teams
        teams = db_repo.get_all_teams()

        if teams:
            team_data = []
            for team in teams:
                elo = elo_engine.get_team_rating(cast(int, team.team_id), current_season)
                team_data.append(
                    {
                        "Team": team.name,
                        "Abbr": team.abbreviation,
                        "Conference": team.conference or "N/A",
                        "Elo Rating": f"{elo:.0f}",
                    }
                )

            df = pd.DataFrame(team_data)
            df = df.sort_values("Elo Rating", ascending=False)
            st.dataframe(df, use_container_width=True)
        else:
            st.info("No team data available. Teams will be populated when fetching games.")

    with tab3:
        st.header("Model Performance Metrics")

        # Get all predictions with outcomes
        # This would require filtering for completed games
        st.info(
            "Model performance tracking will be displayed here once games are completed and outcomes recorded."
        )

        # Placeholder for metrics
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric("Accuracy", "N/A", help="Percentage of correct predictions")
        with col2:
            st.metric("Log Loss", "N/A", help="Lower is better")
        with col3:
            st.metric("Brier Score", "N/A", help="Lower is better")
        with col4:
            st.metric("AUC-ROC", "N/A", help="Higher is better")

    # Footer
    st.sidebar.markdown("---")
    st.sidebar.markdown("### About")
    st.sidebar.markdown(
        """
    This dashboard displays NBA game win probabilities using:
    - **Elo P0**: Base probability from team Elo ratings
    - **ML Correction**: Adjustments from injury, roster, H2H, rest, and rolling stats
    
    Run `python -m src.predict` to generate predictions for tomorrow's games.
    """
    )


if __name__ == "__main__":
    main()
