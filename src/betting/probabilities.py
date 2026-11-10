"""
Win probabilities for Proto lines as of the moment each line would be bought.

A line is bought on a weekday evening in Korea, which can be days before the
game (Friday evening for a Sunday game). The probability must not know results
from after that moment, so ratings are rebuilt from games dated before the
purchase moment's US Eastern date: those games had all finished by then.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from ..db.repository import DatabaseRepository
from ..elo.engine import EloEngine
from .odds import purchase_moment

GAME_DATE_TZ = ZoneInfo("America/New_York")  # games.date is the US Eastern tip-off date


def results_known_before(moment_utc: datetime) -> date:
    """Games dated before this day had finished by ``moment_utc`` (naive UTC)."""
    return moment_utc.replace(tzinfo=UTC).astimezone(GAME_DATE_TZ).date()


def elo_home_probs(
    repo: DatabaseRepository, engine: EloEngine, lines: Iterable[Any], seasons: Iterable[int]
) -> tuple[dict[int, float], dict[int, int]]:
    """
    Elo home win probability of each line at its purchase moment.

    Args:
        repo: Database repository holding the games
        engine: Elo engine; its parameters define the model
        lines: ProtoLineRecord-like objects
        seasons: Seasons (start year) to price; lines of other seasons are left out

    Returns:
        (home probability per line id, season per game id). Game ids are ints.
    """
    games = {}
    for season in seasons:
        for game in repo.get_season_games(season, date.max):
            games[int(game.game_id)] = game  # text in migrated databases

    groups: dict[tuple[int, date], list[tuple[Any, Any]]] = defaultdict(list)
    for line in lines:
        game = games.get(int(line.game_id)) if line.game_id is not None else None
        if game is None:
            continue
        cutoff = results_known_before(purchase_moment(line.sale_end_utc, line.tipoff_utc))
        groups[(game.season, cutoff)].append((line, game))

    probs: dict[int, float] = {}
    season_by_game: dict[int, int] = {}
    for (season, cutoff), members in sorted(groups.items()):
        engine.replay_before(season, cutoff)
        for line, game in members:
            probs[line.id] = engine.calculate_p0(game.home_team_id, game.away_team_id, season)[0]
            season_by_game[int(game.game_id)] = season
    return probs, season_by_game
