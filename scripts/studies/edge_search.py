"""Edge search (D59): the standard test for ideas that should predict how a moneyline moves from open to close, and the
inputs of ideas 2 and 3. Rules and results: docs/edge_search_log.md. Needs edge_shrink's saved games.
Usage: python -m scripts.studies.edge_search --idea 2|3 [--check]   (--check uses up the idea's one look at the check games)
"""
import argparse

import numpy as np
import pandas as pd

from nhl import settings
from nhl.card.goalies import _starters
from nhl.card.odds import _prob
from nhl.engine.calibrate import _logit
from scripts.studies.edge_shrink import load_games, model_chances

BUILD, BEST_TOTAL = (2023, 2024), 1.032


def logistic(x, y):
    """Plain logistic regression by Newton steps; x already has its column of ones."""
    b = np.zeros(x.shape[1])
    for _ in range(30):
        p = 1 / (1 + np.exp(-x @ b))
        b = b + np.linalg.solve(x.T @ (x * (p * (1 - p))[:, None]) + 1e-6 * np.eye(len(b)), x.T @ (y - p))
    return b


def starter_rows(goalie_games) -> pd.DataFrame:
    """One row per team game: its two most-used goalies over the last 20 games (known before the game), what we know about
    them, and whether the first one (a) started. Tomorrow's game comes from the schedule, which is known too."""
    s = _starters(goalie_games).assign(day=lambda x: pd.to_datetime(x.game_date), season=lambda x: x.game_id // 1_000_000).sort_values("day", kind="stable")
    rows = []
    for team, g in s.groupby("team"):
        who, day, ids, season = g.goalie_id.to_numpy(), g.day.to_numpy(), g.game_id.to_numpy(), g.season.to_numpy()
        for i in range(20, len(g)):
            v, c = np.unique(who[i - 20:i], return_counts=True)
            o = np.argsort(-c, kind="stable")
            a, b = v[o[0]], v[o[1]] if len(v) > 1 else -1
            rest = (day[i] - day[i - 1]) / np.timedelta64(1, "D")
            last, five = float(who[i - 1] == a) - float(who[i - 1] == b), who[i - 5:i]
            rows.append((ids[i], season[i], team, a, b, who[i], (c[o[0]] - (c[o[1]] if len(v) > 1 else 0)) / 20,
                         ((five == a).sum() - (five == b).sum()) / 5, last, float(rest == 1), last * (rest == 1),
                         float(i + 1 < len(g) and day[i + 1] - day[i] == np.timedelta64(1, "D")), min(rest, 7) / 7))
    return pd.DataFrame(rows, columns=["game_id", "season", "team", "a", "b", "real", "share20", "share5", "last", "b2b",
                                       "last_b2b", "tomorrow", "rest"])


X = ["share20", "share5", "last", "b2b", "last_b2b", "tomorrow", "rest"]


def starter_chances(goalie_games) -> pd.DataFrame:
    """starter_rows plus pa = the chance goalie a starts rather than b, fitted on 2015-2022."""
    r = starter_rows(goalie_games)
    x = np.column_stack([np.ones(len(r)), r[X]])
    fit = (r.season.between(2015, 2022) & ((r.real == r.a) | (r.real == r.b)) & (r.b != -1)).to_numpy()
    r["pa"] = np.where(r.b == -1, 1.0, 1 / (1 + np.exp(-x @ logistic(x[fit], (r.real == r.a).to_numpy(float)[fit]))))
    return r


def mixed_chance(games, tg, gg, st) -> np.ndarray:
    """Home-win chance averaged over who starts: four goalie pairings, weighted."""
    k = st.drop_duplicates(["game_id", "team"]).set_index(["game_id", "team"])
    side = {s: k.reindex(pd.MultiIndex.from_arrays([games.game_id, games[s]])) for s in ("home", "away")}
    out = np.zeros(len(games))
    for h in "ab":
        for a in "ab":
            w = np.ones(len(games))
            g = games.copy()
            for s, c in (("home", h), ("away", a)):
                pa = side[s].pa.to_numpy()
                w = w * (pa if c == "a" else 1 - pa)
                g[f"{s}_starter_id"] = pd.array([None if i == -1 else i for i in side[s][c]], "Int64")
            out += w * model_chances(g, tg, gg)
    return out


def best_opener(d) -> pd.DataFrame:
    """Decimal opening prices rebuilt so the two sides add up to 103.2%, standing in for the best US price."""
    h, a = d.open_home.map(_prob), d.open_away.map(_prob)
    f = (BEST_TOTAL - 1) / (h + a - 1)
    return pd.DataFrame(dict(home=1 / (d.open + (h - d.open) * f), away=1 / (1 - d.open + (a - 1 + d.open) * f)))


def fit_move(d, x):
    m = _logit(d.close.to_numpy()) - _logit(d.open.to_numpy())
    return np.linalg.lstsq(np.column_stack([np.ones(len(d)), d[x]]), m, rcond=None)[0]


def predicted_close(d, x, b):
    return 1 / (1 + np.exp(-(_logit(d.open.to_numpy()) + np.column_stack([np.ones(len(d)), d[x]]) @ b)))


def bets(d, pc) -> pd.DataFrame:
    """Bets at the rebuilt opener whenever the predicted close makes them worth more than they cost."""
    pr, out = best_opener(d), []
    for s, q, c, w in (("home", pc, d.close, d.home_win), ("away", 1 - pc, 1 - d.close, ~d.home_win)):
        o = pd.DataFrame(dict(season=d.season, day=d.game_date, side=s, ev=q * pr[s] - 1, clv=pr[s] * c - 1, units=np.where(w, pr[s] - 1, -1.0)))
        out.append(o[o.ev > 0])
    return pd.concat(out)


def line(b, games, level=95) -> str:
    if len(b) < 5:
        return f"{len(b)} bets"
    r, g = np.random.default_rng(57), [x.clv.to_numpy() for _, x in b.groupby("day")]
    m = [np.concatenate([g[i] for i in r.integers(0, len(g), len(g))]).mean() for _ in range(3000)]
    lo, hi = np.percentile(m, [(100 - level) / 2, (100 + level) / 2])
    return (f"{len(b)} bets ({len(b) / games * 1312:.0f} a season), claimed EV {b.ev.mean():+.2%}, CLV {b.clv.mean():+.2%} ({lo:+.2%} to "
            f"{hi:+.2%}), beat close {(b.clv > 0).mean():.0%}, return {b.units.mean():+.1%}")


def standard_test(d, x, check=False, level=95):
    """D59's standard test. d = games with open, close and the input columns x."""
    b0, chk = d[d.season.isin(BUILD)], d[~d.season.isin(BUILD)]
    coef = fit_move(b0, x)
    move = np.column_stack([np.ones(len(b0)), b0[x]]) @ coef
    print("coefficients:", dict(zip(["const", *x], coef.round(4))), f"| predicted move sd {move.std() * 25:.2f} points")
    parts = [bets(g, predicted_close(g, x, fit_move(b0[b0.season != y], x))) for y, g in b0.groupby("season")]
    print("build:", line(pd.concat(parts), len(b0)))
    if check:
        print("CHECK:", line(bets(chk, predicted_close(chk, x, coef)), len(chk), level))


def form(tg) -> pd.DataFrame:
    """Average goal difference over each team's last 10 games before this one, same season."""
    t = tg.sort_values("game_date", kind="stable")
    diff = (t.goals_for - t.goals_against).astype(float)
    t = t.assign(form=diff.groupby([t.team, t.season]).transform(lambda v: v.shift().rolling(10, min_periods=3).mean()).fillna(0.0))
    return t[["game_id", "team", "form"]]


def inputs() -> pd.DataFrame:
    """The study's games with every input of ideas 2 and 3 (saved, because pricing takes a while)."""
    path = settings.WORK_DIR / "edge_search_games.parquet"
    if path.exists():
        return pd.read_parquet(path)
    d = pd.read_parquet("edge_shrink/edge_shrink_games.parquet")
    games, tg, gg = load_games()
    st = starter_chances(gg)
    late = st[st.season.between(2023, 2026)]
    print(f"likelier goalie started: {np.where(late.pa >= .5, late.a, late.b).__eq__(late.real).mean():.1%} of {len(late)} team games")
    d = d.merge(pd.DataFrame(dict(game_id=games.game_id, p_mix=mixed_chance(games, tg, gg, st))), on="game_id")
    f = form(tg)
    for s in ("home", "away"):
        d = d.merge(f.rename(columns={"team": s, "form": f"{s}_form"}), on=["game_id", s], how="left")
    d["gap"] = _logit(d.p_mix) - _logit(d.open)
    d["form"] = (d.home_form - d.away_form).fillna(0.0)
    d["home_tired"] = (d.home_b2b.astype(bool) & ~d.away_b2b.astype(bool)).astype(float)
    d["away_tired"] = (d.away_b2b.astype(bool) & ~d.home_b2b.astype(bool)).astype(float)
    d.to_parquet(path)
    return d


IDEAS = {"0": ["gap0"], "2": ["gap"], "3": ["gap", "form", "home_tired", "away_tired"]}   # 0 = today's model, for comparison

if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--idea", required=True, choices=IDEAS)
    a.add_argument("--check", action="store_true")
    a.add_argument("--level", type=float, default=95)
    v = a.parse_args()
    d = inputs()
    d["gap0"] = _logit(d.p) - _logit(d.open)
    standard_test(d, IDEAS[v.idea], v.check, v.level)
