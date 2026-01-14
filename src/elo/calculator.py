"""
Elo rating calculation utilities.
"""

import math


def calculate_win_probability(
    rating_a: float, rating_b: float, home_advantage: float = 100.0
) -> float:
    """
    Calculate win probability for team A against team B using Elo ratings.

    Formula: P(A wins) = 1 / (1 + 10^((rating_b - rating_a - home_advantage) / 400))

    Args:
        rating_a: Elo rating of team A (home team)
        rating_b: Elo rating of team B (away team)
        home_advantage: Home court advantage in Elo points (default: 100)

    Returns:
        Win probability for team A (0.0 to 1.0)
    """
    rating_diff = rating_a - rating_b + home_advantage
    expected_score = 1 / (1 + math.pow(10, -rating_diff / 400.0))
    return expected_score


def calculate_elo_change(
    rating: float,
    actual_score: float,
    expected_score: float,
    k_factor: float = 20.0,
) -> float:
    """
    Calculate Elo rating change after a game.

    Args:
        rating: Current Elo rating
        actual_score: Actual game result (1 for win, 0 for loss)
        expected_score: Expected score based on pre-game ratings
        k_factor: K-factor for rating adjustment (default: 20)

    Returns:
        New Elo rating after the game
    """
    rating_change = k_factor * (actual_score - expected_score)
    return rating + rating_change


def margin_of_victory_multiplier(
    point_diff: int,
    winner_elo: float,
    loser_elo: float,
) -> float:
    """
    Calculate margin of victory multiplier for Elo adjustment.

    This gives more weight to blowout victories and less to close games.

    Args:
        point_diff: Absolute point differential
        winner_elo: Elo rating of the winning team
        loser_elo: Elo rating of the losing team

    Returns:
        Multiplier for Elo change
    """
    elo_diff = winner_elo - loser_elo

    # Base multiplier from point differential
    if point_diff <= 3:
        multiplier = 1.0
    elif point_diff <= 10:
        multiplier = 1.5
    else:
        multiplier = (point_diff + 3.0) ** 0.8 / 7.5

    # Adjust based on Elo difference (upset wins get larger adjustments)
    if elo_diff < 0:  # Underdog won
        multiplier *= 1.0 + abs(elo_diff) / 400.0

    return multiplier
