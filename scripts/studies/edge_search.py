"""Edge search (D59): the standard test for ideas that should predict how a moneyline moves from open to close, and the
inputs of ideas 2 and 3. Rules and results: docs/edge_search_log.md. Needs edge_shrink's saved games.
Usage: python -m scripts.studies.edge_search --idea 2|3 [--check]   (--check uses up the idea's one look at the check games)
"""
import argparse
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from nhl import settings
from nhl.card.goalies import _starters
from nhl.card.odds import _prob
from nhl.card.plays import american_to_decimal
from nhl.engine.calibrate import _logit
from scripts.studies.edge_shrink import _get, load_games, model_chances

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


def real_opener(d) -> pd.DataFrame:
    """The bookmaker's actual opening prices as decimal odds."""
    return pd.DataFrame(dict(home=d.open_home.map(american_to_decimal), away=d.open_away.map(american_to_decimal)))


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


def bets(d, pc, bar=0.0, prices=best_opener) -> pd.DataFrame:
    """Bets at the opener (rebuilt, or real_opener from idea 8 on) whenever the predicted close makes them worth more than they cost."""
    pr, out = prices(d), []
    for s, q, c, w in (("home", pc, d.close, d.home_win), ("away", 1 - pc, 1 - d.close, ~d.home_win)):
        o = pd.DataFrame(dict(season=d.season, day=d.game_date, side=s, ev=q * pr[s] - 1, clv=pr[s] * c - 1, units=np.where(w, pr[s] - 1, -1.0)))
        out.append(o[o.ev > bar])
    return pd.concat(out)


def line(b, games, level=95) -> str:
    if len(b) < 5:
        return f"{len(b)} bets"
    r, g = np.random.default_rng(57), [x.clv.to_numpy() for _, x in b.groupby("day")]
    m = [np.concatenate([g[i] for i in r.integers(0, len(g), len(g))]).mean() for _ in range(3000)]
    lo, hi = np.percentile(m, [(100 - level) / 2, (100 + level) / 2])
    return (f"{len(b)} bets ({len(b) / games * 1312:.0f} a season), claimed EV {b.ev.mean():+.2%}, CLV {b.clv.mean():+.2%} ({lo:+.2%} to "
            f"{hi:+.2%}), beat close {(b.clv > 0).mean():.0%}, return {b.units.mean():+.1%}")


def standard_test(d, x, check=False, level=95, bars=(0.0,), prices=best_opener):
    """D59's standard test. d = games with open, close and the input columns x. The bar is the highest one that still gives 100 bets a
    season on the build seasons (the first one if none does)."""
    b0, chk = d[d.season.isin(BUILD)], d[~d.season.isin(BUILD)]
    coef = fit_move(b0, x)
    move = np.column_stack([np.ones(len(b0)), b0[x]]) @ coef
    print("coefficients:", dict(zip(["const", *x], coef.round(4))), f"| predicted move sd {move.std() * 25:.2f} points")
    pc = {y: predicted_close(g, x, fit_move(b0[b0.season != y], x)) for y, g in b0.groupby("season")}
    built = {bar: pd.concat([bets(g, pc[y], bar, prices) for y, g in b0.groupby("season")]) for bar in bars}
    bar = max([b for b in bars if len(built[b]) / len(b0) * 1312 >= 100], default=bars[0])
    for b, v in built.items():
        print(f"build, bar {b:.1%}{' (used)' if b == bar else ''}:", line(v, len(b0)))
    if check:
        print("CHECK:", line(bets(chk, predicted_close(chk, x, coef), bar, prices), len(chk), level))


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


def early_goalies(games, goalie_games) -> pd.DataFrame:
    """The likely starters judged from games two or more days old: most starts in the last 10, or his partner if the team
    played yesterday."""
    s = _starters(goalie_games).assign(day=lambda x: pd.to_datetime(x.game_date)).sort_values("day", kind="stable")
    by, out = {t: (g.day.to_numpy(), g.goalie_id.to_numpy()) for t, g in s.groupby("team")}, games.copy()
    for side in ("home", "away"):
        ids = []
        for team, day in zip(games[side], pd.to_datetime(games.game_date)):
            dates, who = by[team]
            n = np.searchsorted(dates, np.datetime64(day - pd.Timedelta(days=1)))
            c = pd.Series(who[max(0, n - 10):n]).value_counts()
            tired = n < len(dates) and dates[n] == np.datetime64(day - pd.Timedelta(days=1))
            ids.append(pd.NA if c.empty else c.index[1] if tired and len(c) > 1 else c.index[0])
        out[f"{side}_starter_id"] = pd.array(ids, "Int64")
    return out


def played_yesterday(m, tg):
    """Two columns of 0/1: home tired and visitor not; visitor tired and home not."""
    t = tg.assign(day=pd.to_datetime(tg.game_date))
    seen = set(zip(t.team, t.day))
    prev = pd.to_datetime(m.game_date) - pd.Timedelta(days=1)
    h, a = (np.array([(x, y) in seen for x, y in zip(m[s], prev)]) for s in ("home", "away"))
    return (h & ~a).astype(float), (a & ~h).astype(float)


def goalie_design(g, names, away=-1):
    """One column per goalie: 1 where he starts at home, `away` where he starts as the visitor."""
    x = np.zeros((len(g), len(names)))
    for side, sign in (("home", 1), ("away", away)):
        col = g[f"{side}_starter_id"].map(names)
        ok = col.notna().to_numpy()
        x[np.flatnonzero(ok), col[ok].astype(int)] += sign
    return x


def goalie_columns(past, likely, away=-1):
    """goalie_design for the past games and for the games to price, on the same goalies."""
    names = {v: i for i, v in enumerate(pd.unique(pd.concat([past.home_starter_id, past.away_starter_id]).dropna()))}
    return goalie_design(past, names, away), goalie_design(likely, names, away)


def market_rating(d, closes, tg, half_life=30, penalty=1.0, goalies=None) -> np.ndarray:
    """Closing log-odds each game should have, from closes of games two or more days before (idea 4). NaN with too little history.
    goalies = (starters of the past games, likely starters of d), each with home_starter_id and away_starter_id: adds a strength per
    goalie with three times the penalty (idea 8)."""
    m = closes.sort_values("game_date").reset_index(drop=True)
    teams = {t: i + 3 for i, t in enumerate(sorted(set(m.home) | set(m.away)))}

    def design(g):
        x = np.zeros((len(g), len(teams) + 3))
        x[:, 0], (x[:, 1], x[:, 2]) = 1, played_yesterday(g, tg)
        x[np.arange(len(g)), g.home.map(teams)] += 1
        x[np.arange(len(g)), g.away.map(teams)] -= 1
        return x
    mx, my, day = design(m), _logit(m.mkt_h.to_numpy()), m.game_date.to_numpy().astype("datetime64[D]").astype(int)
    dx, dd = design(d), pd.to_datetime(d.game_date).to_numpy().astype("datetime64[D]").astype(int)
    pen = [1e-6] * 3 + [penalty] * len(teams)
    if goalies is not None:
        past = m.merge(goalies[0], on="game_id", how="left", validate="one_to_one")
        gm, gd = goalie_columns(past, goalies[1])
        mx, dx = np.hstack([mx, gm]), np.hstack([dx, gd])
        pen += [3 * penalty] * gm.shape[1]
    pen = np.diag(pen)
    out = np.full(len(d), np.nan)
    for t in np.unique(dd):
        past = day <= t - 2
        w = 0.5 ** ((t - day[past]) / half_life)
        b = np.linalg.solve(mx[past].T @ (mx[past] * w[:, None]) + pen, mx[past].T @ (w * my[past]))
        now = dd == t
        k = m[past & (m.season == d.season[now].iloc[0]).to_numpy()]
        n = pd.concat([k.home, k.away]).value_counts()
        enough = np.minimum(d.home[now].map(n).fillna(0), d.away[now].map(n).fillna(0)).to_numpy() >= 5
        out[now] = np.where(enough, dx[now] @ b, np.nan)
    return out


def past_closes(d) -> pd.DataFrame:
    """Every closing price since 2019-20, with d's own closes for games the older table lacks."""
    c = pd.read_parquet(settings.WORK_DIR / "market_closes.parquet")[["game_id", "season", "game_date", "home", "away", "mkt_h"]]
    c = pd.concat([c, d.loc[~d.game_id.isin(c.game_id), ["game_id", "season", "game_date", "home", "away", "close"]].rename(columns={"close": "mkt_h"})])
    return c.assign(home=c.home.replace("ARI", "UTA"), away=c.away.replace("ARI", "UTA")).dropna().drop_duplicates("game_id")


def inputs4(d) -> pd.DataFrame:
    """Idea 4's inputs, all from games two or more days before."""
    path = settings.WORK_DIR / "edge_search_games4.parquet"
    if path.exists():
        return pd.read_parquet(path)
    games, tg, gg = load_games()
    d["mkt_gap"] = np.nan_to_num(market_rating(d, past_closes(d), tg) - _logit(d.open.to_numpy()))
    p = pd.DataFrame(dict(game_id=games.game_id, p_early=model_chances(early_goalies(games, gg), tg, gg, 1)))
    d = d.merge(p, on="game_id")
    d["gap"] = _logit(d.p_early) - _logit(d.open)
    t = tg.assign(day=pd.to_datetime(tg.game_date), diff=(tg.goals_for - tg.goals_against).astype(float)).sort_values("day")
    by = {k: (g.day.to_numpy(), g["diff"].to_numpy()) for k, g in t.groupby(["team", "season"])}

    def early_form(team, season, day):
        days, v = by.get((team, season), (np.array([], "datetime64[ns]"), np.array([])))
        v = v[:np.searchsorted(days, np.datetime64(day - pd.Timedelta(days=1)))][-10:]
        return v.mean() if len(v) >= 3 else 0.0
    h, a = ([early_form(x, s, y) for x, s, y in zip(d[k], d.season, d.game_date)] for k in ("home", "away"))
    d["form"] = np.array(h) - np.array(a)
    d["home_tired"], d["away_tired"] = played_yesterday(d, tg)
    d.to_parquet(path)
    return d


SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/summary"


def ice_times(game) -> list:
    """(game_id, side, player, minutes) for every skater who played in one game, from ESPN's box score."""
    out = []
    for t in (_get(SUMMARY, dict(event=game.id)).get("boxscore") or {}).get("players", []):
        side = "home" if t.get("homeAway", {0: "away", 1: "home"}.get(t.get("displayOrder", 0) - 1)) == "home" else "away"
        for g in t["statistics"]:
            if g.get("name") not in ("forwards", "defenses", "skaters"):
                continue
            for a in g["athletes"]:
                m, sec = (a["stats"][g["labels"].index("TOI")].split(":") + ["0"])[:2] if a.get("stats") else ("0", "0")
                if int(m) * 60 + int(sec) > 0:
                    out.append((game.game_id, side, a["athlete"]["id"], int(m) + int(sec) / 60))
    return out


def missing_load(toi, d, total=False) -> np.ndarray:
    """Average minutes of the regulars who missed the team's latest game two or more days before; home minus visitor (idea 5),
    or both added (total, idea 9).
    toi: game_id, game_date, season, team, player, minutes."""
    by = {}
    for (team, season), g in toi.groupby(["team", "season"]):
        by[team, season] = [(day, dict(zip(x.player, x.minutes))) for (day, _), x in g.sort_values("game_date").groupby(["game_date", "game_id"])]

    def load(team, season, day):
        past = [p for t, p in by.get((team, season), []) if t <= day - pd.Timedelta(days=2)][-10:]
        n = pd.Series([p for g in past for p in g]).value_counts()
        return sum(np.mean([g[p] for g in past if p in g]) for p in n.index[n >= 5] if p not in past[-1]) if past else 0.0
    h, a = ([load(t, s, x) for t, s, x in zip(d[k], d.season, d.game_date)] for k in ("home", "away"))
    return np.array(h) + np.array(a) if total else np.array(h) - np.array(a)


def inputs5(d) -> pd.DataFrame:
    path = settings.WORK_DIR / "ice_times.parquet"
    if not path.exists():
        with ThreadPoolExecutor(12) as ex:
            r = [x for g in ex.map(ice_times, d[["game_id", "id"]].itertuples()) for x in g]
        pd.DataFrame(r, columns=["game_id", "side", "player", "minutes"]).to_parquet(path)
    t = pd.read_parquet(path).merge(d[["game_id", "season", "game_date", "home", "away"]], on="game_id")
    t["team"] = np.where(t.side == "home", t.home, t.away)
    print("skaters per team game:", t.groupby(["game_id", "side"]).size().describe()[["count", "min", "50%", "max"]].to_dict())
    d["load"] = missing_load(t, d)
    return d


def inputs7(d) -> pd.DataFrame:
    """Idea 7: three games in four nights (counting tonight), miles since the last game, time zones crossed; home minus visitor."""
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet", columns=["team", "game_date"])
    seen = set(zip(tg.team, pd.to_datetime(tg.game_date)))
    n = {k: np.array([sum((t, x - pd.Timedelta(days=i)) in seen for i in (1, 2, 3)) >= 2 for t, x in zip(d[k], d.game_date)], float)
         for k in ("home", "away")}
    d["dense"] = n["home"] - n["away"]
    d["miles"] = ((d.home_travel_miles - d.away_travel_miles) / 1000).fillna(0.0)
    d["zones"] = d.home_tz_jump.astype(float) - d.away_tz_jump.astype(float)   # a yes/no flag in the game table
    return d


def goalie_tables(d, c, games, gg):
    """(real starters of the past games c, likely starters of d) for the goalie-aware ratings."""
    s = _starters(gg).drop_duplicates(["game_id", "team"]).set_index(["game_id", "team"]).goalie_id
    real = pd.DataFrame({"game_id": c.game_id, **{f"{k}_starter_id": s.reindex(pd.MultiIndex.from_arrays([c.game_id, c[k]])).to_numpy()
                                                  for k in ("home", "away")}})
    e = early_goalies(games, gg)[["game_id", "home_starter_id", "away_starter_id"]]
    return real, d[["game_id"]].merge(e, on="game_id", how="left")


def past_moves(d, move, away=-1) -> np.ndarray:
    """Average open-to-close move over each team's last 10 games two or more days before, same season (idea 11): home plus
    `away` x visitor. move = each game's move as seen from the home side; `away` is also how the visitor sees it."""
    t = pd.concat([pd.DataFrame(dict(team=d.home, season=d.season, day=d.game_date, m=move)),
                   pd.DataFrame(dict(team=d.away, season=d.season, day=d.game_date, m=away * move))]).sort_values("day")
    by = {k: (g.day.to_numpy(), g.m.to_numpy()) for k, g in t.groupby(["team", "season"])}

    def mean(team, season, day):
        days, v = by[team, season]
        v = v[:np.searchsorted(days, np.datetime64(day - pd.Timedelta(days=1)))][-10:]
        return v.mean() if len(v) >= 3 else 0.0
    h, a = (np.array([mean(*k) for k in zip(d[s], d.season, d.game_date)]) for s in ("home", "away"))
    return h + away * a


def inputs8(d) -> pd.DataFrame:
    """Idea 8: the market gap again, from a rating that also gives each goalie a strength."""
    path = settings.WORK_DIR / "edge_search_games8.parquet"
    if not path.exists():
        games, tg, gg = load_games()
        c = past_closes(d)
        r = market_rating(d, c, tg, goalies=goalie_tables(d, c, games, gg))
        pd.DataFrame(dict(game_id=d.game_id, mkt_gap_g=np.nan_to_num(r - _logit(d.open.to_numpy())))).to_parquet(path)
    return d.merge(pd.read_parquet(path), on="game_id")


def coef_range(d, x, name, boot=1000, level=95):
    """The range of one input's coefficient on the build seasons, whole game days resampled."""
    b0 = d[d.season.isin(BUILD)].reset_index(drop=True)
    g, r = [np.asarray(v) for v in b0.groupby("game_date").indices.values()], np.random.default_rng(59)
    f = [fit_move(b0.iloc[np.concatenate([g[i] for i in r.integers(0, len(g), len(g))])], x)[1 + x.index(name)] for _ in range(boot)]
    return np.percentile(f, [(100 - level) / 2, (100 + level) / 2])


BARS = (0.0, 0.005, 0.01, 0.015, 0.02)
IDEAS = {"0": ["gap0"], "2": ["gap"], "3": ["gap", "form", "home_tired", "away_tired"],
         "4": ["mkt_gap", "gap", "form", "home_tired", "away_tired"], "5": ["mkt_gap", "gap", "form", "home_tired", "away_tired", "load"],
         "7": ["mkt_gap", "gap", "form", "home_tired", "away_tired", "load", "dense", "miles", "zones"],
         "8": ["mkt_gap_g", "gap", "form", "home_tired", "away_tired", "load"],
         "11": ["mkt_gap_g", "gap", "form", "home_tired", "away_tired", "load", "drift"],
         "4-": ["gap", "form", "home_tired", "away_tired"]}   # 0 = today's model, for comparison

if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--idea", required=True, choices=[i for i in IDEAS if i != "11"])
    a.add_argument("--check", action="store_true")
    a.add_argument("--level", type=float, default=95)
    v = a.parse_args()
    d = inputs()
    d["gap0"] = _logit(d.p) - _logit(d.open)
    old = v.idea in "023"
    d = d if old else inputs4(d)
    if v.idea in "578":
        d = inputs5(d)
    if v.idea == "8":
        d = inputs8(d)
        print("idea 5 at the same prices:")
        standard_test(d, IDEAS["5"], False, v.level, BARS, real_opener)
        print("idea 8:")
    if v.idea == "7":
        d = inputs7(d)
        for k in ("dense", "miles", "zones"):
            print(k, coef_range(d, IDEAS["7"], k, level=98.333).round(4))
    if v.idea == "5":
        print("load coefficient range:", coef_range(d, IDEAS["5"], "load").round(5))
    standard_test(d, IDEAS[v.idea], v.check, v.level, (0.0,) if old else BARS, real_opener if v.idea == "8" else best_opener)
