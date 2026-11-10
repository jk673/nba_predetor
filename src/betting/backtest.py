"""
Profit backtest: what flat-stake Proto slips chosen by our win probabilities
would have returned. The rules are fixed in docs/PRD.md section 5 C and
docs/evaluation/profit_validation.md.

Pure functions over stored lines; reading the database is the caller's job.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from math import prod
from typing import Any

import numpy as np

from .odds import odds_at, purchase_moment

STAKE = 10_000  # won per slip
DEFAULT_THRESHOLD = 1.05  # minimum probability x odds for a line to be bet
KINDS = ("single", "combo2", "combo3")
COMBO_SIZES = {"combo2": 2, "combo3": 3}
ODDS_MODES = ("evening", "closing")
EV_TOLERANCE = 1e-9  # 0.7 x 1.5 is 1.0499999999999998 in floating point


@dataclass(frozen=True)
class Candidate:
    """One line priced at its purchase moment, on the side we would take."""

    line_id: int
    gm_ts: int
    match_seq: int
    game_id: int
    season: int
    moment: datetime
    side: str  # "home" | "away"
    prob: float  # our probability that this side wins
    odds: float
    ev: float  # prob x odds: expected return per won staked
    single_allowed: bool
    outcome: str  # "win" | "lose" | "void"


@dataclass(frozen=True)
class Slip:
    """One purchased slip and what it paid."""

    kind: str  # "single" | "combo2" | "combo3"
    season: int
    gm_ts: int
    moment: datetime
    legs: tuple[Candidate, ...]
    stake: int
    payout: float


def _outcome(result: str, side: str) -> str:
    if result == "void":
        return "void"
    return "win" if result == side else "lose"


def _history_ends_at_final_odds(line: Any, history: Sequence[Any]) -> bool:
    """
    Whether Betman's announced history of a line leads to its final odds.

    If the last announced odds differ from the line's final odds, a change is
    missing and the odds at earlier moments cannot be trusted. Our own polls
    are observations, not announcements, and are left out of the check.
    """
    announced = [s for s in history if getattr(s, "source", None) != "poll"]
    if not announced:
        return True
    last = max(announced, key=lambda s: s.observed_at)
    return (round(last.home_odds, 2), round(last.away_odds, 2)) == (
        round(line.home_odds, 2),
        round(line.away_odds, 2),
    )


def build_candidates(
    lines: Iterable[Any],
    snapshots_by_line: Mapping[int, Sequence[Any]],
    home_probs: Mapping[int, float],
    season_by_game: Mapping[int, int],
    odds_mode: str = "evening",
) -> tuple[list[Candidate], Counter]:
    """
    Turn stored Proto lines into bet candidates.

    Args:
        lines: ProtoLineRecord-like objects
        snapshots_by_line: Odds history per line id
        home_probs: Our home win probability per line id, as of the line's
            purchase moment (see src.betting.probabilities)
        season_by_game: Season per game id
        odds_mode: "evening" prices a line at its purchase moment (see
            src.betting.odds); "closing" uses its last known odds, for reference

    Returns:
        Candidates ordered by purchase moment, and the number of lines left
        out by reason: unlinked, no_probability, unsettled, untrusted_odds,
        not_on_sale, duplicate_game.
    """
    if odds_mode not in ODDS_MODES:
        raise ValueError(f"odds_mode must be one of {ODDS_MODES}")
    skipped: Counter = Counter()
    by_game: dict[int, Candidate] = {}
    for line in sorted(lines, key=lambda ln: (ln.gm_ts, ln.match_seq)):
        if line.game_id is None:
            skipped["unlinked"] += 1
            continue
        if line.id not in home_probs or line.game_id not in season_by_game:
            skipped["no_probability"] += 1
            continue
        if line.result is None:
            skipped["unsettled"] += 1
            continue
        history = snapshots_by_line.get(line.id, ())
        if not _history_ends_at_final_odds(line, history):
            skipped["untrusted_odds"] += 1
            continue
        moment = purchase_moment(line.sale_end_utc, line.tipoff_utc)
        priced = odds_at(history, moment)
        if priced is None:
            skipped["not_on_sale"] += 1
            continue
        if odds_mode == "closing":
            priced = (line.home_odds, line.away_odds)
        home_prob = home_probs[line.id]
        sides = [("home", home_prob, priced[0]), ("away", 1 - home_prob, priced[1])]
        side, prob, odds = max(sides, key=lambda s: s[1] * s[2])
        if line.game_id in by_game:  # lines are in round order: the later round wins
            skipped["duplicate_game"] += 1
        by_game[line.game_id] = Candidate(
            line_id=line.id,
            gm_ts=line.gm_ts,
            match_seq=line.match_seq,
            game_id=line.game_id,
            season=season_by_game[line.game_id],
            moment=moment,
            side=side,
            prob=prob,
            odds=odds,
            ev=prob * odds,
            single_allowed=bool(line.single_allowed),
            outcome=_outcome(line.result, side),
        )
    candidates = sorted(by_game.values(), key=lambda c: (c.moment, c.gm_ts, c.match_seq))
    return candidates, skipped


def _payout(legs: Sequence[Candidate], stake: int) -> float:
    """A slip pays stake x the product of its odds; a void leg counts as odds 1.0."""
    if any(leg.outcome == "lose" for leg in legs):
        return 0.0
    return stake * prod(leg.odds if leg.outcome == "win" else 1.0 for leg in legs)


def _slip(kind: str, legs: Sequence[Candidate], stake: int) -> Slip:
    first = legs[0]
    return Slip(
        kind, first.season, first.gm_ts, first.moment, tuple(legs), stake, _payout(legs, stake)
    )


def select_slips(
    candidates: Iterable[Candidate], threshold: float = DEFAULT_THRESHOLD, stake: int = STAKE
) -> list[Slip]:
    """
    Build the slips bought from the candidates.

    Candidates are grouped by round and purchase moment (one evening's screen).
    In each group the targets are the candidates with ev >= threshold:
    - single: one slip per target that allows single purchase
    - combo2 / combo3: one slip of the 2 / 3 targets with the highest ev;
      none when the group has fewer targets
    """
    groups: dict[tuple[int, datetime], list[Candidate]] = defaultdict(list)
    for candidate in candidates:
        if candidate.ev >= threshold - EV_TOLERANCE:
            groups[(candidate.gm_ts, candidate.moment)].append(candidate)

    slips: list[Slip] = []
    for _, targets in sorted(groups.items(), key=lambda g: (g[0][1], g[0][0])):
        targets.sort(key=lambda c: (-c.ev, c.match_seq))

        slips.extend(_slip("single", [c], stake) for c in targets if c.single_allowed)
        for kind, size in COMBO_SIZES.items():
            if len(targets) >= size:
                slips.append(_slip(kind, targets[:size], stake))
    return slips


def _totals(slips: Sequence[Slip]) -> dict:
    staked = sum(s.stake for s in slips)
    returned = float(sum(s.payout for s in slips))
    return {
        "slips": len(slips),
        "won": sum(s.payout > s.stake for s in slips),
        "staked": staked,
        "returned": returned,
        "roi": returned / staked if staked else None,
    }


def _roi_interval(
    slips: Sequence[Slip], n_boot: int, seed: int
) -> tuple[float | None, float | None]:
    """5th and 95th percentile of the return rate over resampled sets of the same slips."""
    if not slips or n_boot <= 0:
        return None, None
    rng = np.random.default_rng(seed)
    ratios = np.array([s.payout / s.stake for s in slips])
    samples = rng.choice(ratios, size=(n_boot, len(ratios)), replace=True).mean(axis=1)
    low, high = np.percentile(samples, [5, 95])
    return float(low), float(high)


def _totals_with_interval(slips: Sequence[Slip], n_boot: int, seed: int) -> dict:
    low, high = _roi_interval(slips, n_boot, seed)
    return {**_totals(slips), "roi_low": low, "roi_high": high}


def summarize(slips: Sequence[Slip], n_boot: int = 1000, seed: int = 0) -> dict:
    """
    Totals per slip kind, overall and per season.

    ``roi`` is money returned divided by money staked (above 1 is a profit).
    ``roi_low``/``roi_high`` bound it by bootstrap: if the range does not stay
    above 1, a profit may be luck.
    """
    summary: dict = {}
    for kind in KINDS:
        of_kind = [s for s in slips if s.kind == kind]
        summary[kind] = {
            "overall": _totals_with_interval(of_kind, n_boot, seed),
            "by_season": {
                str(season): _totals_with_interval(
                    [s for s in of_kind if s.season == season], n_boot, seed
                )
                for season in sorted({s.season for s in of_kind})
            },
        }
    return summary
