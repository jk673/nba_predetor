"""
Tests for Elo rating calculations.
"""

import pytest
from src.elo.calculator import (
    calculate_win_probability,
    calculate_elo_change,
    margin_of_victory_multiplier,
)


def test_calculate_win_probability():
    """Test win probability calculation."""
    # Equal teams with home advantage
    prob = calculate_win_probability(1500, 1500, home_advantage=100)
    assert 0.5 < prob < 0.7  # Home team should have advantage

    # Strong home team
    prob = calculate_win_probability(1700, 1500, home_advantage=100)
    assert prob > 0.7

    # Weak home team
    prob = calculate_win_probability(1300, 1500, home_advantage=100)
    assert prob < 0.5


def test_calculate_elo_change():
    """Test Elo rating change calculation."""
    # Win as expected
    new_rating = calculate_elo_change(1500, actual_score=1.0, expected_score=0.6, k_factor=20)
    assert new_rating > 1500
    assert new_rating < 1520

    # Loss when expected to win
    new_rating = calculate_elo_change(1500, actual_score=0.0, expected_score=0.6, k_factor=20)
    assert new_rating < 1500


def test_margin_of_victory_multiplier():
    """Test MOV multiplier calculation."""
    # Close game
    multiplier = margin_of_victory_multiplier(3, 1500, 1500)
    assert multiplier == 1.0

    # Blowout
    multiplier = margin_of_victory_multiplier(20, 1500, 1500)
    assert multiplier > 1.5
