"""
Coverage report for stored Proto odds.

Answers, per season: how many completed games have Proto win/loss odds, how
large Betman's margin is, and whether Betman's settled result agrees with the
stored score, including for overtime games. Disagreements are reported, never
corrected.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from src.db.repository import DatabaseRepository
from src.db.schema import GameRecord, ProtoLineRecord

COMPLETED_STATUSES: frozenset[str] = frozenset({"Finished", "After Over Time"})
OVERTIME_STATUS = "After Over Time"


@dataclass(frozen=True)
class SeasonCoverage:
    """Proto odds coverage of one season (season is the start year, as in games.season)."""

    season: int
    games: int  # completed games
    lines: int  # Proto lines linked to a completed game, void ones included
    games_with_line: int  # completed games with a line that is not void
    single_allowed: int  # non-void lines that could be bought on their own
    mean_overround: float | None  # mean of 1/home_odds + 1/away_odds; None without lines
    result_mismatches: int  # lines whose home/away result differs from the score
    overtime_games: int  # games with a line that went to overtime
    overtime_mismatches: int  # mismatching lines among those
    score_mismatches: int = 0  # lines whose own score differs from the game's: a wrong link
    void_lines: int = 0
    unsettled_lines: int = 0  # lines still without a result although the game is finished


def _score_winner(game: GameRecord) -> str | None:
    if game.home_score is None or game.away_score is None or game.home_score == game.away_score:
        return None
    return "home" if game.home_score > game.away_score else "away"


def season_coverage(repo: DatabaseRepository) -> list[SeasonCoverage]:
    """Coverage of every season that has completed games, oldest first."""
    with repo.get_session() as session:
        games = session.query(GameRecord).filter(GameRecord.status.in_(COMPLETED_STATUSES)).all()
        lines = session.query(ProtoLineRecord).filter(ProtoLineRecord.game_id.isnot(None)).all()

    # games.game_id is text in databases built by the migrations but proto_lines.game_id
    # is an integer, so both sides are compared as integers.
    games_by_id = {int(game.game_id): game for game in games}
    games_per_season: dict[int, int] = defaultdict(int)
    for game in games:
        games_per_season[game.season] += 1

    lines_per_season: dict[int, list[tuple[ProtoLineRecord, GameRecord]]] = defaultdict(list)
    for line in lines:
        game = games_by_id.get(int(line.game_id))
        if game is not None:
            lines_per_season[game.season].append((line, game))

    report = []
    for season in sorted(games_per_season):
        all_pairs = lines_per_season.get(season, [])
        pairs = [(line, game) for line, game in all_pairs if line.result != "void"]
        score_mismatched = [
            line
            for line, game in pairs
            if line.home_score is not None
            and line.away_score is not None
            and game.home_score is not None
            and (line.home_score, line.away_score) != (game.home_score, game.away_score)
        ]
        mismatched = [
            (line, game)
            for line, game in pairs
            if line.result in ("home", "away")
            and _score_winner(game) is not None
            and line.result != _score_winner(game)
        ]
        overround = [1 / line.home_odds + 1 / line.away_odds for line, _ in pairs]
        report.append(
            SeasonCoverage(
                season=season,
                games=games_per_season[season],
                lines=len(all_pairs),
                games_with_line=len({game.game_id for _, game in pairs}),
                single_allowed=sum(1 for line, _ in pairs if line.single_allowed),
                mean_overround=sum(overround) / len(overround) if overround else None,
                result_mismatches=len(mismatched),
                overtime_games=len(
                    {game.game_id for _, game in pairs if game.status == OVERTIME_STATUS}
                ),
                overtime_mismatches=sum(
                    1 for _, game in mismatched if game.status == OVERTIME_STATUS
                ),
                score_mismatches=len(score_mismatched),
                void_lines=len(all_pairs) - len(pairs),
                unsettled_lines=sum(1 for line, _ in pairs if line.result is None),
            )
        )
    return report


def unmatched_lines(repo: DatabaseRepository) -> list[ProtoLineRecord]:
    """Proto lines that are not linked to any stored game."""
    with repo.get_session() as session:
        return (
            session.query(ProtoLineRecord)
            .filter(ProtoLineRecord.game_id.is_(None))
            .order_by(ProtoLineRecord.gm_ts, ProtoLineRecord.match_seq)
            .all()
        )
