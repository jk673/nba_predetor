"""
Tests for the profit validation script: seasons used, hold-out handling and output files.
"""

import csv
import json
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from scripts import eval_profit
from src.db.repository import DatabaseRepository


@pytest.fixture
def repo(tmp_path):
    return DatabaseRepository(f"sqlite:///{tmp_path}/profit.db")


def add_game_with_line(repo, game_id, day, season, home="bos", away="det", home_odds=3.0):
    """A finished home win with a single-purchase line opened three days before."""
    home_id = repo.get_or_create_team(abbr=home).id
    away_id = repo.get_or_create_team(abbr=away).id
    repo.upsert_game(
        {
            "game_id": game_id,
            "date": day,
            "season": season,
            "home_team_id": home_id,
            "away_team_id": away_id,
            "home_score": 110,
            "away_score": 100,
            "status": "Finished",
        }
    )
    tipoff = datetime(day.year, day.month, day.day) + timedelta(days=1)  # 09:00 KST next day
    record = repo.upsert_proto_line(
        {
            "gm_ts": game_id,
            "match_seq": 1,
            "game_id": game_id,
            "tipoff_utc": tipoff,
            "sale_end_utc": tipoff - timedelta(minutes=10),
            "home_team_id": home_id,
            "away_team_id": away_id,
            "home_odds": home_odds,
            "away_odds": 1.3,
            "single_allowed": True,
            "result": "home",
        }
    )
    repo.add_proto_snapshot(record.id, tipoff - timedelta(days=3), home_odds, 1.3, "opening")


def run(repo, tmp_path, *args):
    code = eval_profit.main(["--runs-dir", str(tmp_path / "runs"), *args], repo=repo)
    reports = sorted((tmp_path / "runs").glob("*_profit_elo_v1/report.json"))
    report = json.loads(reports[-1].read_text(encoding="utf-8")) if reports else None
    return code, report


def test_snapshots_by_line_groups_history_oldest_first(repo):
    add_game_with_line(repo, 1, date(2023, 11, 15), 2023)
    (line,) = repo.get_proto_lines()
    repo.add_proto_snapshot(line.id, datetime(2023, 11, 15, 11, 30), 2.8, 1.35, "change_notice")

    history = repo.get_proto_snapshots_by_line()

    assert [s.home_odds for s in history[line.id]] == [3.0, 2.8]


def test_report_counts_slips_and_money(repo, tmp_path, capsys):
    add_game_with_line(repo, 1, date(2023, 11, 15), 2023)  # Wed game, bought Wed 20:00 KST

    code, report = run(repo, tmp_path)

    assert code == 0
    single = report["summary"]["single"]["overall"]
    assert (single["slips"], single["staked"], single["returned"]) == (1, 10_000, 30_000.0)
    assert report["seasons"] == [2023]
    assert report["threshold"] == 1.05 and report["odds_mode"] == "evening"
    assert report["holdout_included"] is False
    assert "single" in capsys.readouterr().out


def test_holdout_seasons_are_left_out_unless_final(repo, tmp_path):
    add_game_with_line(repo, 1, date(2023, 11, 15), 2023)
    add_game_with_line(repo, 2, date(2024, 11, 13), 2024)
    add_game_with_line(repo, 3, date(2025, 11, 12), 2025)
    add_game_with_line(repo, 4, date(2026, 11, 4), 2026)  # the season after the hold-out

    _, tuning = run(repo, tmp_path)
    _, final = run(repo, tmp_path, "--final")

    assert tuning["seasons"] == [2023]
    assert tuning["summary"]["single"]["overall"]["slips"] == 1
    assert final["seasons"] == [2023, 2024, 2025, 2026] and final["holdout_included"] is True
    assert final["summary"]["single"]["overall"]["slips"] == 4
    assert eval_profit.HOLDOUT_SEASONS == (2024, 2025)


def test_asking_for_a_holdout_season_without_final_is_rejected(repo, tmp_path):
    add_game_with_line(repo, 2, date(2024, 11, 13), 2024)

    with pytest.raises(SystemExit):
        run(repo, tmp_path, "--seasons", "2024")


def test_threshold_and_closing_odds_options(repo, tmp_path):
    add_game_with_line(repo, 1, date(2023, 11, 15), 2023)

    _, strict = run(repo, tmp_path, "--threshold", "5.0", "--odds", "closing")

    assert strict["summary"]["single"]["overall"]["slips"] == 0
    assert strict["odds_mode"] == "closing"


def test_bets_csv_lists_each_slip(repo, tmp_path):
    add_game_with_line(repo, 1, date(2023, 11, 15), 2023)

    run(repo, tmp_path)

    (path,) = (tmp_path / "runs").glob("*_profit_elo_v1/bets.csv")
    with path.open(encoding="utf-8") as f:
        (row,) = list(csv.DictReader(f))
    assert (row["kind"], row["season"], row["payout"]) == ("single", "2023", "30000.0")
    assert row["legs"] == "1:home@3.0"


def test_without_lines_returns_1(repo, tmp_path, capsys):
    code, report = run(repo, tmp_path)

    assert code == 1 and report is None
    assert "backfill_proto" in capsys.readouterr().out


def test_skipped_lines_are_reported(repo, tmp_path):
    add_game_with_line(repo, 1, date(2023, 11, 15), 2023)
    repo.upsert_proto_line(
        {
            "gm_ts": 99,
            "match_seq": 1,
            "game_id": None,
            "tipoff_utc": datetime(2023, 11, 16),
            "sale_end_utc": datetime(2023, 11, 16),
            "home_team_id": repo.get_or_create_team(abbr="bos").id,
            "away_team_id": repo.get_or_create_team(abbr="det").id,
            "home_odds": 2.0,
            "away_odds": 1.7,
            "single_allowed": False,
            "result": "home",
        }
    )

    _, report = run(repo, tmp_path)

    assert report["skipped"] == {"unlinked": 1}
    assert report["candidates"] == 1


GAMES_TABLE_AS_MIGRATED = """
CREATE TABLE games (
    id INTEGER NOT NULL,
    game_id VARCHAR NOT NULL,
    date DATE NOT NULL,
    season INTEGER NOT NULL,
    home_team_id INTEGER NOT NULL,
    away_team_id INTEGER NOT NULL,
    home_score INTEGER,
    away_score INTEGER,
    status VARCHAR,
    venue VARCHAR,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE (game_id)
)
"""


@pytest.fixture
def text_id_repo(tmp_path):
    """A database whose games.game_id is text, as in databases built by the migrations.

    The live database is like this: game ids come back as str from ``games``
    but as int from ``proto_lines``.
    """
    path = tmp_path / "text_ids.db"
    with sqlite3.connect(path) as connection:
        connection.execute(GAMES_TABLE_AS_MIGRATED)
    return DatabaseRepository(f"sqlite:///{path}")


def test_lines_get_probabilities_when_game_ids_are_stored_as_text(text_id_repo, tmp_path):
    add_game_with_line(text_id_repo, 401810317, date(2023, 11, 15), 2023)

    _, report = run(text_id_repo, tmp_path)

    assert report["skipped"] == {}
    assert report["summary"]["single"]["overall"]["slips"] == 1
