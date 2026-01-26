"""
Tests for NbaApiClient class.
"""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.nba_api_client.client import (
    NbaApiClient,
    get_current_season,
    get_season_year,
)


class TestSeasonHelpers:
    """Tests for season helper functions."""

    def test_get_current_season_format(self):
        """Test that get_current_season returns correct format."""
        season = get_current_season()
        # Format should be 'YYYY-YY'
        assert len(season) == 7
        assert season[4] == "-"
        year = int(season[:4])
        assert 2000 <= year <= 2100

    def test_get_season_year_returns_int(self):
        """Test that get_season_year returns integer."""
        year = get_season_year()
        assert isinstance(year, int)
        assert 2000 <= year <= 2100

    @patch("src.nba_api_client.client.datetime")
    def test_season_before_october(self, mock_datetime):
        """Test that season calculation works before October."""
        mock_datetime.now.return_value = datetime(2025, 5, 15)
        year = get_season_year()
        assert year == 2024  # Previous year's season

    @patch("src.nba_api_client.client.datetime")
    def test_season_after_october(self, mock_datetime):
        """Test that season calculation works after October."""
        mock_datetime.now.return_value = datetime(2025, 11, 15)
        year = get_season_year()
        assert year == 2025  # Current year's season


class TestNbaApiClient:
    """Tests for NbaApiClient."""

    @pytest.fixture
    def client(self):
        """Create NbaApiClient instance."""
        return NbaApiClient(rate_limit_seconds=0.0)  # No rate limiting for tests

    def test_format_season_from_int(self, client):
        """Test _format_season with integer input."""
        assert client._format_season(2024) == "2024-25"
        assert client._format_season(2023) == "2023-24"

    def test_format_season_from_string(self, client):
        """Test _format_season with string input."""
        assert client._format_season("2024-25") == "2024-25"
        assert client._format_season("2024") == "2024-25"

    def test_format_season_none(self, client):
        """Test _format_season with None returns current season."""
        season = client._format_season(None)
        assert "-" in season
        assert len(season) == 7

    def test_parse_record(self, client):
        """Test _parse_record parses win-loss records."""
        assert client._parse_record("15-5") == (15, 5)
        assert client._parse_record("0-0") == (0, 0)
        assert client._parse_record("") == (0, 0)
        assert client._parse_record("-") == (0, 0)
        assert client._parse_record(None) == (0, 0)

    def test_parse_streak(self, client):
        """Test _parse_streak parses streak strings."""
        assert client._parse_streak("W5") == ("W", 5)
        assert client._parse_streak("L3") == ("L", 3)
        assert client._parse_streak("W10") == ("W", 10)
        assert client._parse_streak("") == ("", 0)
        assert client._parse_streak(None) == ("", 0)


class TestNbaApiClientStandings:
    """Tests for get_standings method."""

    @pytest.fixture
    def mock_standings_df(self):
        """Create mock standings DataFrame."""
        return pd.DataFrame(
            {
                "TeamAbbreviation": ["ATL", "BOS", "LAL"],
                "Conference": ["East", "East", "West"],
                "Division": ["Southeast", "Atlantic", "Pacific"],
                "WINS": [25, 35, 30],
                "LOSSES": [15, 10, 12],
                "WinPCT": [0.625, 0.778, 0.714],
                "HOME": ["15-5", "18-2", "17-3"],
                "ROAD": ["10-10", "17-8", "13-9"],
                "L10": ["7-3", "8-2", "6-4"],
                "strCurrentStreak": ["W3", "W5", "L2"],
                "PlayoffRank": [5, 1, 3],
                "LeagueRank": [12, 2, 5],
                "ConferenceGamesBack": [10.0, 0.0, 5.0],
            }
        )

    def test_transform_standings(self, mock_standings_df):
        """Test _transform_standings transforms data correctly."""
        client = NbaApiClient(rate_limit_seconds=0.0)
        results = client._transform_standings(mock_standings_df, 2024)

        assert len(results) == 3

        # Check first team (Atlanta)
        atl = results[0]
        assert atl["team_abbr"] == "atl"
        assert atl["conference"] == "East"
        assert atl["division"] == "Southeast"
        assert atl["wins"] == 25
        assert atl["losses"] == 15
        assert atl["win_pct"] == 0.625
        assert atl["home_wins"] == 15
        assert atl["home_losses"] == 5
        assert atl["away_wins"] == 10
        assert atl["away_losses"] == 10
        assert atl["last_10_wins"] == 7
        assert atl["last_10_losses"] == 3
        assert atl["streak_type"] == "W"
        assert atl["streak_length"] == 3
        assert atl["rank_conference"] == 5
        assert atl["rank_overall"] == 12
        assert atl["season"] == 2024

    @patch("src.nba_api_client.client.leaguestandings.LeagueStandings")
    def test_get_standings_calls_api(self, mock_standings_class, mock_standings_df):
        """Test that get_standings calls the API correctly."""
        mock_instance = MagicMock()
        mock_instance.get_data_frames.return_value = [mock_standings_df]
        mock_standings_class.return_value = mock_instance

        client = NbaApiClient(rate_limit_seconds=0.0)
        results = client.get_standings(season=2024)

        mock_standings_class.assert_called_once_with(
            league_id="00",
            season="2024-25",
            season_type="Regular Season",
        )
        assert len(results) == 3


class TestNbaApiClientPlayerStats:
    """Tests for get_all_player_stats method."""

    @pytest.fixture
    def mock_player_stats_df(self):
        """Create mock player stats DataFrame."""
        return pd.DataFrame(
            {
                "PLAYER_ID": [201939, 203507, 2544],
                "PLAYER_NAME": ["Stephen Curry", "Giannis Antetokounmpo", "LeBron James"],
                "TEAM_ABBREVIATION": ["GSW", "MIL", "LAL"],
                "GP": [50, 48, 52],
                "PTS": [28.5, 30.2, 25.8],
                "AST": [6.2, 5.8, 8.1],
                "REB": [5.1, 11.5, 7.3],
                "MIN": [34.2, 35.8, 33.5],
                "FG_PCT": [0.465, 0.612, 0.520],
                "FG3_PCT": [0.428, 0.285, 0.395],
                "FT_PCT": [0.915, 0.658, 0.750],
                "STL": [1.2, 1.1, 1.3],
                "BLK": [0.4, 1.5, 0.6],
                "TOV": [3.1, 3.5, 3.8],
            }
        )

    def test_transform_player_stats(self, mock_player_stats_df):
        """Test _transform_player_stats transforms data correctly."""
        client = NbaApiClient(rate_limit_seconds=0.0)
        results = client._transform_player_stats(mock_player_stats_df, 2024)

        assert len(results) == 3

        # Check first player (Curry)
        curry = results[0]
        assert curry["player_id"] == "201939"
        assert curry["player_name"] == "Stephen Curry"
        assert curry["team_abbr"] == "gsw"
        assert curry["games_played"] == 50
        assert curry["ppg"] == 28.5
        assert curry["apg"] == 6.2
        assert curry["rpg"] == 5.1
        assert curry["mpg"] == 34.2
        assert curry["fg_pct"] == 0.465
        assert curry["three_p_pct"] == 0.428
        assert curry["ft_pct"] == 0.915
        assert curry["season"] == 2024

    @patch("src.nba_api_client.client.leaguedashplayerstats.LeagueDashPlayerStats")
    def test_get_all_player_stats_calls_api(
        self, mock_stats_class, mock_player_stats_df
    ):
        """Test that get_all_player_stats calls the API correctly."""
        mock_instance = MagicMock()
        mock_instance.get_data_frames.return_value = [mock_player_stats_df]
        mock_stats_class.return_value = mock_instance

        client = NbaApiClient(rate_limit_seconds=0.0)
        results = client.get_all_player_stats(season=2024, per_mode="PerGame")

        mock_stats_class.assert_called_once_with(
            season="2024-25",
            season_type_all_star="Regular Season",
            per_mode_detailed="PerGame",
        )
        assert len(results) == 3


class TestNbaApiClientRoster:
    """Tests for get_team_roster method."""

    @pytest.fixture
    def mock_roster_df(self):
        """Create mock roster DataFrame."""
        return pd.DataFrame(
            {
                "PLAYER_ID": [201939, 203110, 1628369],
                "PLAYER": ["Stephen Curry", "Draymond Green", "Jonathan Kuminga"],
                "POSITION": ["G", "F", "F"],
                "AGE": [35, 33, 21],
                "NUM": ["30", "23", "00"],
            }
        )

    def test_transform_roster(self, mock_roster_df):
        """Test _transform_roster transforms data correctly."""
        client = NbaApiClient(rate_limit_seconds=0.0)
        results = client._transform_roster(mock_roster_df, "gsw", 2024)

        assert len(results) == 3

        # Check first player (Curry)
        curry = results[0]
        assert curry["player_id"] == "201939"
        assert curry["name"] == "Stephen Curry"
        assert curry["team_abbr"] == "gsw"
        assert curry["position"] == "G"
        assert curry["age"] == 35
        assert curry["jersey_number"] == 30
        assert curry["salary"] is None  # nba_api doesn't provide salary
        assert curry["season"] == 2024

    @patch("src.nba_api_client.client.commonteamroster.CommonTeamRoster")
    def test_get_team_roster_calls_api(self, mock_roster_class, mock_roster_df):
        """Test that get_team_roster calls the API correctly."""
        mock_instance = MagicMock()
        mock_instance.get_data_frames.return_value = [mock_roster_df]
        mock_roster_class.return_value = mock_instance

        client = NbaApiClient(rate_limit_seconds=0.0)
        results = client.get_team_roster("gsw", season=2024)

        mock_roster_class.assert_called_once_with(
            team_id=1610612744,  # GSW's nba_api ID
            season="2024-25",
        )
        assert len(results) == 3


class TestNbaApiClientRetry:
    """Tests for retry logic."""

    def test_retry_on_failure(self):
        """Test that client retries on API failure."""
        client = NbaApiClient(
            rate_limit_seconds=0.0,
            max_retries=3,
            retry_delay=0.01,  # Fast for tests
        )

        call_count = 0

        def failing_func():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise Exception("API error")
            return "success"

        result = client._call_with_retry(failing_func)
        assert result == "success"
        assert call_count == 3

    def test_retry_exhausted(self):
        """Test that client raises after max retries."""
        client = NbaApiClient(
            rate_limit_seconds=0.0,
            max_retries=2,
            retry_delay=0.01,
        )

        def always_fails():
            raise Exception("Permanent failure")

        with pytest.raises(Exception, match="Permanent failure"):
            client._call_with_retry(always_fails)
