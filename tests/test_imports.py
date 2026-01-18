"""
Test suite for NBA predictor.
"""


def test_import():
    """Test that main modules can be imported."""
    from src.db import DatabaseRepository
    from src.elo import EloEngine
    from src.features import InjuryFeatureExtractor
    from src.statpal import StatPalClient

    assert StatPalClient is not None
    assert DatabaseRepository is not None
    assert EloEngine is not None
    assert InjuryFeatureExtractor is not None
