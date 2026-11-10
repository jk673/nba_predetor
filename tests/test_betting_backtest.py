"""
Tests for the profit backtest: which lines become bets, how slips are built
and how they are settled.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest

from src.betting.backtest import STAKE, build_candidates, select_slips, summarize

TIPOFF = datetime(2025, 11, 27, 0, 0)  # Thu 09:00 KST
SALE_END = datetime(2025, 11, 26, 23, 50)
EVENING = datetime(2025, 11, 26, 11, 0)  # Wed 20:00 KST
OPENED = datetime(2025, 11, 24, 5, 0)


def line(line_id, game_id, home_odds, away_odds, result="home", single=False, gm_ts=250140, **kw):
    return SimpleNamespace(
        id=line_id,
        gm_ts=gm_ts,
        match_seq=line_id,
        game_id=game_id,
        tipoff_utc=kw.get("tipoff", TIPOFF),
        sale_end_utc=kw.get("sale_end", SALE_END),
        home_odds=home_odds,
        away_odds=away_odds,
        single_allowed=single,
        result=result,
    )


def snap(observed_at, home, away, source="change_notice"):
    return SimpleNamespace(observed_at=observed_at, home_odds=home, away_odds=away, source=source)


def opening(lines):
    return {ln.id: [snap(OPENED, ln.home_odds, ln.away_odds)] for ln in lines}


def build(lines, probs, snapshots=None, **kw):
    """probs: home win probability per game id (applied to every line of that game)."""
    seasons = {ln.game_id: 2025 for ln in lines if ln.game_id is not None}
    line_probs = {ln.id: probs[ln.game_id] for ln in lines if ln.game_id in probs}
    return build_candidates(
        lines, opening(lines) if snapshots is None else snapshots, line_probs, seasons, **kw
    )


def test_candidate_takes_the_side_with_the_higher_expected_return():
    candidates, _ = build([line(1, 11, 1.50, 2.40)], {11: 0.50})

    (c,) = candidates
    assert (c.side, c.odds, c.prob) == ("away", 2.40, 0.50)
    assert c.ev == pytest.approx(1.20)
    assert c.outcome == "lose"  # the home team won
    assert (c.season, c.moment) == (2025, EVENING)


def test_candidate_uses_the_odds_on_sale_at_the_purchase_moment():
    ln = line(1, 11, 1.84, 1.65)  # closing odds
    snapshots = {1: [snap(OPENED, 2.11, 1.50), snap(datetime(2025, 11, 26, 11, 15), 1.84, 1.65)]}

    (c,), _ = build([ln], {11: 0.60}, snapshots)
    (closing,), _ = build([ln], {11: 0.60}, snapshots, odds_mode="closing")

    assert (c.side, c.odds) == ("home", 2.11)
    assert (closing.side, closing.odds) == ("home", 1.84)


def test_lines_that_cannot_be_bet_are_skipped_and_counted():
    lines = [
        line(1, None, 1.5, 2.4),  # not linked to a game
        line(2, 12, 1.5, 2.4),  # no probability
        line(3, 13, 1.5, 2.4, result=None),  # no result yet
        line(4, 14, 1.5, 2.4),  # opened after the purchase moment
        line(5, 15, 1.5, 2.4),
    ]
    snapshots = opening(lines)
    snapshots[4] = [snap(datetime(2025, 11, 26, 12, 0), 1.5, 2.4)]

    candidates, skipped = build(lines, {13: 0.5, 14: 0.5, 15: 0.5}, snapshots)

    assert [c.line_id for c in candidates] == [5]
    assert skipped == {"unlinked": 1, "no_probability": 1, "unsettled": 1, "not_on_sale": 1}


def test_a_game_listed_in_two_rounds_is_bet_once_in_the_later_round():
    lines = [line(2, 11, 1.6, 2.3, gm_ts=250140), line(1, 11, 1.5, 2.4, gm_ts=250139)]

    candidates, skipped = build(lines, {11: 0.5})

    assert [c.gm_ts for c in candidates] == [250140]
    assert skipped == {"duplicate_game": 1}


def test_void_line_has_void_outcome():
    (c,), _ = build([line(1, 11, 1.5, 2.4, result="void")], {11: 0.5})

    assert c.outcome == "void"


def candidates_for(specs):
    """specs: (line_id, home_prob, home_odds, away_odds, result, single)."""
    lines = [line(i, 10 + i, ho, ao, result=r, single=s) for i, _, ho, ao, r, s in specs]
    probs = {10 + i: p for i, p, *_ in specs}
    return build(lines, probs)[0]


def test_single_slips_only_for_targets_that_allow_single_purchase():
    candidates = candidates_for(
        [
            (1, 0.60, 2.00, 1.80, "home", True),  # ev 1.20, wins
            (2, 0.60, 2.00, 1.80, "away", True),  # ev 1.20, loses
            (3, 0.60, 2.00, 1.80, "home", False),  # no single purchase
            (4, 0.50, 2.00, 2.00, "home", True),  # ev 1.00, below threshold
        ]
    )

    singles = [s for s in select_slips(candidates, threshold=1.05) if s.kind == "single"]

    assert [(s.legs[0].line_id, s.stake, s.payout) for s in singles] == [
        (1, STAKE, 2.00 * STAKE),
        (2, STAKE, 0.0),
    ]
    assert STAKE == 10_000


def test_combos_take_the_highest_expected_returns_in_the_group():
    candidates = candidates_for(
        [
            (1, 0.60, 1.90, 1.80, "home", False),  # ev 1.14
            (2, 0.60, 2.10, 1.80, "home", False),  # ev 1.26
            (3, 0.60, 2.00, 1.80, "home", False),  # ev 1.20
            (4, 0.60, 1.80, 1.80, "home", False),  # ev 1.08
        ]
    )

    slips = {s.kind: s for s in select_slips(candidates, threshold=1.05)}

    assert [leg.line_id for leg in slips["combo2"].legs] == [2, 3]
    assert slips["combo2"].payout == pytest.approx(2.10 * 2.00 * STAKE)
    assert [leg.line_id for leg in slips["combo3"].legs] == [2, 3, 1]
    assert slips["combo3"].payout == pytest.approx(2.10 * 2.00 * 1.90 * STAKE)
    assert "single" not in slips


def test_combo_with_a_losing_leg_pays_nothing():
    candidates = candidates_for(
        [(1, 0.60, 2.00, 1.80, "home", False), (2, 0.60, 2.00, 1.80, "away", False)]
    )

    (slip,) = select_slips(candidates, threshold=1.05)

    assert (slip.kind, slip.payout) == ("combo2", 0.0)


def test_void_leg_counts_as_odds_one():
    candidates = candidates_for(
        [(1, 0.60, 2.00, 1.80, "home", True), (2, 0.60, 2.00, 1.80, "void", True)]
    )

    slips = select_slips(candidates, threshold=1.05)
    combo = next(s for s in slips if s.kind == "combo2")
    void_single = next(s for s in slips if s.kind == "single" and s.legs[0].line_id == 2)

    assert combo.payout == pytest.approx(2.00 * STAKE)
    assert void_single.payout == STAKE


def test_round_with_too_few_targets_is_skipped():
    candidates = candidates_for(
        [(1, 0.60, 2.00, 1.80, "home", False), (2, 0.50, 2.00, 2.00, "home", False)]
    )

    assert select_slips(candidates, threshold=1.05) == []


def test_lines_bought_on_different_evenings_are_not_combined():
    lines = [
        line(1, 11, 2.0, 1.8),
        line(
            2,
            12,
            2.0,
            1.8,
            tipoff=datetime(2025, 11, 28, 0, 0),
            sale_end=datetime(2025, 11, 27, 23, 50),
        ),
    ]

    candidates, _ = build(lines, {11: 0.6, 12: 0.6})

    assert select_slips(candidates, threshold=1.05) == []


def test_lines_of_different_rounds_are_not_combined():
    lines = [line(1, 11, 2.0, 1.8, gm_ts=250139), line(2, 12, 2.0, 1.8, gm_ts=250140)]

    candidates, _ = build(lines, {11: 0.6, 12: 0.6})

    assert select_slips(candidates, threshold=1.05) == []


def test_summarize_totals_by_kind_and_season():
    candidates = candidates_for(
        [
            (1, 0.60, 2.00, 1.80, "home", True),
            (2, 0.60, 2.00, 1.80, "away", True),
            (3, 0.60, 2.50, 1.80, "home", True),
        ]
    )

    summary = summarize(select_slips(candidates, threshold=1.05), n_boot=200)

    single = summary["single"]["overall"]
    assert (single["slips"], single["won"]) == (3, 2)
    assert single["staked"] == 3 * STAKE
    assert single["returned"] == pytest.approx(4.5 * STAKE)
    assert single["roi"] == pytest.approx(1.5)
    assert single["roi_low"] <= single["roi"] <= single["roi_high"]
    assert summary["single"]["by_season"]["2025"]["slips"] == 3
    assert summary["combo2"]["overall"]["slips"] == 1
    assert summary["combo3"]["overall"]["roi"] == 0.0


def test_summarize_with_no_slips_reports_zero_and_no_roi():
    summary = summarize([])

    assert summary["single"]["overall"] == {
        "slips": 0,
        "won": 0,
        "staked": 0,
        "returned": 0.0,
        "roi": None,
        "roi_low": None,
        "roi_high": None,
    }


def test_summarize_is_reproducible():
    candidates = candidates_for(
        [(i, 0.60, 2.00, 1.80, "home" if i % 2 else "away", True) for i in range(1, 9)]
    )
    slips = select_slips(candidates, threshold=1.05)

    assert summarize(slips) == summarize(slips)


# --- review fixes -------------------------------------------------------------


def test_winning_away_pick_pays_the_away_odds():
    candidates, _ = build([line(1, 11, 1.50, 2.40, result="away", single=True)], {11: 0.50})

    (slip,) = select_slips(candidates, threshold=1.05)

    assert (slip.legs[0].side, slip.legs[0].outcome) == ("away", "win")
    assert slip.payout == pytest.approx(2.40 * STAKE)


def test_line_whose_history_does_not_end_at_its_final_odds_is_skipped():
    # The last announced change says 1.90 but the line closed at 1.84: a change is
    # missing, so the odds at any earlier moment cannot be trusted.
    ln = line(1, 11, 1.84, 1.65)
    snapshots = {1: [snap(OPENED, 2.11, 1.50), snap(datetime(2025, 11, 25, 3, 0), 1.90, 1.60)]}

    candidates, skipped = build([ln], {11: 0.60}, snapshots)

    assert candidates == [] and skipped == {"untrusted_odds": 1}


def test_our_own_poll_snapshots_do_not_make_a_line_untrusted():
    ln = line(1, 11, 1.84, 1.65)
    poll = SimpleNamespace(
        observed_at=datetime(2025, 11, 26, 10, 0), home_odds=1.84, away_odds=1.65, source="poll"
    )
    snapshots = {1: [snap(OPENED, 1.84, 1.65), poll]}

    candidates, skipped = build([ln], {11: 0.60}, snapshots)

    assert len(candidates) == 1 and skipped == {}


def test_threshold_is_inclusive_despite_float_rounding():
    # 0.7 * 1.5 is 1.0499999999999998 in floating point.
    candidates, _ = build([line(1, 11, 1.50, 1.10, single=True)], {11: 0.70})

    assert len(select_slips(candidates, threshold=1.05)) == 1


def test_interval_of_identical_slips_is_their_return_rate():
    candidates = candidates_for([(i, 0.60, 2.00, 1.80, "home", True) for i in range(1, 6)])
    singles = [s for s in select_slips(candidates, threshold=1.05) if s.kind == "single"]

    overall = summarize(singles, n_boot=50)["single"]["overall"]

    assert (overall["roi_low"], overall["roi"], overall["roi_high"]) == (2.0, 2.0, 2.0)


def test_each_season_row_has_its_own_interval():
    candidates = candidates_for([(1, 0.60, 2.00, 1.80, "home", True)])

    season = summarize(select_slips(candidates, threshold=1.05))["single"]["by_season"]["2025"]

    assert (season["roi_low"], season["roi_high"]) == (2.0, 2.0)
