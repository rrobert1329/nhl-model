"""Who starts in goal tonight? Gives each goalie of a team a chance to start, from the team's earlier games only (D58).
candidates() lists the possible starters of every team-game with the facts about each; fit() learns the weights from past
games; chances() turns facts and weights into chances that add to 100% for each team-game.
"""
from collections import Counter, defaultdict, deque

import numpy as np
import pandas as pd
from scipy.optimize import minimize

OTHER = -1                       # "somebody else": a goalie who has not played for the team lately
WINDOW, REST_CAP, HALF_LIFE, RIDGE = 25, 30, 15.0, 0.001   # fixed in D58
FEATURES = ["share10", "faded40", "last", "last_two", "yesterday", "log_rest", "idle10", "tomorrow_share", "quality",
            "other", "other_early"]
FADE = 0.5 ** (np.arange(40) / HALF_LIFE)


def _facts(starts, played, day, tomorrow, early, quality, home_of, team, hide):
    """One row of facts per possible starter. starts = [(day, goalie)], played = [set of goalies] per game, oldest first."""
    if hide:                     # drop games on the day before: what is known the evening before
        while starts and (day - starts[-1][0]).days <= hide:
            starts, played = starts[:-1], played[:-1]
    who = [g for _, g in starts][::-1]                       # newest first
    rows = []
    for g in sorted(set().union(*played[-WINDOW:])) if played else []:
        if home_of.get(g) != team:
            continue
        mine = np.array([x == g for x in who[:40]])
        rest = next((min((day - d).days, REST_CAP) for d, x in reversed(starts) if x == g), REST_CAP)
        share = mine[:10].mean()
        rows.append((g, share, (mine * FADE[:len(mine)]).sum() / FADE[:len(mine)].sum(), mine[0], mine[:2].all() and len(mine) > 1,
                     mine[0] and (day - starts[-1][0]).days == 1, np.log(rest), not any(g in p for p in played[-10:]),
                     tomorrow * share, quality(g), 0, 0))
    return rows + [(OTHER,) + (0,) * 9 + (1, early)]


def candidates(starters: pd.DataFrame, goalie_games: pd.DataFrame, quality_k: float, half_life: float, hide_days=0) -> pd.DataFrame:
    """starters = game_id, season, game_date, team, starter_id for every regular-season team-game (missing id = not played
    or not known yet). goalie_games = regular-season goalie rows. Every fact uses games on earlier dates only."""
    s = starters.assign(day=pd.to_datetime(starters.game_date)).sort_values(["day", "game_id"], kind="stable")
    gg = goalie_games.assign(day=pd.to_datetime(goalie_games.game_date), saved=goalie_games.xg_against - goalie_games.goals_against)
    in_net = gg.groupby(["game_id", "team"]).goalie_id.agg(set).to_dict()
    gg_days = {d: g for d, g in gg.groupby("day")}
    playing = set(zip(s.team, s.day))
    starts, played = defaultdict(lambda: deque(maxlen=60)), defaultdict(lambda: deque(maxlen=60))
    n, home_of, sums = Counter(), {}, defaultdict(lambda: (0.0, 0.0))
    decay, one, out = 0.5 ** (1 / half_life), pd.Timedelta(days=1), []
    quality = lambda g: sums[g][0] / (sums[g][1] + quality_k)
    for day in sorted(set(s.day) | set(gg_days)):
        today = s[s.day == day] if day in s.day.values else s[:0]
        for r in today.itertuples():
            for row in _facts(list(starts[r.team]), list(played[r.team]), day, (r.team, day + one) in playing,
                              n[r.team, r.season] < 5, quality, home_of, r.team, hide_days):
                out.append((r.game_id, r.season, day, r.team, r.starter_id, *row))
        for r in today.itertuples():
            n[r.team, r.season] += 1
            if not pd.isna(r.starter_id):
                starts[r.team].append((day, int(r.starter_id)))
                played[r.team].append(in_net.get((r.game_id, r.team), set()) | {int(r.starter_id)})
                home_of[int(r.starter_id)] = r.team
        for r in gg_days.get(day, gg[:0]).itertuples():
            a, b = sums[r.goalie_id]
            sums[r.goalie_id], home_of[r.goalie_id] = (a * decay + r.saved, b * decay + r.xg_against), r.team
    c = pd.DataFrame(out, columns=["game_id", "season", "game_date", "team", "starter_id", "goalie_id", *FEATURES])
    c[FEATURES] = c[FEATURES].astype(float)
    c["starter_id"] = pd.array(c.starter_id, "Int64")
    known = c.starter_id.notna()
    hit = (c.goalie_id == c.starter_id).fillna(False).astype(bool)
    listed = hit.groupby([c.game_id, c.team]).transform("any")
    c["y"] = (hit | (known & ~listed & (c.goalie_id == OTHER))).astype(float)
    return c


def _groups(c):
    return (c.game_id.astype(str) + c.team).factorize()[0]


def _softmax(score, g):
    e = np.exp(score - pd.Series(score).groupby(g).transform("max").to_numpy())
    return e / np.bincount(g, e)[g]


def fit(c: pd.DataFrame) -> dict:
    """The weights that make the real starters most likely (conditional logit with a small ridge penalty)."""
    x, g, y = c[FEATURES].to_numpy(), _groups(c), c.y.to_numpy()
    sd = x.std(0)
    sd[sd == 0] = 1.0
    z, n = x / sd, g.max() + 1

    def loss(b):
        p = _softmax(z @ b, g)
        return -(y * np.log(np.maximum(p, 1e-12))).sum() / n + RIDGE * (b @ b), z.T @ (p - y) / n + 2 * RIDGE * b

    return dict(zip(FEATURES, (minimize(loss, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B").x / sd).tolist()))


def chances(c: pd.DataFrame, weights: dict) -> np.ndarray:
    """Chance to start for every row of c."""
    return _softmax(c[FEATURES].to_numpy() @ np.array([weights[f] for f in FEATURES]), _groups(c))
