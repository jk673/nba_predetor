"""
Data Collection Completeness Tests (NBA11-230).

This module contains integration tests to verify NBA data collection completeness
for the 2024-25 season. Tests connect to the production database to validate
actual collected data.

Test Coverage:
- A-1-*: Team Standing/Performance verification (NBA11-235)
- A-2-*: Team Injury List verification (NBA11-236)
- A-3-*: Player Stats verification (NBA11-237)

See docs/PRD_DATA_PIPELINE_INTEGRATION_TEST.md for detailed specifications.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.db.schema import (
    InjuryRecord,
    PlayerSeasonStatsRecord,
    StandingRecord,
)


@pytest.mark.integration
class TestStandingsCompleteness:
    """Test suite for Team Standing/Performance verification (NBA11-235).

    Verifies that standings data is complete and accurate for all 30 NBA teams.
    """

    def test_a_1_1_team_count_is_30(self, db_session: Session, nba_team_count: int):
        """[A-1-1] Verify exactly 30 teams exist in standings.

        Criteria: 30 distinct teams in standings table.
        """
        # Count distinct teams in standings
        result = db_session.query(func.count(func.distinct(StandingRecord.team_id))).scalar()

        assert result == nba_team_count, (
            f"Expected {nba_team_count} teams in standings, found {result}. "
            "Some teams may be missing from data collection."
        )

    def test_a_1_2_required_columns_populated(self, db_session: Session, current_season: int):
        """[A-1-2] Verify required columns exist and are populated.

        Criteria: wins, losses, home_record, away_record, conference,
                  division, last_10_wins, last_10_losses, streak columns
                  have non-NULL values.
        """
        # Get latest standings for current season
        latest_standings = (
            db_session.query(StandingRecord)
            .filter(StandingRecord.season == current_season)
            .order_by(StandingRecord.date.desc())
            .limit(30)
            .all()
        )

        if not latest_standings:
            pytest.skip(f"No standings data found for season {current_season}")

        # Check each required column
        required_columns = [
            ("wins", lambda s: s.wins is not None),
            ("losses", lambda s: s.losses is not None),
            ("home_record", lambda s: s.home_record is not None or s.home_wins is not None),
            ("away_record", lambda s: s.away_record is not None or s.away_wins is not None),
            ("conference", lambda s: s.conference is not None),
            ("division", lambda s: s.division is not None),
            ("last_10 (wins)", lambda s: s.last_10_wins is not None),
            ("last_10 (losses)", lambda s: s.last_10_losses is not None),
            ("streak", lambda s: s.streak is not None or s.streak_type is not None),
        ]

        for col_name, check_fn in required_columns:
            populated_count = sum(1 for s in latest_standings if check_fn(s))
            null_rate = (len(latest_standings) - populated_count) / len(latest_standings)

            assert null_rate < 0.1, (
                f"Column '{col_name}' has {null_rate * 100:.1f}% NULL values. "
                f"Expected < 10% NULL rate for required columns."
            )

    def test_a_1_3_win_pct_calculation_correct(self, db_session: Session, current_season: int):
        """[A-1-3] Verify win_pct calculation is correct.

        Criteria: wins / (wins + losses) = win_pct for 5 random samples.
        """
        # Get 5 standings with at least 1 game played
        standings = (
            db_session.query(StandingRecord)
            .filter(
                StandingRecord.season == current_season,
                StandingRecord.wins + StandingRecord.losses > 0,
            )
            .order_by(func.random())
            .limit(5)
            .all()
        )

        if len(standings) < 5:
            pytest.skip("Not enough standings data with games played")

        for standing in standings:
            total_games = standing.wins + standing.losses
            expected_pct = standing.wins / total_games if total_games > 0 else 0

            # Allow small floating point tolerance
            if standing.win_pct is not None:
                assert abs(standing.win_pct - expected_pct) < 0.01, (
                    f"Win percentage mismatch for team_id={standing.team_id}: "
                    f"calculated={expected_pct:.3f}, stored={standing.win_pct:.3f}"
                )

    def test_a_1_4_conference_split_15_15(self, db_session: Session, current_season: int):
        """[A-1-4] Verify conference distribution is correct.

        Criteria: East = 15 teams, West = 15 teams.
        """
        # Get latest standings grouped by conference
        # Using subquery to get latest date per team
        latest_date_subq = (
            db_session.query(func.max(StandingRecord.date))
            .filter(StandingRecord.season == current_season)
            .scalar_subquery()
        )

        conference_counts = (
            db_session.query(StandingRecord.conference, func.count(StandingRecord.team_id))
            .filter(
                StandingRecord.season == current_season,
                StandingRecord.date == latest_date_subq,
            )
            .group_by(StandingRecord.conference)
            .all()
        )

        if not conference_counts:
            pytest.skip(f"No standings data found for season {current_season}")

        # Convert to dict for easier checking
        conf_dict = {conf: count for conf, count in conference_counts}

        # Check for East and West
        east_count = conf_dict.get("East", 0)
        west_count = conf_dict.get("West", 0)

        assert east_count == 15, f"Expected 15 East teams, found {east_count}"
        assert west_count == 15, f"Expected 15 West teams, found {west_count}"

    def test_a_1_5_data_freshness_within_24_hours(
        self, db_session: Session, current_season: int, freshness_threshold: timedelta
    ):
        """[A-1-5] Verify data freshness is within 24 hours.

        Criteria: updated_at is within 24 hours of current time.
        """
        # Get the most recent updated_at from standings
        latest_update = (
            db_session.query(func.max(StandingRecord.updated_at))
            .filter(StandingRecord.season == current_season)
            .scalar()
        )

        if latest_update is None:
            pytest.skip(f"No standings data found for season {current_season}")

        # Calculate age
        now = datetime.now(UTC)
        # Handle both naive and aware datetimes
        if latest_update.tzinfo is None:
            latest_update = latest_update.replace(tzinfo=UTC)
        data_age = now - latest_update

        assert data_age <= freshness_threshold, (
            f"Standings data is stale: last updated {data_age.total_seconds() / 3600:.1f} hours ago. "
            f"Expected data to be updated within {freshness_threshold.total_seconds() / 3600:.0f} hours."
        )


@pytest.mark.integration
class TestInjuryCompleteness:
    """Test suite for Team Injury List verification (NBA11-236).

    Verifies that injury data collection covers all teams and has valid structure.
    """

    def test_a_2_1_all_30_teams_have_been_checked(self, db_session: Session, nba_team_count: int):
        """[A-2-1] Verify all 30 teams have been checked for injuries.

        Criteria: At least 25 teams have injury records (some may have no injuries).

        Note: Not all teams have injured players at any given time, so we check
        that at least 25 of 30 teams have records (either current or historical).
        """
        # Count distinct teams with injury records
        teams_with_injuries = db_session.query(
            func.count(func.distinct(InjuryRecord.team_id))
        ).scalar()

        # Allow for some teams to have no injuries
        min_expected_teams = 25

        assert teams_with_injuries >= min_expected_teams, (
            f"Expected at least {min_expected_teams} teams to have injury records, "
            f"found {teams_with_injuries}. Data collection may be incomplete."
        )

    def test_a_2_2_status_values_valid(self, db_session: Session):
        """[A-2-2] Verify injury status values are valid.

        Criteria: Only "Sidelined", "GTD" (or similar normalized values).
        """
        # Get distinct status values
        statuses = db_session.query(func.distinct(InjuryRecord.status)).all()
        status_values = [s[0] for s in statuses if s[0] is not None]

        if not status_values:
            pytest.skip("No injury records with status found")

        # Valid status values (normalized)
        valid_statuses = {"Sidelined", "GTD", "Out", "Day-To-Day", "Questionable", "Probable"}

        invalid_statuses = [s for s in status_values if s not in valid_statuses]

        assert len(invalid_statuses) == 0, (
            f"Found invalid injury status values: {invalid_statuses}. "
            f"Expected only: {valid_statuses}"
        )

    def test_a_2_3_player_name_consistency(self, db_session: Session):
        """[A-2-3] Verify player name consistency across records.

        Criteria: Same player_id should always have the same player_name.
        """
        # Find player_ids with multiple different names
        inconsistent_names = (
            db_session.query(
                InjuryRecord.player_id,
                func.count(func.distinct(InjuryRecord.player_name)).label("name_count"),
            )
            .group_by(InjuryRecord.player_id)
            .having(func.count(func.distinct(InjuryRecord.player_name)) > 1)
            .all()
        )

        assert len(inconsistent_names) == 0, (
            f"Found {len(inconsistent_names)} players with inconsistent names. "
            "Player names should be consistent for the same player_id."
        )

    def test_a_2_4_description_null_rate_below_5_percent(self, db_session: Session):
        """[A-2-4] Verify injury description NULL rate is below 5%.

        Criteria: NULL description rate < 5%.
        """
        # Count total and NULL descriptions
        total_count = db_session.query(func.count(InjuryRecord.id)).scalar()

        if total_count == 0:
            pytest.skip("No injury records found")

        null_count = (
            db_session.query(func.count(InjuryRecord.id))
            .filter(InjuryRecord.description.is_(None))
            .scalar()
        )

        null_rate = null_count / total_count
        max_null_rate = 0.05

        assert null_rate < max_null_rate, (
            f"Injury description NULL rate is {null_rate * 100:.1f}%, "
            f"expected < {max_null_rate * 100:.0f}%."
        )

    def test_a_2_5_date_validity(self, db_session: Session):
        """[A-2-5] Verify injury dates are valid.

        Criteria:
        - No future dates
        - No dates more than 1 year old (for active injuries)
        """
        today = date.today()
        one_year_ago = today - timedelta(days=365)

        # Check for future dates
        future_dates = (
            db_session.query(func.count(InjuryRecord.id))
            .filter(InjuryRecord.start_date > today)
            .scalar()
        )

        assert future_dates == 0, (
            f"Found {future_dates} injury records with future start_date. "
            "Injury dates should not be in the future."
        )

        # Check for very old active injuries (more than 1 year)
        # Only check active injuries
        very_old_active = (
            db_session.query(func.count(InjuryRecord.id))
            .filter(
                InjuryRecord.active == True,  # noqa: E712
                InjuryRecord.start_date < one_year_ago,
            )
            .scalar()
        )

        # This is a warning, not a hard failure (some injuries can last > 1 year)
        if very_old_active > 0:
            pytest.warns(
                UserWarning,
                match=f"Found {very_old_active} active injuries older than 1 year",
            )


@pytest.mark.integration
class TestPlayerStatsCompleteness:
    """Test suite for Player Stats verification (NBA11-237).

    Verifies that player statistics are complete and accurate.
    """

    def test_a_3_1_player_count_at_least_400(
        self, db_session: Session, current_season: int, min_total_players: int
    ):
        """[A-3-1] Verify player count is at least 400.

        Criteria: >= 400 distinct players with stats for current season.
        """
        player_count = (
            db_session.query(func.count(func.distinct(PlayerSeasonStatsRecord.player_id)))
            .filter(PlayerSeasonStatsRecord.season == current_season)
            .scalar()
        )

        assert player_count >= min_total_players, (
            f"Expected at least {min_total_players} players with stats, "
            f"found {player_count}. Player data collection may be incomplete."
        )

    def test_a_3_2_team_distribution_at_least_10_per_team(
        self, db_session: Session, current_season: int, min_players_per_team: int
    ):
        """[A-3-2] Verify each team has at least 10 players.

        Criteria: Each team has >= 10 players with stats.
        """
        # Count players per team
        team_player_counts = (
            db_session.query(
                PlayerSeasonStatsRecord.team_abbr,
                func.count(func.distinct(PlayerSeasonStatsRecord.player_id)).label("player_count"),
            )
            .filter(PlayerSeasonStatsRecord.season == current_season)
            .group_by(PlayerSeasonStatsRecord.team_abbr)
            .all()
        )

        if not team_player_counts:
            pytest.skip(f"No player stats found for season {current_season}")

        # Find teams with fewer than minimum players
        undercount_teams = [
            (team, count) for team, count in team_player_counts if count < min_players_per_team
        ]

        assert len(undercount_teams) == 0, (
            f"Found {len(undercount_teams)} teams with fewer than {min_players_per_team} players: "
            f"{undercount_teams[:5]}..."  # Show first 5
        )

    def test_a_3_3_core_stats_null_rate_below_1_percent(
        self, db_session: Session, current_season: int
    ):
        """[A-3-3] Verify core stats NULL rate is below 1%.

        Criteria: ppg, rpg, apg, mpg, fg_pct, three_p_pct have < 1% NULL rate.
        """
        total_count = (
            db_session.query(func.count(PlayerSeasonStatsRecord.id))
            .filter(PlayerSeasonStatsRecord.season == current_season)
            .scalar()
        )

        if total_count == 0:
            pytest.skip(f"No player stats found for season {current_season}")

        # Check each core stat column
        core_stats = [
            ("ppg", PlayerSeasonStatsRecord.ppg),
            ("rpg", PlayerSeasonStatsRecord.rpg),
            ("apg", PlayerSeasonStatsRecord.apg),
            ("mpg", PlayerSeasonStatsRecord.mpg),
            ("fg_pct", PlayerSeasonStatsRecord.fg_pct),
            ("three_p_pct", PlayerSeasonStatsRecord.three_p_pct),
        ]

        max_null_rate = 0.01

        for stat_name, stat_col in core_stats:
            null_count = (
                db_session.query(func.count(PlayerSeasonStatsRecord.id))
                .filter(
                    PlayerSeasonStatsRecord.season == current_season,
                    stat_col.is_(None),
                )
                .scalar()
            )
            null_rate = null_count / total_count

            assert null_rate < max_null_rate, (
                f"Core stat '{stat_name}' has {null_rate * 100:.1f}% NULL rate, "
                f"expected < {max_null_rate * 100:.0f}%."
            )

    def test_a_3_4_value_ranges_valid(self, db_session: Session, current_season: int):
        """[A-3-4] Verify stat value ranges are valid.

        Criteria:
        - PPG: 0-50
        - MPG: 0-48
        - FG%: 0-1.0
        """
        # Check PPG range (0-50)
        invalid_ppg = (
            db_session.query(func.count(PlayerSeasonStatsRecord.id))
            .filter(
                PlayerSeasonStatsRecord.season == current_season,
                (PlayerSeasonStatsRecord.ppg < 0) | (PlayerSeasonStatsRecord.ppg > 50),
            )
            .scalar()
        )

        assert invalid_ppg == 0, f"Found {invalid_ppg} records with PPG outside 0-50 range."

        # Check MPG range (0-48)
        invalid_mpg = (
            db_session.query(func.count(PlayerSeasonStatsRecord.id))
            .filter(
                PlayerSeasonStatsRecord.season == current_season,
                (PlayerSeasonStatsRecord.mpg < 0) | (PlayerSeasonStatsRecord.mpg > 48),
            )
            .scalar()
        )

        assert invalid_mpg == 0, f"Found {invalid_mpg} records with MPG outside 0-48 range."

        # Check FG% range (0-1.0)
        invalid_fg_pct = (
            db_session.query(func.count(PlayerSeasonStatsRecord.id))
            .filter(
                PlayerSeasonStatsRecord.season == current_season,
                (PlayerSeasonStatsRecord.fg_pct < 0) | (PlayerSeasonStatsRecord.fg_pct > 1.0),
            )
            .scalar()
        )

        assert invalid_fg_pct == 0, f"Found {invalid_fg_pct} records with FG% outside 0-1.0 range."

    def test_a_3_5_star_players_data_exists(
        self, db_session: Session, current_season: int, star_players: list[dict]
    ):
        """[A-3-5] Verify star player data exists and is reasonable.

        Criteria: LeBron, Curry, Giannis, Doncic, Jokic have data.
        """
        missing_stars = []

        for player in star_players:
            # Search for player by any of the name patterns
            # (supports both ASCII and accented versions)
            result = None
            for pattern in player["name_patterns"]:
                result = (
                    db_session.query(PlayerSeasonStatsRecord)
                    .filter(
                        PlayerSeasonStatsRecord.season == current_season,
                        PlayerSeasonStatsRecord.player_name.like(pattern),
                    )
                    .first()
                )
                if result is not None:
                    break

            if result is None:
                missing_stars.append(player["name"])
            elif result.ppg is not None and result.ppg < player["min_ppg"]:
                # This is a soft check - star players should have reasonable PPG
                pytest.warns(
                    UserWarning,
                    match=f"{player['name']} has unusually low PPG: {result.ppg}",
                )

        assert len(missing_stars) == 0, (
            f"Missing stats for star players: {missing_stars}. "
            "Player data collection may be incomplete."
        )
