"""
Tests for TeamIdMapper class.
"""

import pytest

from src.nba_api_client.team_mapper import (
    NBA_TO_PROJECT_ABBR,
    PROJECT_ABBR_TO_NBA,
    TeamIdMapper,
    get_team_mapper,
)


@pytest.fixture
def mapper():
    """Create TeamIdMapper instance."""
    return TeamIdMapper()


class TestTeamIdMapper:
    """Tests for TeamIdMapper."""

    def test_loads_30_teams(self, mapper):
        """Test that all 30 NBA teams are loaded."""
        teams = mapper.get_all_teams()
        assert len(teams) == 30

    def test_all_abbreviations_returns_30_teams(self, mapper):
        """Test that all_abbreviations returns 30 team abbreviations."""
        abbrs = mapper.all_abbreviations
        assert len(abbrs) == 30
        # All should be lowercase
        assert all(abbr == abbr.lower() for abbr in abbrs)

    def test_all_nba_ids_returns_30_ids(self, mapper):
        """Test that all_nba_ids returns 30 team IDs."""
        ids = mapper.all_nba_ids
        assert len(ids) == 30
        # All should be positive integers
        assert all(isinstance(id_, int) and id_ > 0 for id_ in ids)

    def test_abbr_to_nba_id_lowercase(self, mapper):
        """Test conversion from lowercase abbreviation to nba_api ID."""
        # Atlanta Hawks
        nba_id = mapper.abbr_to_nba_id("atl")
        assert nba_id == 1610612737

        # Los Angeles Lakers
        nba_id = mapper.abbr_to_nba_id("lal")
        assert nba_id == 1610612747

    def test_abbr_to_nba_id_uppercase(self, mapper):
        """Test conversion from uppercase abbreviation to nba_api ID."""
        nba_id = mapper.abbr_to_nba_id("ATL")
        assert nba_id == 1610612737

    def test_abbr_to_nba_id_statpal_variants(self, mapper):
        """Test StatPal-specific abbreviation variants."""
        # Brooklyn Nets (StatPal uses 'nj')
        nba_id = mapper.abbr_to_nba_id("nj")
        assert nba_id == mapper.abbr_to_nba_id("bkn")

        # Golden State Warriors (StatPal uses 'gs')
        nba_id = mapper.abbr_to_nba_id("gs")
        assert nba_id == mapper.abbr_to_nba_id("gsw")

        # New Orleans Pelicans (StatPal uses 'no')
        nba_id = mapper.abbr_to_nba_id("no")
        assert nba_id == mapper.abbr_to_nba_id("nop")

        # New York Knicks (StatPal uses 'ny')
        nba_id = mapper.abbr_to_nba_id("ny")
        assert nba_id == mapper.abbr_to_nba_id("nyk")

        # San Antonio Spurs (StatPal uses 'sa')
        nba_id = mapper.abbr_to_nba_id("sa")
        assert nba_id == mapper.abbr_to_nba_id("sas")

        # Washington Wizards (StatPal uses 'wsh')
        nba_id = mapper.abbr_to_nba_id("wsh")
        assert nba_id == mapper.abbr_to_nba_id("was")

    def test_abbr_to_nba_id_invalid(self, mapper):
        """Test that invalid abbreviation raises ValueError."""
        with pytest.raises(ValueError):
            mapper.abbr_to_nba_id("xxx")

        with pytest.raises(ValueError):
            mapper.abbr_to_nba_id("")

    def test_nba_id_to_abbr(self, mapper):
        """Test conversion from nba_api ID to project abbreviation."""
        # Atlanta Hawks
        abbr = mapper.nba_id_to_abbr(1610612737)
        assert abbr == "atl"

        # Los Angeles Lakers
        abbr = mapper.nba_id_to_abbr(1610612747)
        assert abbr == "lal"

    def test_nba_id_to_abbr_invalid(self, mapper):
        """Test that invalid nba_id raises ValueError."""
        with pytest.raises(ValueError):
            mapper.nba_id_to_abbr(999999999)

    def test_nba_id_to_nba_abbr(self, mapper):
        """Test conversion to uppercase NBA abbreviation."""
        abbr = mapper.nba_id_to_nba_abbr(1610612737)
        assert abbr == "ATL"

    def test_roundtrip_all_teams(self, mapper):
        """Test that abbr -> nba_id -> abbr roundtrip works for all teams."""
        for abbr in mapper.all_abbreviations:
            nba_id = mapper.abbr_to_nba_id(abbr)
            recovered_abbr = mapper.nba_id_to_abbr(nba_id)
            assert recovered_abbr == abbr, f"Roundtrip failed for {abbr}"

    def test_get_team_info(self, mapper):
        """Test getting full team info."""
        info = mapper.get_team_info("atl")

        assert info["id"] == 1610612737
        assert info["full_name"] == "Atlanta Hawks"
        assert info["abbreviation"] == "ATL"
        assert info["nickname"] == "Hawks"
        assert info["city"] == "Atlanta"

    def test_get_team_mapper_singleton(self):
        """Test that get_team_mapper returns cached instance."""
        mapper1 = get_team_mapper()
        mapper2 = get_team_mapper()
        assert mapper1 is mapper2


class TestProjectAbbrMappings:
    """Tests for the abbreviation mapping constants."""

    def test_project_abbr_covers_all_30_teams(self):
        """Test that NBA_TO_PROJECT_ABBR covers all 30 teams."""
        assert len(NBA_TO_PROJECT_ABBR) == 30

    def test_all_project_abbrs_lowercase(self):
        """Test that all project abbreviations are lowercase."""
        for nba, proj in NBA_TO_PROJECT_ABBR.items():
            assert proj == proj.lower(), f"{nba} -> {proj} should be lowercase"

    def test_all_nba_abbrs_uppercase(self):
        """Test that all NBA abbreviations are uppercase."""
        for nba, proj in NBA_TO_PROJECT_ABBR.items():
            assert nba == nba.upper(), f"{nba} should be uppercase"

    def test_statpal_variants_included(self):
        """Test that StatPal-specific variants are included."""
        assert "nj" in PROJECT_ABBR_TO_NBA  # Brooklyn Nets
        assert "gs" in PROJECT_ABBR_TO_NBA  # Golden State Warriors
        assert "no" in PROJECT_ABBR_TO_NBA  # New Orleans Pelicans
        assert "ny" in PROJECT_ABBR_TO_NBA  # New York Knicks
        assert "sa" in PROJECT_ABBR_TO_NBA  # San Antonio Spurs
        assert "wsh" in PROJECT_ABBR_TO_NBA  # Washington Wizards
        assert "utah" in PROJECT_ABBR_TO_NBA  # Utah Jazz


class TestSpecificTeamMappings:
    """Test specific team mappings to ensure correctness."""

    @pytest.fixture
    def mapper(self):
        return TeamIdMapper()

    @pytest.mark.parametrize(
        "abbr,expected_id,expected_name",
        [
            ("atl", 1610612737, "Atlanta Hawks"),
            ("bos", 1610612738, "Boston Celtics"),
            ("bkn", 1610612751, "Brooklyn Nets"),
            ("cha", 1610612766, "Charlotte Hornets"),
            ("chi", 1610612741, "Chicago Bulls"),
            ("cle", 1610612739, "Cleveland Cavaliers"),
            ("dal", 1610612742, "Dallas Mavericks"),
            ("den", 1610612743, "Denver Nuggets"),
            ("det", 1610612765, "Detroit Pistons"),
            ("gsw", 1610612744, "Golden State Warriors"),
            ("hou", 1610612745, "Houston Rockets"),
            ("ind", 1610612754, "Indiana Pacers"),
            ("lac", 1610612746, "Los Angeles Clippers"),
            ("lal", 1610612747, "Los Angeles Lakers"),
            ("mem", 1610612763, "Memphis Grizzlies"),
            ("mia", 1610612748, "Miami Heat"),
            ("mil", 1610612749, "Milwaukee Bucks"),
            ("min", 1610612750, "Minnesota Timberwolves"),
            ("nop", 1610612740, "New Orleans Pelicans"),
            ("nyk", 1610612752, "New York Knicks"),
            ("okc", 1610612760, "Oklahoma City Thunder"),
            ("orl", 1610612753, "Orlando Magic"),
            ("phi", 1610612755, "Philadelphia 76ers"),
            ("phx", 1610612756, "Phoenix Suns"),
            ("por", 1610612757, "Portland Trail Blazers"),
            ("sac", 1610612758, "Sacramento Kings"),
            ("sas", 1610612759, "San Antonio Spurs"),
            ("tor", 1610612761, "Toronto Raptors"),
            ("uta", 1610612762, "Utah Jazz"),
            ("was", 1610612764, "Washington Wizards"),
        ],
    )
    def test_team_mapping(self, mapper, abbr, expected_id, expected_name):
        """Test each team's abbreviation maps to correct ID and name."""
        nba_id = mapper.abbr_to_nba_id(abbr)
        assert nba_id == expected_id

        info = mapper.get_team_info(abbr)
        assert info["full_name"] == expected_name
