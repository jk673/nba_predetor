"""Does team-record information or a stronger ML method add anything to Proto odds? Also favourite/underdog returns and the value of knowing odds moves.

Exploratory, one-off analysis (PRD 5 D investigation, 2026-11-11). Not production code and not tested.
Results and how to read them: docs/status/2026-11-11-progress-and-findings.md

Run from the repository root:
    DATABASE_URL=sqlite:///<path>/nba_predictor.db NBA_DB=<path>/nba_predictor.db \
        PYTHONPATH=. python notebooks/exploration/info_beyond_odds.py
Uses tuning seasons only (before 2024-25). Do not point it at the held-out seasons.
"""

import os
import sqlite3
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
from sklearn.linear_model import LogisticRegression

c = sqlite3.connect(os.environ.get("NBA_DB", "nba_predictor.db"))
g = pd.read_sql(
    "select cast(game_id as integer) gid, date, season, home_team_id h, away_team_id a, home_score hs, away_score as_ from games where home_score is not null and home_score<>away_score and season<2024 order by date, game_id",
    c,
    parse_dates=["date"],
)
# --- pre-game features (only games on earlier dates)
elo = {}
last = {}
hist = {}
cur_season = None
rows = []
HA, K, CARRY = 60, 20, 0.75
for date, day in g.groupby("date", sort=True):
    s = day.season.iloc[0]
    if s != cur_season:
        elo = {t: 1500 + (r - 1500) * CARRY for t, r in elo.items()}
        hist = {}
        cur_season = s
    for r in day.itertuples():
        f = {"gid": r.gid}
        for side, t in (("h", r.h), ("a", r.a)):
            m = hist.get(t, [])
            f[side + "_elo"] = elo.get(t, 1500)
            f[side + "_rest"] = (
                min((date - last[t]).days, 7) if t in last and (date - last[t]).days < 30 else 7
            )
            f[side + "_pd"] = np.mean(m) if m else 0.0
            f[side + "_pd10"] = np.mean(m[-10:]) if m else 0.0
            f[side + "_n"] = len(m)
        rows.append(f)
    for r in day.itertuples():
        eh, ea = elo.get(r.h, 1500), elo.get(r.a, 1500)
        p = 1 / (1 + 10 ** (-(eh + HA - ea) / 400))
        y = float(r.hs > r.as_)
        d = abs(r.hs - r.as_)
        ew = (eh + HA - ea) if y else (ea - eh - HA)
        mult = np.log(d + 1) * 2.2 / (ew * 0.001 + 2.2)
        elo[r.h] = eh + K * mult * (y - p)
        elo[r.a] = ea - K * mult * (y - p)
        hist.setdefault(r.h, []).append(r.hs - r.as_)
        hist.setdefault(r.a, []).append(r.as_ - r.hs)
        last[r.h] = last[r.a] = date
F = pd.DataFrame(rows)
L = pd.read_sql(
    "select id lid, gm_ts, game_id gid, home_odds ho, away_odds ao, single_allowed sgl, result from proto_lines where game_id is not null and result in ('home','away')",
    c,
)
op = pd.read_sql(
    "select proto_line_id lid, home_odds oho, away_odds oao from proto_odds_snapshots where source='opening'",
    c,
)
L = (
    L.sort_values("gm_ts")
    .drop_duplicates("gid", keep="last")
    .merge(op, on="lid")
    .merge(F, on="gid")
    .merge(g[["gid", "season"]], on="gid")
)
L["y"] = (L.result == "home").astype(float)
lg = lambda p: np.log(p / (1 - p))
L["pm"] = (1 / L.ho) / (1 / L.ho + 1 / L.ao)
L["pmo"] = (1 / L.oho) / (1 / L.oho + 1 / L.oao)
L["mkt"] = lg(L.pm)
L["mkto"] = lg(L.pmo)
L["elo"] = (L.h_elo + HA - L.a_elo) / 400 * np.log(10)
L["rest"] = L.h_rest - L.a_rest
L["hb2b"] = (L.h_rest == 1).astype(float)
L["ab2b"] = (L.a_rest == 1).astype(float)
L["pd"] = L.h_pd - L.a_pd
L["pd10"] = L.h_pd10 - L.a_pd10
print("lines", len(L), "seasons", L.season.min(), L.season.max())
ll = lambda p, y: -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))
print(
    "\nA. calibration: logloss opening %.4f closing %.4f ; lines whose odds changed: %.1f%%"
    % (ll(L.pmo, L.y), ll(L.pm, L.y), 100 * np.mean((L.ho != L.oho) | (L.ao != L.oao)))
)
print("\nB. bet the favourite at closing odds, by implied prob bucket (ROI = returned/staked)")
fav_home = L.pm >= 0.5
L["fo"] = np.where(fav_home, L.ho, L.ao)
L["fw"] = np.where(fav_home, L.y, 1 - L.y)
L["fp"] = np.where(fav_home, L.pm, 1 - L.pm)
L["uo"] = np.where(fav_home, L.ao, L.ho)
b = pd.cut(L.fp, [0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
print(
    L.groupby(b)
    .apply(
        lambda d: pd.Series(
            {
                "n": len(d),
                "fav_win": d.fw.mean(),
                "fav_roi": (d.fw * d.fo).mean(),
                "dog_roi": ((1 - d.fw) * d.uo).mean(),
            }
        )
    )
    .round(3)
)
print(
    "\nC. upper bound of knowing where the price will move: bet at OPENING odds the side that shortened by close"
)
ch = L[(L.ho != L.oho)]
side_home = ch.ho < ch.oho
ret = np.where(side_home, ch.y * ch.oho, (1 - ch.y) * ch.oao)
print(
    "n=%d roi=%.3f ; by era:" % (len(ch), ret.mean()),
    pd.Series(ret).groupby(ch.season.values >= 2021).agg(["size", "mean"]).round(3).to_dict(),
)
big = (np.abs(ch.mkt - ch.mkto) > 0.25).values
print("  moves larger than 0.25 logit: n=%d roi=%.3f" % (big.sum(), ret[big].mean()))
print("\nD. does extra info add to the closing odds? train <=2020, test 2021-2023")
tr, te = L[L.season <= 2020], L[L.season > 2020]


def fit(cols):
    m = LogisticRegression(C=1e6, max_iter=1000).fit(tr[cols], tr.y)
    p = m.predict_proba(te[cols])[:, 1]
    ev_h, ev_a = p * te.ho, (1 - p) * te.ao
    pick_h = ev_h >= ev_a
    ev = np.where(pick_h, ev_h, ev_a)
    ret = np.where(pick_h, te.y * te.ho, (1 - te.y) * te.ao)
    sel = ev >= 1.05
    return (
        ll(p, te.y),
        dict(zip(cols, m.coef_[0].round(3), strict=False)),
        sel.sum(),
        (ret[sel].mean() if sel.sum() else float("nan")),
    )


for cols in (
    ["mkt"],
    ["elo"],
    ["elo", "pd", "pd10", "rest", "hb2b", "ab2b"],
    ["mkt", "elo"],
    ["mkt", "pd", "pd10"],
    ["mkt", "rest", "hb2b", "ab2b"],
    ["mkt", "elo", "pd", "pd10", "rest", "hb2b", "ab2b"],
):
    l, co, n, roi = fit(cols)
    print("%.4f bets=%4d roi=%.3f %s" % (l, n, roi, co))
print("\nE. gradient boosting (a stronger ML method) on the same information")
from sklearn.ensemble import HistGradientBoostingClassifier

raw = ["h_elo", "a_elo", "h_rest", "a_rest", "h_pd", "a_pd", "h_pd10", "a_pd10", "h_n"]
for name, cols in (("ML, team info only", raw), ("ML, team info + odds", raw + ["mkt"])):
    m = HistGradientBoostingClassifier(
        max_iter=200, learning_rate=0.03, max_depth=3, l2_regularization=1.0, random_state=0
    ).fit(tr[cols], tr.y)
    p = np.clip(m.predict_proba(te[cols])[:, 1], 0.02, 0.98)
    ev_h, ev_a = p * te.ho, (1 - p) * te.ao
    pick_h = ev_h >= ev_a
    ev = np.where(pick_h, ev_h, ev_a)
    ret = np.where(pick_h, te.y * te.ho, (1 - te.y) * te.ao)
    sel = ev >= 1.05
    print(
        "%-22s logloss %.4f acc %.3f bets=%d roi=%.3f"
        % (name, ll(p, te.y), np.mean((p > 0.5) == te.y), sel.sum(), ret[sel].mean())
    )
print(
    "odds alone: acc %.3f ; simple formula on team info: acc %.3f"
    % (np.mean((te.pm > 0.5) == te.y), np.mean((te.elo > 0) == te.y))
)
