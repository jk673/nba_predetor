"""
Test suite for NBA predictor.
"""

import pytest


def test_import():
    """Test that main modules can be imported."""
    from src.statpal import StatPalClient
    from src.db import DatabaseRepository
    from src.elo import EloEngine
    from src.features import InjuryFeatureExtractor
    from src.models import ModelTrainer

    assert StatPalClient is not None
    assert DatabaseRepository is not None
    assert EloEngine is not None
    assert InjuryFeatureExtractor is not None
    assert ModelTrainer is not None
