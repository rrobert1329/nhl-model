"""Score-first model (D54): one table per game with the chance of every score after 60 minutes. Moneyline, puck line
and total are all sums of cells of that table, so they can never disagree with each other.

How it works:
- `regulation_table` follows the simulator's rules (one-minute steps, score effects, pulled goalies) but adds up the
  chances exactly instead of playing random copies, so there is no random noise.
- `adjusted_goals` moves the ratings' expected goals first: total goals and the gap between the teams are each pulled
  toward the league's usual value. `price_tables` then averages over what the team ratings could really be.
- Overtime is a separate piece. `overtime_home_chance` is today's rule and only stands in until its own model exists.
Not used by the daily card. Settings: nhl/params/score.json.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from nhl.engine.simulate import MAX_GOALS, remove_en

N = MAX_GOALS + 1                    # 0..9 goals and "10 or more"
PARAMS_PATH = Path(__file__).resolve().parents[1] / "params" / "score.json"
BANDS = (40, 55, 60)                 # score effects are measured for minutes 1-40, 41-55 and 56-60
KMAX = 3                             # goals by one team in one minute: 0, 1, 2, "3 or more"
_LEAD = np.subtract.outer(np.arange(N), np.arange(N))  # home goals - away goals, per cell
_NODES, _WEIGHTS = np.polynomial.hermite_e.hermegauss(5)
_WEIGHTS = _WEIGHTS / _WEIGHTS.sum()
# every setting at "off": the table then equals today's simulator
OFF = dict(tie=1.0, total_level=1.0, total_keep=1.0, sigma0=0.0, sigma_k=20.0, gap_early=1.0, gap_late=1.0)


def load_params() -> dict:
    return json.loads(PARAMS_PATH.read_text())


def _band_rows(sim: dict) -> list:
    """Score effects per time band; today's sim.json has one set for the whole game."""
    return sim.get("score_effect_bands") or [sim["score_effect"]] * len(BANDS)


def _by_deficit(x) -> dict:
    return x if isinstance(x, dict) else {str(d): x for d in (1, 2, 3)}


def _pmf(rate):
    """Chances of 0, 1, 2 and 3-or-more goals in a minute."""
    p0 = np.exp(-rate)
    p1, p2 = p0 * rate, p0 * rate ** 2 / 2
    return [p0, p1, p2, 1 - p0 - p1 - p2]


def regulation_table(home_xg, away_xg, sim: dict, no_en_goal: bool = False) -> np.ndarray:
    """games x 11 x 11: chance of each score after 60 minutes [home, away], ties included.
    home_xg / away_xg are per 60 minutes with empty-net goals already taken out (remove_en).
    no_en_goal=True keeps only games where no leader scores into an empty net (their sum is that chance)."""
    lam_h = np.asarray(home_xg, float)[:, None, None] / 60
    lam_a = np.asarray(away_xg, float)[:, None, None] / 60
    lead3 = np.clip(_LEAD, -3, 3)
    en_for, en_against = _by_deficit(sim["en_goal_for_mult"]), _by_deficit(sim["en_goal_against_mult"])
    look = lambda d: np.array([[d.get(str(abs(x)), 1.0) for x in row] for row in _LEAD])  # by goal difference
    m_for, m_against = look(en_for), look(en_against)
    p = np.zeros((len(lam_h), N, N))
    p[:, 0, 0] = 1.0
    last_band, normal = None, None
    for minute in range(60):
        band = next(i for i, b in enumerate(BANDS) if minute < b)
        if band != last_band:
            se = _band_rows(sim)[band]
            mh = np.vectorize(lambda x: se[str(x)])(lead3)
            ma = np.vectorize(lambda x: se[str(-x)])(lead3)
            normal = (_pmf(lam_h * mh), _pmf(lam_a * ma))
            last_band = band
        left = 60 - minute
        branches = [(1.0, *normal)]
        if left <= 5:
            out = look({d: v[str(left)] for d, v in sim["pull_share"].items()})
            out = np.where((_LEAD == 0) | (np.abs(_LEAD) > 3), 0.0, out)
            kh = _pmf(lam_h * mh * np.where(_LEAD < 0, m_for, m_against))
            ka = _pmf(lam_a * ma * np.where(_LEAD > 0, m_for, m_against))
            if no_en_goal:  # the leader's goals while the other net is empty are left out
                kh = [kh[0]] + [np.where(_LEAD > 0, 0.0, k) for k in kh[1:]]
                ka = [ka[0]] + [np.where(_LEAD < 0, 0.0, k) for k in ka[1:]]
            branches = [(1.0 - out, *normal), (out, kh, ka)]
        new = np.zeros((len(p), N + KMAX, N + KMAX))
        for share, kh, ka in branches:
            q = p * share
            for i in range(KMAX + 1):
                qi = q * kh[i]
                for j in range(KMAX + 1):
                    new[:, i:i + N, j:j + N] += qi * ka[j]
        new[:, N - 1] += new[:, N:].sum(axis=1)          # 10 or more
        new[:, :, N - 1] += new[:, :, N:].sum(axis=2)
        p = new[:, :N, :N]
    return p


def adjusted_goals(home_xg, away_xg, league_goals, neutral, game_date, sim: dict, sp: dict, home_ice: float):
    """The ratings' expected goals after D54 pieces B and D. league_goals = the league's running goals per team per 60.
    Total: level x L x (T / L)^keep. Gap: log(home / away) pulled toward the usual home edge (0 at a neutral rink)."""
    h, a = remove_en(home_xg, sim), remove_en(away_xg, sim)
    total, gap = h + a, np.log(h / a)
    usual = 2 * remove_en(league_goals, sim)
    total = sp["total_level"] * usual * (total / usual) ** sp["total_keep"]
    edge = np.where(np.asarray(neutral, bool), 0.0, 2 * home_ice)
    early = pd.to_datetime(pd.Series(list(game_date))).dt.month.isin([10, 11]).to_numpy()
    gap = edge + np.where(early, sp["gap_early"], sp["gap_late"]) * (gap - edge)
    home = total / (1 + np.exp(-gap))
    return home, total - home


def rate_sd(home_played, away_played, sp: dict) -> np.ndarray:
    """How unsure we are of one side's scoring rate (log scale): one team's attack error plus the other's defence
    error, each sigma0 x sqrt(k / (k + games played this season))."""
    k = sp["sigma_k"]
    var = lambda n: sp["sigma0"] ** 2 * k / (k + np.asarray(n, float))
    return np.sqrt(var(home_played) + var(away_played))


def weight_ties(p, w: float) -> np.ndarray:
    """Multiply the chance of being tied after 60 minutes by w (piece A2); the rest is scaled to add up to 1."""
    p = p * np.where(_LEAD == 0, w, 1.0)
    return p / p.sum(axis=(1, 2), keepdims=True)


def price_tables(home, away, sd, sim: dict, sp: dict, table=regulation_table) -> np.ndarray:
    """The final 60-minute table: the average over 5 x 5 values of the two sides' true rates, spread by `sd` and
    centred so the average rate does not move."""
    home, away, sd = (np.asarray(x, float) for x in (home, away, sd))
    if not sd.any():
        return weight_ties(table(home, away, sim), sp["tie"])
    out = 0.0
    for zi, wi in zip(_NODES, _WEIGHTS):
        for zj, wj in zip(_NODES, _WEIGHTS):
            shift = lambda z: np.exp(sd * z - sd ** 2 / 2)
            out = out + wi * wj * table(home * shift(zi), away * shift(zj), sim)
    return weight_ties(out, sp["tie"])


def overtime_home_chance(home, away, sim: dict) -> np.ndarray:
    """STAND-IN until the overtime model exists: chance the home team wins a game tied after 60 minutes, by today's
    rule (five minutes of 3-on-3, then a flat shootout)."""
    rate = (np.asarray(home, float) + away) / 60 * sim["ot_goal_rate"]
    k = sim.get("ot_edge", 1.0)
    share = k * home / (np.asarray(home, float) + away) + (1 - k) * 0.5
    scored = 1 - np.exp(-5 * rate)
    return scored * share + (1 - scored) * sim["shootout_home_win"]


def three_way(p) -> np.ndarray:
    """games x 3: home ahead, tied, away ahead after 60 minutes."""
    return np.column_stack([p[:, _LEAD > 0].sum(1), p[:, _LEAD == 0].sum(1), p[:, _LEAD < 0].sum(1)])


def home_win(p, ot_home) -> np.ndarray:
    """Final win chance = ahead after 60 + tied x wins after that."""
    w = three_way(p)
    return w[:, 0] + w[:, 1] * ot_home


def total_chances(p, line: float) -> tuple:
    """(over, push, under) for a full-game total. A tie after 60 always ends with exactly one more goal, whoever
    scores it, so no overtime model is needed. Lines above 10 are refused (the table stops at 10 per team)."""
    if line >= MAX_GOALS:
        raise ValueError(f"line {line} is beyond the table")
    total = np.add.outer(np.arange(N), np.arange(N)) + (_LEAD == 0)
    return tuple(p[:, m].sum(1) for m in (total > line, total == line, total < line))


def home_covers_minus_1_5(p) -> np.ndarray:
    """Home wins by 2 or more (an overtime win is always by 1)."""
    return p[:, _LEAD >= 2].sum(1)
