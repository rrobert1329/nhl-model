"""Edge search idea 9 (D59): are opening NHL totals (over/under) slow to react, the way opening moneylines are? Turns each line and
its prices into one expected number of goals, predicts how it moves from open to close, and bets at the real opening price.
Usage: python -m scripts.studies.edge_totals [--check]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from scipy.special import gammaln

from nhl import settings
from nhl.card.odds import devig_power
from nhl.engine.calibrate import _logit
from nhl.engine.scoretable import adjusted_goals
from nhl.engine.ratings import RatingParams, expected_goals
from scripts.studies.edge_search import (BARS, BUILD, IDEAS, early_goalies, fit_move, goalie_columns, goalie_tables, inputs, inputs4,
                                         inputs5, inputs8, line, missing_load, past_moves, predicted_close, real_opener)
from scripts.studies import edge_search
from scripts.studies.edge_shrink import ODDS, _get, load_games
from scripts.studies.score_model import load_model

X = ["mkt_gap", "gap", "form", "tired", "load"]
K = np.arange(26)
GRID = np.linspace(3, 10, 1401)
# real share of games with K total goals over the Poisson share, 2015-2022: a tie always ends on an odd total, so 6 is rare
SHAPE = np.array([0.0, 1.159, 0.388, 1.402, 0.63, 1.416, 0.675, 1.434, 0.668, 1.303, 0.601, 1.215, 0.491] + [1.0] * 13)


def over_under(mu, total):
    """(chance over, chance under) of a total from a Poisson curve with setting mu, corrected to hockey's real shape; the rest is a push."""
    mu, total = np.atleast_1d(np.asarray(mu, float)), np.atleast_1d(np.asarray(total, float))
    p = np.exp(-mu[:, None] + K * np.log(mu[:, None]) - gammaln(K + 1)) * SHAPE
    p = p / p.sum(1, keepdims=True)
    return (p * (K > total[:, None])).sum(1), (p * (K < total[:, None])).sum(1)


def implied_goals(total, over, under) -> float:
    """Expected goals that make the no-vig over chance right (decimal prices)."""
    fair = devig_power(1 / over, 1 / under)[0]
    o, u = over_under(GRID, np.full(len(GRID), total))
    return float(np.interp(fair, o / (o + u), GRID))


def fetch(d) -> pd.DataFrame:
    num = lambda x: pd.to_numeric(str(x).replace("+", ""), errors="coerce")  # noqa: E731

    def one(r):
        it = [x for x in _get(ODDS.format(r.id)).get("items", []) if x["provider"]["name"] == r.book]
        out = {"id": r.id}
        for w in ("open", "close"):
            k = (it[0].get(w) if it else None) or {}
            t = k.get("total") or {}
            out[f"{w}_line"] = num(t.get("american", t.get("alternateDisplayValue")))
            for s in ("over", "under"):
                out[f"{w}_{s}"] = (k.get(s) or {}).get("decimal")
        return out
    with ThreadPoolExecutor(12) as ex:
        return pd.DataFrame(list(ex.map(one, d[["id", "book"]].itertuples())))


def clean(t) -> pd.DataFrame:
    """Two-way prices with a 1-12% margin and a believable line only; adds the expected goals at open and close."""
    t = t.dropna()
    for w in ("open", "close"):
        m = 1 / t[f"{w}_over"].astype(float) + 1 / t[f"{w}_under"].astype(float)
        # a price under 1.5 or over 2.8 on a normal total line is from a game already under way (one such "opener": 1.06 / 10.50)
        t = t[m.between(1.01, 1.12) & t[f"{w}_line"].between(4.5, 8.5) & t[[f"{w}_over", f"{w}_under"]].astype(float).apply(lambda p: p.between(1.5, 2.8)).all(axis=1)]
    return t.assign(**{w: [implied_goals(*r) for r in zip(t[f"{w}_line"], t[f"{w}_over"].astype(float), t[f"{w}_under"].astype(float))]
                       for w in ("open", "close")})


def market_goals(d, closes, tg, half_life=30, penalty=1.0, goalies=None) -> np.ndarray:
    """Log of the closing total each game should have, from games two or more days before; each team adds one strength,
    and so does each goalie if goalies (edge_search.goalie_tables) is given (idea 10)."""
    m = closes.sort_values("game_date").reset_index(drop=True)
    teams = {t: i + 2 for i, t in enumerate(sorted(set(m.home) | set(m.away)))}

    def design(g):
        x = np.zeros((len(g), len(teams) + 2))
        h, a = tired(g, tg)
        x[:, 0], x[:, 1] = 1, h + a
        x[np.arange(len(g)), g.home.map(teams)] += 1
        x[np.arange(len(g)), g.away.map(teams)] += 1
        return x
    days = lambda s: pd.to_datetime(s).to_numpy().astype("datetime64[D]").astype(int)  # noqa: E731
    mx, my, day, dx, dd = design(m), np.log(m.goals.to_numpy()), days(m.game_date), design(d), days(d.game_date)
    out, pen = np.full(len(d), np.nan), [1e-6] * 2 + [penalty] * len(teams)
    if goalies is not None:
        gm, gd = goalie_columns(m.merge(goalies[0], on="game_id", how="left", validate="one_to_one"), goalies[1], away=1)
        mx, dx, pen = np.hstack([mx, gm]), np.hstack([dx, gd]), pen + [3 * penalty] * gm.shape[1]
    pen = np.diag(pen)
    for t in np.unique(dd):
        past, now = day <= t - 2, dd == t
        w = 0.5 ** ((t - day[past]) / half_life)
        b = np.linalg.solve(mx[past].T @ (mx[past] * w[:, None]) + pen, mx[past].T @ (w * my[past]))
        k = m[past & (m.season == d.season[now].iloc[0]).to_numpy()]
        n = pd.concat([k.home, k.away]).value_counts()
        ok = np.minimum(d.home[now].map(n).fillna(0), d.away[now].map(n).fillna(0)).to_numpy() >= 5
        out[now] = np.where(ok, dx[now] @ b, np.nan)
    return out


def tired(g, tg):
    """(home, visitor) played yesterday, 0/1 each."""
    seen = set(zip(tg.team, pd.to_datetime(tg.game_date)))
    prev = pd.to_datetime(g.game_date) - pd.Timedelta(days=1)
    return tuple(np.array([(x, y) in seen for x, y in zip(g[s], prev)], float) for s in ("home", "away"))


def fit(d, x=None):
    x = X if x is None else x
    return np.linalg.lstsq(np.column_stack([np.ones(len(d)), d[x]]), np.log(d.close / d.open), rcond=None)[0]


def bets(d, b, bar) -> pd.DataFrame:
    """Over and under bets at the actual opening line and price."""
    mu = d.open.to_numpy() * np.exp(np.column_stack([np.ones(len(d)), d[X]]) @ b)
    goals, out = (d.home_goals + d.away_goals).to_numpy(), []
    for i, s in enumerate(("over", "under")):
        dec = d[f"open_{s}"].to_numpy(float)
        value = lambda m: (lambda p: p[i] * dec + (1 - p[0] - p[1]) - 1)(over_under(m, d.open_line))  # noqa: B023,E731
        won = goals > d.open_line if s == "over" else goals < d.open_line
        o = pd.DataFrame(dict(season=d.season, day=d.game_date, side=s, ev=value(mu), clv=value(d.close.to_numpy()),
                              units=np.where(won, dec - 1, np.where(goals == d.open_line, 0.0, -1.0))))
        out.append(o[o.ev > bar])
    return pd.concat(out)


def load(d, goalies=False) -> pd.DataFrame:
    """Adds every input of idea 9 to the search's games (goalies=True: idea 10's rating)."""
    path = settings.WORK_DIR / "open_close_totals.parquet"
    if not path.exists():
        fetch(d).to_parquet(path)
    d = d.drop(columns=["open", "close", "gap", "mkt_gap", "form"]).merge(clean(pd.read_parquet(path)), on="id").reset_index(drop=True)
    games, tg, gg = load_games()
    old = pd.read_parquet(settings.WORK_DIR / "market_closes.parquet").dropna(subset=["line", "mkt_o"])
    old = old[old.line.between(4.5, 8.5) & old.mkt_o.between(.2, .8)]
    old["goals"] = [implied_goals(ln, 1 / p, 1 / (1 - p)) for ln, p in zip(old.line, old.mkt_o)]
    cols = ["game_id", "season", "game_date", "home", "away", "goals"]
    c = pd.concat([old[cols], d[~d.game_id.isin(old.game_id)].rename(columns={"close": "goals"})[cols]])
    c["home"], c["away"] = c.home.replace("ARI", "UTA"), c.away.replace("ARI", "UTA")
    c = c.drop_duplicates("game_id")
    d["mkt_gap"] = np.nan_to_num(market_goals(d, c, tg, goalies=goalie_tables(d, c, games, gg) if goalies else None) - np.log(d.open.to_numpy()))
    e = early_goalies(games, gg)
    tg1, gg1 = (x.assign(game_date=pd.to_datetime(x.game_date) + pd.Timedelta(days=1)) for x in (tg, gg))
    x = expected_goals(e, tg1, gg1, RatingParams.load(), unlock_locked=True)
    h, a = adjusted_goals(x.home_xg, x.away_xg, x.league_goals, x.neutral, x.game_date, *load_model(), RatingParams.load().home_ice)
    d = d.merge(pd.DataFrame(dict(game_id=x.game_id, model=np.asarray(h) + np.asarray(a))), on="game_id")
    d["gap"] = np.log(d.model / d.open)
    t = tg.assign(day=pd.to_datetime(tg.game_date), g=(tg.goals_for + tg.goals_against).astype(float)).sort_values("day")
    by = {k: (v.day.to_numpy(), v.g.to_numpy()) for k, v in t.groupby(["team", "season"])}
    mean = t.g.mean()

    def form(team, season, day):
        days, v = by.get((team, season), (np.array([], "datetime64[ns]"), np.array([])))
        v = v[:np.searchsorted(days, np.datetime64(day - pd.Timedelta(days=1)))][-10:]
        return v.mean() - mean if len(v) >= 3 else 0.0
    d["form"] = sum(np.array([form(a, s, y) for a, s, y in zip(d[k], d.season, d.game_date)]) for k in ("home", "away"))
    h, a = tired(d, tg)
    d["tired"] = h + a
    i = pd.read_parquet(settings.WORK_DIR / "ice_times.parquet").merge(d[["game_id", "season", "game_date", "home", "away"]], on="game_id")
    i["team"] = np.where(i.side == "home", i.home, i.away)
    d["load"] = missing_load(i, d, total=True)
    return d


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--check", action="store_true")
    a.add_argument("--idea", choices=("9", "10", "11"), default="9")
    v = a.parse_args()
    ml = inputs4(inputs())
    d = load(ml, goalies=v.idea == "10")
    if v.idea == "11":
        d["drift"] = past_moves(d, np.log(d.close / d.open).to_numpy(), away=1)
        X.append("drift")
    b0, chk = d[d.season.isin(BUILD)], d[~d.season.isin(BUILD)]
    coef = fit(b0)
    print(f"{len(d)} games with totals; move sd {np.log(b0.close / b0.open).std() * 6:.2f} goals, predicted {(b0[X] @ coef[1:]).std() * 6:.2f}")
    print(dict(zip(["const", *X], coef.round(5))))
    built = {bar: pd.concat([bets(g, fit(b0[b0.season != y]), bar) for y, g in b0.groupby("season")]) for bar in BARS}
    if v.idea in ("10", "11"):
        x, m = IDEAS["11" if v.idea == "11" else "8"], inputs8(inputs5(ml))
        m["drift"] = past_moves(m, (_logit(m.close) - _logit(m.open)).to_numpy())
        print("moneyline:", dict(zip(["const", *x], fit_move(m[m.season.isin(BUILD)], x).round(4))))
        m0, mc = m[m.season.isin(BUILD)], m[~m.season.isin(BUILD)]
        win = {bar: pd.concat([edge_search.bets(g, predicted_close(g, x, fit_move(m0[m0.season != y], x)), bar, real_opener)
                               for y, g in m0.groupby("season")]) for bar in BARS}
        for bar in BARS:
            print(f"  parts, bar {bar:.1%}: totals {line(built[bar], len(b0))}\n        moneyline {line(win[bar], len(m0))}")
            built[bar] = pd.concat([built[bar], win[bar]])
    use = max([b for b in BARS if len(built[b]) / len(b0) * 1312 >= 100], default=BARS[0])
    for bar, o in built.items():
        print(f"build, bar {bar:.1%}{' (used)' if bar == use else ''}:", line(o, len(b0)))
    if v.check:
        o = bets(chk, coef, use)
        if v.idea in ("10", "11"):
            w = edge_search.bets(mc, predicted_close(mc, x, fit_move(m0, x)), use, real_opener)
            print("  check parts: totals", line(o, len(chk)), "| moneyline", line(w, len(mc)))
            o = pd.concat([o, w])
        print("CHECK:", line(o, len(chk), 98.75))
