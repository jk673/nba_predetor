"""Tests for deterministic hashing utilities."""

import pytest

from src.utils.hashing import (
    generate_deterministic_id,
    generate_game_id,
    generate_team_id,
)


class TestGenerateDeterministicId:
    """Tests for generate_deterministic_id function."""

    def test_same_input_same_output(self):
        """Same input should always produce the same output."""
        value = "2025-01-15_Lakers_Celtics"
        result1 = generate_deterministic_id(value)
        result2 = generate_deterministic_id(value)
        assert result1 == result2

    def test_different_inputs_different_outputs(self):
        """Different inputs should produce different outputs (with high probability)."""
        result1 = generate_deterministic_id("game_a")
        result2 = generate_deterministic_id("game_b")
        assert result1 != result2

    def test_respects_max_value(self):
        """Result should be less than max_value."""
        for i in range(100):
            result = generate_deterministic_id(f"test_{i}", max_value=1000)
            assert 0 <= result < 1000

    def test_default_max_value(self):
        """Default max_value should be 10_000_000."""
        result = generate_deterministic_id("test")
        assert 0 <= result < 10_000_000

    def test_empty_string(self):
        """Empty string should produce a valid result."""
        result = generate_deterministic_id("")
        assert isinstance(result, int)
        assert 0 <= result < 10_000_000

    def test_unicode_handling(self):
        """Unicode strings should be handled correctly."""
        result = generate_deterministic_id("한글 테스트")
        assert isinstance(result, int)
        assert 0 <= result < 10_000_000

    def test_deterministic_across_calls(self):
        """Results should be deterministic across multiple function calls."""
        # This tests the core requirement: unlike hash(), this should be stable
        test_cases = [
            "Lakers vs Celtics",
            "2025-01-15",
            "match_12345",
            "",
            "a" * 1000,  # Long string
        ]
        for value in test_cases:
            results = [generate_deterministic_id(value) for _ in range(10)]
            assert all(r == results[0] for r in results), f"Results not deterministic for '{value}'"


class TestGenerateGameId:
    """Tests for generate_game_id function."""

    def test_numeric_match_id_returned_directly(self):
        """Numeric match_id should be converted to int directly."""
        result = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
            match_id="12345",
        )
        assert result == 12345

    def test_integer_match_id_returned_directly(self):
        """Integer match_id should be returned as-is."""
        result = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
            match_id=67890,
        )
        assert result == 67890

    def test_non_numeric_match_id_hashed(self):
        """Non-numeric match_id should be hashed deterministically."""
        result1 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
            match_id="abc123xyz",
        )
        result2 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
            match_id="abc123xyz",
        )
        assert result1 == result2
        assert isinstance(result1, int)

    def test_no_match_id_generates_from_date_teams(self):
        """Without match_id, should generate from date+teams combination."""
        result1 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
            match_id=None,
        )
        result2 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
        )
        assert result1 == result2
        assert isinstance(result1, int)

    def test_different_dates_different_ids(self):
        """Different dates should produce different IDs."""
        result1 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
        )
        result2 = generate_game_id(
            date_str="2025-01-16",
            home_team="Lakers",
            away_team="Celtics",
        )
        assert result1 != result2

    def test_different_teams_different_ids(self):
        """Different teams should produce different IDs."""
        result1 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
        )
        result2 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Warriors",
        )
        assert result1 != result2

    def test_home_away_order_matters(self):
        """Swapping home and away teams should produce different IDs."""
        result1 = generate_game_id(
            date_str="2025-01-15",
            home_team="Lakers",
            away_team="Celtics",
        )
        result2 = generate_game_id(
            date_str="2025-01-15",
            home_team="Celtics",
            away_team="Lakers",
        )
        assert result1 != result2


class TestGenerateTeamId:
    """Tests for generate_team_id function."""

    def test_string_normalized_to_lowercase(self):
        """String team IDs should be normalized to lowercase."""
        assert generate_team_id("LAL") == "lal"
        assert generate_team_id("Lakers") == "lakers"

    def test_numeric_string_converted(self):
        """Numeric strings should be converted to string."""
        assert generate_team_id("12345") == "12345"

    def test_integer_converted_to_string(self):
        """Integer IDs should be converted to string."""
        assert generate_team_id(12345) == "12345"

    def test_whitespace_stripped(self):
        """Whitespace should be stripped."""
        assert generate_team_id("  lal  ") == "lal"
        assert generate_team_id("\tBOS\n") == "bos"

    def test_none_raises_error(self):
        """None should raise ValueError."""
        with pytest.raises(ValueError, match="cannot be None"):
            generate_team_id(None)

    def test_empty_string_returns_empty(self):
        """Empty string should return empty string (after strip)."""
        assert generate_team_id("") == ""
        assert generate_team_id("   ") == ""


class TestDeterministicBehavior:
    """Integration tests to verify deterministic behavior across scenarios."""

    def test_game_id_stable_for_same_game(self):
        """The same game should always get the same ID."""
        # Simulate what would happen in production
        game_info = {
            "date": "2025-01-15",
            "home": "Los Angeles Lakers",
            "away": "Boston Celtics",
            "api_id": None,  # No API ID provided
        }

        ids = []
        for _ in range(5):
            game_id = generate_game_id(
                date_str=game_info["date"],
                home_team=game_info["home"],
                away_team=game_info["away"],
                match_id=game_info["api_id"],
            )
            ids.append(game_id)

        # All IDs should be identical
        assert len(set(ids)) == 1, "Game IDs should be deterministic"

    def test_collision_resistance(self):
        """Different games should have different IDs with high probability."""
        games = [
            ("2025-01-15", "Lakers", "Celtics"),
            ("2025-01-15", "Lakers", "Warriors"),
            ("2025-01-15", "Celtics", "Lakers"),
            ("2025-01-16", "Lakers", "Celtics"),
            ("2025-01-15", "Heat", "Knicks"),
        ]

        ids = [generate_game_id(date_str=d, home_team=h, away_team=a) for d, h, a in games]

        # All IDs should be unique
        assert len(set(ids)) == len(games), "Different games should have different IDs"
