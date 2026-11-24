"""Upper-bound check: buy Proto lines whose odds exceed the fair price implied by overseas odds (free SBR archive).

Exploratory, one-off analysis (PRD 5 D investigation, 2026-11-11). Not production code and not tested.
Results and how to read them: docs/status/2026-11-11-progress-and-findings.md

Run from the repository root:
    DATABASE_URL=sqlite:///<path>/nba_predictor.db NBA_DB=<path>/nba_predictor.db \
        PYTHONPATH=. python notebooks/exploration/overseas_odds_upper_bound.py
Uses tuning seasons only (before 2024-25). Do not point it at the held-out seasons.
"""

import datetime as dt
import glob
import html
import logging
import os
import re
import sqlite3
import warnings
from collections import Counter

warnings.filterwarnings("ignore")
logging.disable(logging.CRITICAL)
import numpy as np

from src.betting.backtest import build_candidates, select_slips, summarize
from src.db.repository import DatabaseRepository

DB = os.environ.get("NBA_DB", "nba_predictor.db")
SBR = os.environ.get("SBR_DIR", "data/raw/overseas_odds/sbr")
NAME = {
    "Atlanta": "ATL",
    "Boston": "BOS",
    "Brooklyn": "BKN",
    "Charlotte": "CHA",
    "Chicago": "CHI",
    "Cleveland": "CLE",
    "Dallas": "DAL",
    "Denver": "DEN",
    "Detroit": "DET",
    "GoldenState": "GS",
    "Houston": "HOU",
    "Indiana": "IND",
    "LAClippers": "LAC",
    "LALakers": "LAL",
    "Memphis": "MEM",
    "Miami": "MIA",
    "Milwaukee": "MIL",
    "Minnesota": "MIN",
    "NewOrleans": "NO",
    "NewYork": "NY",
    "OklahomaCity": "OKC",
    "Orlando": "ORL",
    "Philadelphia": "PHI",
    "Phoenix": "PHX",
    "Portland": "POR",
    "Sacramento": "SAC",
    "SanAntonio": "SA",
    "Toronto": "TOR",
    "Utah": "UTAH",
    "Washington": "WSH",
}
c = sqlite3.connect(DB)
tid = {a: i for i, a in c.execute("select id, abbreviation from teams")}
games = {}
for gid, d, s, h, a, hs, as_ in c.execute(
    "select cast(game_id as integer), date, season, home_team_id, away_team_id, home_score, away_score from games where season between 2013 and 2022"
):
    games[(d, h, a)] = (gid, s, hs, as_)
dec = lambda ml: 1 + ml / 100 if ml > 0 else 1 + 100 / -ml
sharp = {}
spreads = {}
stat = Counter()
for f in sorted(glob.glob(SBR + "/s20*.htm")):
    y = int(re.search(r"s(\d{4})", f).group(1))
    t = open(f, encoding="utf-8", errors="ignore").read()
    rows = [
        [
            html.unescape(re.sub(r"<[^>]+>", "", x)).strip()
            for x in re.findall(r"<td[^>]*>([\s\S]*?)</td>", r)
        ]
        for r in re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", t)[1:]
    ]
    rows = [r for r in rows if len(r) >= 12]
    for v, h in zip(rows[0::2], rows[1::2], strict=False):
        if v[2] not in "VN" or h[2] not in "HN":
            stat["bad_pair"] += 1
            continue
        try:
            mv, mh = float(v[11]), float(h[11])
            fv, fh = int(v[8]), int(h[8])
        except ValueError:
            stat["no_ml"] += 1
            continue
        if abs(mv) < 100 or abs(mh) < 100:
            stat["no_ml"] += 1
            continue
        md = int(v[0])
        yr = y if md >= 800 else y + 1
        try:
            d0 = dt.date(yr, md // 100, md % 100)
        except ValueError:
            stat["bad_date"] += 1
            continue
        H, A = tid[NAME[h[3].replace(" ", "")]], tid[NAME[v[3].replace(" ", "")]]
        hit = None
        for off in (0, 1, -1):
            for base in (
                [d0]
                + ([d0.replace(year=2020)] if y == 2019 and 7 <= d0.month <= 10 else [])
                + (
                    [d0.replace(year=2021)]
                    if y == 2020 and 1 <= d0.month <= 7 and d0.year == 2021
                    else []
                )
            ):
                for hh, aa in ((H, A), (A, H)):
                    g = games.get(((base + dt.timedelta(off)).isoformat(), hh, aa))
                    if g and {g[2], g[3]} == {fv, fh} and hit is None:
                        hit = (g, hh == H)
        if not hit:
            stat["unmatched"] += 1
            continue
        g, straight = hit
        oh, oa = (dec(mh), dec(mv)) if straight else (dec(mv), dec(mh))
        sharp[g[0]] = ((1 / oh) / (1 / oh + 1 / oa), g[1])
        stat["matched"] += 1

        def spr(col):
            try:
                a, b = (
                    0.0 if x[col].lower() in ("pk", "pk-110") else float(x[col]) for x in (v, h)
                )
            except ValueError:
                return None
            if min(a, b) > 60 or max(a, b) < 100:
                return None
            home_fav = b < a
            val = min(a, b)
            home_fav = home_fav if straight else not home_fav
            return val if home_fav else -val  # points by which home is favoured

        so, sc = spr(9), spr(10)
        if so is not None and sc is not None:
            spreads[g[0]] = (so, sc, (g[2] > g[3]))
print("archive rows:", dict(stat), " games in db:", len(games))

from sklearn.linear_model import LogisticRegression

a = np.array(list(spreads.values()), float)
m = LogisticRegression(C=1e6).fit(a[:, [1]], a[:, 2])
print(
    "games with spreads",
    len(a),
    "prob per point coef %.4f intercept %.4f" % (m.coef_[0][0], m.intercept_[0]),
    "mean |open-close| %.2f pts, moved>=2pts %.1f%%"
    % (np.mean(np.abs(a[:, 0] - a[:, 1])), 100 * np.mean(np.abs(a[:, 0] - a[:, 1]) >= 2)),
)
po = dict(zip(spreads.keys(), m.predict_proba(a[:, [0]])[:, 1], strict=False))
pc = dict(zip(spreads.keys(), m.predict_proba(a[:, [1]])[:, 1], strict=False))
repo = DatabaseRepository()
lines = repo.get_proto_lines()
snaps = repo.get_proto_snapshots_by_line()
sbg = {g: s_ for g, (p, s_) in sharp.items()}


def run(label, probs, ths=(1.00, 1.05, 1.10)):
    hp = {
        l.id: probs[int(l.game_id)]
        for l in lines
        if l.game_id is not None and int(l.game_id) in probs
    }
    cands, skipped = build_candidates(lines, snaps, hp, sbg)
    print("==", label, "candidates", len(cands))
    for th in ths:
        s = summarize(select_slips(cands, threshold=th))
        print(
            " threshold %.2f: " % th
            + " | ".join(
                "%s %d slips roi %.2f (%.2f-%.2f)"
                % (
                    k,
                    v["overall"]["slips"],
                    v["overall"]["roi"] or 0,
                    v["overall"]["roi_low"] or 0,
                    v["overall"]["roi_high"] or 0,
                )
                for k, v in s.items()
            )
        )
        sel = [c_ for c_ in cands if c_.ev >= th]
        ret = [
            c_.odds if c_.outcome == "win" else (1.0 if c_.outcome == "void" else 0.0) for c_ in sel
        ]
        by = {}
        for c_, r in zip(sel, ret, strict=False):
            by.setdefault(c_.season, []).append(r)
        print(
            "   every such line as its own bet: n=%d roi=%.3f  by season: %s"
            % (
                len(sel),
                np.mean(ret),
                {k: (len(v), round(float(np.mean(v)), 2)) for k, v in sorted(by.items())},
            )
        )


run("overseas CLOSING moneyline (has future info)", {g: p for g, (p, s_) in sharp.items()})
run("overseas CLOSING spread -> prob (has future info)", pc)
run("overseas OPENING spread -> prob (posted about a day before)", po)
