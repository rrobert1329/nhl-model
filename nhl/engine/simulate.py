"""Game simulator: turns each team's expected goals into a full spread of final scores, minute by minute.
Plays every game thousands of times with score effects, pulled goalies, 3-on-3 overtime and the shootout.

How one simulated game works (all games and all copies run side by side as numpy arrays):
- Regulation is 60 one-minute steps. A team's normal scoring rate is its expected goals / 60 per minute.
- Each minute the rate is multiplied by the score effect (teams that trail push and score a bit more; teams that
  lead sit back). In the last 5 minutes, a team trailing by 1-3 has its goalie out that minute with chance
  `pull_share[deficit][minutes_left]`, drawn fresh each minute (an approximation: a real pull lasts until a goal).
  While the goalie is out, the trailing team's rate is x en_goal_for_mult and the leader's x en_goal_against_mult.
- Each minute, each team's goals are a random Poisson count with that minute's rate as its average (usually 0,
  sometimes 1, rarely 2). The score and the pulled-goalie state update after the minute.
- Tied after 60: up to 5 one-minute steps of 3-on-3 overtime at rate x ot_goal_rate; the first goal wins.
  Optional `ot_edge` k (default 1) pulls both overtime rates toward their average: k=0 makes overtime a coin flip.
  Still tied: a shootout the home team wins with chance shootout_home_win; the winner gets +1 goal, as the NHL
  records it, so final scores and totals match the official ones.
"""
from dataclasses import dataclass

import numpy as np

MAX_GOALS = 10  # score grid index 10 means "10 or more"


@dataclass
class SimResult:
    score_probs: np.ndarray            # games x 11 x 11: chance of each final score [home, away]
    p_home_win: np.ndarray             # per game, after OT and shootout
    p_ot: np.ndarray                   # chance the game reaches overtime
    p_home_cover_minus_1_5: np.ndarray  # home wins by 2 or more
    p_away_cover_plus_1_5: np.ndarray   # 1 - the above
    p_en_goal: np.ndarray              # chance the leading team scores into an empty net at least once


def remove_en(xg: np.ndarray, sim: dict) -> np.ndarray:
    """Takes the average empty-net goals out of a team's expected goals (both per 60 minutes), floor 0.5.
    The ratings count empty-net goals and the simulator adds them again, so Task 7 calls this before simulate()."""
    return np.maximum(np.asarray(xg, float) - sim["en_offset"], 0.5)


def simulate(home_xg: np.ndarray, away_xg: np.ndarray, sim: dict, n_sims: int, seed: int) -> SimResult:
    rng = np.random.default_rng(seed)
    lam_h = np.asarray(home_xg, float)[:, None] / 60.0  # goals per minute, shape games x 1
    lam_a = np.asarray(away_xg, float)[:, None] / 60.0
    n = lam_h.shape[0]
    se = np.array([sim["score_effect"][str(k)] for k in range(-3, 4)])  # index = lead + 3
    pull = np.zeros((4, 6))  # [deficit, minutes_left]; deficit 0 and 4+ never pull
    for d in (1, 2, 3):
        for m in range(1, 6):
            pull[d, m] = sim["pull_share"][str(d)][str(m)]
    en_for, en_against = sim["en_goal_for_mult"], sim["en_goal_against_mult"]

    hg = np.zeros((n, n_sims), np.int16)
    ag = np.zeros((n, n_sims), np.int16)
    en_goal = np.zeros((n, n_sims), bool)
    for minute in range(60):
        diff = hg - ag
        lead = np.clip(diff, -3, 3) + 3
        mh, ma = se[lead], se[6 - lead]
        left = 60 - minute
        if left <= 5:
            deficit = np.minimum(np.abs(diff), 3) * (np.abs(diff) <= 3)
            out = rng.random((n, n_sims)) < pull[deficit, left]
            home_out, away_out = out & (diff < 0), out & (diff > 0)
            mh = mh * np.where(home_out, en_for, np.where(away_out, en_against, 1.0))
            ma = ma * np.where(away_out, en_for, np.where(home_out, en_against, 1.0))
        h_scores = rng.poisson(lam_h * mh)
        a_scores = rng.poisson(lam_a * ma)
        if left <= 5:
            en_goal |= out & (((h_scores > 0) & (diff > 0)) | ((a_scores > 0) & (diff < 0)))  # leader scores, other net empty
        hg += h_scores.astype(np.int16)
        ag += a_scores.astype(np.int16)

    went_ot = hg == ag
    # Overtime: sudden death. Chance of any goal in a minute, then whose it is, in proportion to the two rates.
    ot = sim["ot_goal_rate"]
    p_goal = -np.expm1(-(lam_h + lam_a) * ot)
    p_home_goal = np.divide(lam_h, lam_h + lam_a, out=np.full_like(lam_h, 0.5), where=(lam_h + lam_a) > 0)
    # ot_edge k: each rate is pulled toward the pair's average (k=1 today's model, 0 = a coin flip). The two rates
    # still add up to the same total, so only the home share of a goal changes: k*share + (1-k)*0.5.
    k = sim.get("ot_edge", 1.0)
    p_home_goal = k * p_home_goal + (1 - k) * 0.5
    open_ = went_ot.copy()
    for _ in range(5):
        scored = open_ & (rng.random((n, n_sims)) < p_goal)
        home = rng.random((n, n_sims)) < p_home_goal
        hg += scored & home
        ag += scored & ~home
        open_ &= ~scored
    # Shootout for games still tied: winner +1.
    home_so = rng.random((n, n_sims)) < sim["shootout_home_win"]
    hg += open_ & home_so
    ag += open_ & ~home_so

    h, a = np.minimum(hg, MAX_GOALS), np.minimum(ag, MAX_GOALS)
    cell = (np.arange(n)[:, None] * 121 + h * 11 + a).ravel()
    probs = np.bincount(cell, minlength=n * 121).reshape(n, 11, 11) / n_sims
    cover = ((hg - ag) >= 2).mean(axis=1)
    return SimResult(probs, (hg > ag).mean(axis=1), went_ot.mean(axis=1), cover, 1 - cover, en_goal.mean(axis=1))
