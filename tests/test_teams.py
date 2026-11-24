"""
Tests for canonical team identity resolution.

Every ingestion path (rosters, injuries, schedule backfill, daily collection)
must resolve the same NBA team to the same single row in ``teams``.
"""

import pytest

from scripts.backfill_schedule import SeasonBackfiller
from scripts.collect_daily import DailyCollector
from src.db.repository import DatabaseRepository
from src.teams import NBA_TEAM_ABBREVIATIONS, TEAM_FULL_NAMES, resolve_team_abbr

# (StatPal abbr, common alias, full name) for the six teams that used to duplicate
ALIASED_TEAMS = [
    ("ny", "NYK", "New York Knicks"),
    ("wsh", "WAS", "Washington Wizards"),
    ("utah", "UTA", "Utah Jazz"),
    ("gs", "GSW", "Golden State Warriors"),
    ("no", "NOP", "New Orleans Pelicans"),
    ("sa", "SAS", "San Antonio Spurs"),
]


@pytest.fixture
def repo():
    """Create in-memory database for testing."""
    return DatabaseRepository(database_url="sqlite:///:memory:")


# ===== resolve_team_abbr =====


@pytest.mark.parametrize("abbr", NBA_TEAM_ABBREVIATIONS)
def test_resolve_canonical_abbr_is_identity(abbr):
    assert resolve_team_abbr(abbr) == abbr
    assert resolve_team_abbr(abbr.upper()) == abbr


@pytest.mark.parametrize("canonical,alias,name", ALIASED_TEAMS)
def test_resolve_alias_and_name_to_canonical(canonical, alias, name):
    assert resolve_team_abbr(alias) == canonical
    assert resolve_team_abbr(alias.lower()) == canonical
    assert resolve_team_abbr(name) == canonical


def test_resolve_every_full_name():
    for abbr, name in TEAM_FULL_NAMES.items():
        assert resolve_team_abbr(name) == abbr
        assert resolve_team_abbr(f"  {name.upper()} ") == abbr


def test_resolve_name_variants():
    assert resolve_team_abbr("LA Clippers") == "lac"
    assert resolve_team_abbr("nj") == "bkn"


@pytest.mark.parametrize("value", [None, "", "   ", "2712", "Team LeBron", "new"])
def test_resolve_unknown_returns_none(value):
    assert resolve_team_abbr(value) is None


@pytest.mark.parametrize("old_abbr,current", [("SEA", "okc"), ("VAN", "mem"), ("NJ", "bkn")])
def test_resolve_relocated_franchise_to_current_team(old_abbr, current):
    """Historical ESPN labels map to the franchise's current row."""
    assert resolve_team_abbr(old_abbr) == current


# ===== DatabaseRepository.get_or_create_team =====


@pytest.mark.parametrize("canonical,alias,name", ALIASED_TEAMS)
def test_get_or_create_team_same_row_for_all_identifiers(repo, canonical, alias, name):
    by_abbr = repo.get_or_create_team(abbr=canonical)
    by_alias = repo.get_or_create_team(abbr=alias)
    by_name = repo.get_or_create_team(name=name, api_id="2712")

    assert by_abbr.id == by_alias.id == by_name.id
    assert len(repo.get_all_teams()) == 1
    assert by_abbr.team_id == canonical
    assert by_abbr.abbreviation == canonical.upper()
    assert by_abbr.name == name


def test_get_or_create_team_reuses_legacy_row_stored_under_alias(repo):
    """A row created by older code (abbreviation 'NYK') must be reused, not duplicated."""
    legacy = repo.upsert_team({"team_id": "2", "name": "New York Knicks", "abbreviation": "NYK"})

    assert repo.get_or_create_team(abbr="ny").id == legacy.id
    assert repo.get_or_create_team(name="New York Knicks").id == legacy.id
    assert len(repo.get_all_teams()) == 1


def test_get_or_create_team_unknown_team_keeps_distinct_rows(repo):
    """Non-NBA opponents must not collapse onto a shared 3-letter prefix."""
    a = repo.get_or_create_team(name="Team LeBron", api_id="9001")
    b = repo.get_or_create_team(name="Team Giannis")
    again = repo.get_or_create_team(name="Team LeBron", api_id="9001")

    assert a.id != b.id
    assert a.id == again.id
    assert a.team_id == "9001"
    assert b.team_id == "team-giannis"


def test_get_or_create_team_requires_identifier(repo):
    with pytest.raises(ValueError):
        repo.get_or_create_team()


# ===== Ingestion paths converge on one row =====


def test_all_ingestion_paths_share_one_team_row(repo):
    """Roster, injury, backfill and daily collection must agree on the Knicks row."""
    player, _ = repo.upsert_player_roster(
        {"player_id": "101", "name": "Test Player"}, team_abbr="ny", season=2025
    )
    repo.upsert_injury({"player_id": 101, "team_abbr": "ny", "player_name": "Test Player"})

    backfiller = SeasonBackfiller.__new__(SeasonBackfiller)
    backfiller.repo = repo
    backfiller._team_cache = {}
    backfill_pk = backfiller._ensure_team_exists("New York Knicks", "2712")

    collector = DailyCollector.__new__(DailyCollector)
    collector.repo = repo
    daily_pk = collector._ensure_team_exists("New York Knicks", "2712")
    daily_pk_no_id = collector._ensure_team_exists("New York Knicks")

    teams = repo.get_all_teams()
    assert len(teams) == 1
    assert player.team_id == backfill_pk == daily_pk == daily_pk_no_id == teams[0].id


def test_daily_collection_does_not_merge_teams_sharing_a_name_prefix(repo):
    """'New York Knicks' and 'New Orleans Pelicans' used to share team_id 'new'."""
    collector = DailyCollector.__new__(DailyCollector)
    collector.repo = repo

    knicks = collector._ensure_team_exists("New York Knicks")
    pelicans = collector._ensure_team_exists("New Orleans Pelicans")
    lakers = collector._ensure_team_exists("Los Angeles Lakers")
    clippers = collector._ensure_team_exists("Los Angeles Clippers")

    assert len({knicks, pelicans, lakers, clippers}) == 4
