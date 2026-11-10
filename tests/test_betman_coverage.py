"""
Tests for the Proto coverage report: how many games have odds and whether
Betman's settled results agree with the stored scores.
"""

import json
from datetime import UTC, date, datetime

import pytest

from scripts import proto_coverage
from src.betman.coverage import season_coverage, unmatched_lines
from src.db.repository import DatabaseRepository

TIPOFF = datetime(2025, 11, 26, 22, 0, tzinfo=UTC).replace(tzinfo=None)


@pytest.fixture
def repo(tmp_path):
    return DatabaseRepository(f"sqlite:///{tmp_path}/coverage.db")


def add_game(repo, game_id, home, away, home_score, away_score, status="Finished", season=2025):
    return repo.upsert_game(
        {
            "game_id": game_id,
            "date": date(2025, 11, 26),
            "season": season,
            "home_team_id": repo.get_or_create_team(abbr=home).id,
            "away_team_id": repo.get_or_create_team(abbr=away).id,
            "home_score": home_score,
            "away_score": away_score,
            "status": status,
        }
    )


def add_line(
    repo, match_seq, game_id, home, away, home_odds, away_odds, result, gm_ts=250140, single=False
):
    return repo.upsert_proto_line(
        {
            "gm_ts": gm_ts,
            "match_seq": match_seq,
            "game_id": game_id,
            "tipoff_utc": TIPOFF,
            "sale_end_utc": TIPOFF,
            "home_team_id": repo.get_or_create_team(abbr=home).id,
            "away_team_id": repo.get_or_create_team(abbr=away).id,
            "home_odds": home_odds,
            "away_odds": away_odds,
            "single_allowed": single,
            "result": result,
        }
    )


def one(rows, season):
    matches = [row for row in rows if row.season == season]
    assert len(matches) == 1
    return matches[0]


def test_season_coverage_counts_and_overround(repo):
    add_game(repo, 1, "bos", "det", 117, 114)
    add_game(repo, 2, "cha", "ny", 101, 129)
    add_game(repo, 3, "mia", "mil", 106, 103)
    add_line(repo, 120, 1, "bos", "det", 1.84, 1.65, "home")
    add_line(repo, 124, 2, "cha", "ny", 2.92, 1.24, "away", single=True)

    c = one(season_coverage(repo), season=2025)

    assert (c.games, c.lines, c.games_with_line, c.single_allowed) == (3, 2, 2, 1)
    assert c.mean_overround == pytest.approx((1 / 1.84 + 1 / 1.65 + 1 / 2.92 + 1 / 1.24) / 2)
    assert (c.result_mismatches, c.overtime_games, c.overtime_mismatches) == (0, 0, 0)


def test_result_mismatch_is_counted(repo):
    add_game(repo, 1, "bos", "det", 100, 110)
    add_line(repo, 120, 1, "bos", "det", 1.84, 1.65, "home")

    assert one(season_coverage(repo), 2025).result_mismatches == 1


def test_void_and_unsettled_lines_are_not_mismatches(repo):
    add_game(repo, 1, "bos", "det", 100, 110)
    add_line(repo, 120, 1, "bos", "det", 1.84, 1.65, "void")
    add_line(repo, 121, 1, "bos", "det", 1.84, 1.65, None, gm_ts=250141)

    assert one(season_coverage(repo), 2025).result_mismatches == 0


def test_overtime_game_agreement(repo):
    add_game(repo, 1, "bos", "det", 120, 118, status="After Over Time")
    add_game(repo, 2, "cha", "ny", 111, 113, status="After Over Time")
    add_line(repo, 120, 1, "bos", "det", 1.84, 1.65, "home")
    add_line(repo, 124, 2, "cha", "ny", 2.92, 1.24, "home")  # disagrees with the score

    c = one(season_coverage(repo), 2025)

    assert (c.overtime_games, c.overtime_mismatches, c.result_mismatches) == (2, 1, 1)


def test_two_lines_for_one_game_count_one_game(repo):
    add_game(repo, 1, "bos", "det", 117, 114)
    add_line(repo, 120, 1, "bos", "det", 1.84, 1.65, "home", gm_ts=250140)
    add_line(repo, 7, 1, "bos", "det", 1.80, 1.70, "home", gm_ts=250141)

    c = one(season_coverage(repo), 2025)

    assert (c.lines, c.games_with_line) == (2, 1)


def test_unfinished_games_are_not_counted(repo):
    add_game(repo, 1, "bos", "det", None, None, status="Scheduled")
    add_game(repo, 2, "cha", "ny", 101, 129)

    assert one(season_coverage(repo), 2025).games == 1


def test_seasons_are_reported_separately_in_order(repo):
    add_game(repo, 1, "bos", "det", 117, 114, season=2024)
    add_game(repo, 2, "cha", "ny", 101, 129, season=2025)
    add_line(repo, 124, 2, "cha", "ny", 2.92, 1.24, "away")

    rows = season_coverage(repo)

    assert [row.season for row in rows] == [2024, 2025]
    assert (rows[0].lines, rows[0].mean_overround) == (0, None)
    assert rows[1].lines == 1


def test_unmatched_lines_lists_lines_without_game(repo):
    add_game(repo, 1, "bos", "det", 117, 114)
    add_line(repo, 120, 1, "bos", "det", 1.84, 1.65, "home")
    add_line(repo, 124, None, "cha", "ny", 2.92, 1.24, "away")

    assert [line.match_seq for line in unmatched_lines(repo)] == [124]


def test_script_prints_table_and_writes_json(repo, tmp_path, monkeypatch, capsys):
    add_game(repo, 1, "bos", "det", 117, 114)
    add_line(repo, 120, 1, "bos", "det", 1.84, 1.65, "home")
    add_line(repo, 124, None, "cha", "ny", 2.92, 1.24, "away")
    monkeypatch.setattr(proto_coverage, "DatabaseRepository", lambda: repo)

    assert proto_coverage.main(["--runs-dir", str(tmp_path / "runs")]) == 0

    out = capsys.readouterr().out
    assert "2025" in out and "Lines not linked to a game: 1" in out
    (report,) = (tmp_path / "runs").glob("*_proto_coverage/coverage.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["unmatched_lines"] == 1
    assert data["seasons"][0]["season"] == 2025
    assert data["seasons"][0]["games_with_line"] == 1
