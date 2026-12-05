"""Game simulator: turns each team's expected goals into a full spread of final scores, minute by minute.
Plays every game thousands of times with score effects, pulled goalies, 3-on-3 overtime and the shootout.

How one simulated game works (all games and all copies run side by side as numpy arrays):
- Regulation is 60 one-minute steps. A team's normal scoring rate is its expected goals / 60 per minute.
- Each minute the rate is multiplied by the score effect (teams that trail push and score a bit more; teams that
  lead sit back). In the last 5 minutes, a team trailing by 1-3 may pull its goalie; once out, it stays out until
  any goal (D41). The chance a pull starts in a minute is set so the share of nets out follows
  `pull_share[deficit][minutes_left]` when no goals are scored: (share now - share a minute earlier) / (1 - earlier).
  While the goalie is out, the trailing team's rate is x en_goal_for_mult and the leader's x en_goal_against_mult.
- Each minute, each team's goals are a random Poisson count with that minute's rate as its average (usually 0,
  sometimes 1, rarely 2). The score and the pulled-goalie state update after the minute.
- Tied after 60: up to 5 one-minute steps of 3-on-3 overtime at rate x ot_goal_rate; the first goal wins.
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


def _regulation(lam_h, lam_a, sim, rng, hg, ag, first_minute=0, log=None):
    """Plays regulation minutes first_minute..59, adding goals to hg/ag in place; returns who had an empty-net goal.
    Tests start it late from a set score and pass a list as `log` to see (minutes_left, home, away, net empty)."""
    se = np.array([sim["score_effect"][str(k)] for k in range(-3, 4)])  # index = lead + 3
    share = np.zeros((4, 7))  # [deficit, minutes_left]; deficit 0 and 4+ never pull; 6 left (before the window) = 0
    for d in (1, 2, 3):
        for m in range(1, 6):
            share[d, m] = sim["pull_share"][str(d)][str(m)]
    # D41: chance a pull starts this minute, among nets still in, so the share of nets out follows pull_share.
    prev, now = share[:, 2:], share[:, 1:-1]
    start = np.zeros((4, 6))
    start[:, 1:] = np.maximum(np.divide(now - prev, 1 - prev, out=(now >= 1).astype(float), where=prev < 1), 0)
    pulled = np.zeros(hg.shape, bool)  # the trailing team's goalie is out (reset by any goal)
    en_for, en_against = sim["en_goal_for_mult"], sim["en_goal_against_mult"]
    en_goal = np.zeros(hg.shape, bool)
    for minute in range(first_minute, 60):
        diff = hg - ag
        lead = np.clip(diff, -3, 3) + 3
        mh, ma = se[lead], se[6 - lead]
        left = 60 - minute
        if left <= 5:
            deficit = np.minimum(np.abs(diff), 3) * (np.abs(diff) <= 3)
            out = (pulled | (rng.random(hg.shape) < start[deficit, left])) & (deficit > 0)
            home_out, away_out = out & (diff < 0), out & (diff > 0)
            if log is not None:
                log.append((left, hg.copy(), ag.copy(), out))
            mh = mh * np.where(home_out, en_for, np.where(away_out, en_against, 1.0))
            ma = ma * np.where(away_out, en_for, np.where(home_out, en_against, 1.0))
        h_scores = rng.poisson(lam_h * mh)
        a_scores = rng.poisson(lam_a * ma)
        if left <= 5:
            en_goal |= out & (((h_scores > 0) & (diff > 0)) | ((a_scores > 0) & (diff < 0)))  # leader scores, other net empty
            pulled = out & (h_scores == 0) & (a_scores == 0)  # any goal puts the goalie back in
        hg += h_scores.astype(np.int16)
        ag += a_scores.astype(np.int16)
    return en_goal


def simulate(home_xg: np.ndarray, away_xg: np.ndarray, sim: dict, n_sims: int, seed: int) -> SimResult:
    rng = np.random.default_rng(seed)
    lam_h = np.asarray(home_xg, float)[:, None] / 60.0  # goals per minute, shape games x 1
    lam_a = np.asarray(away_xg, float)[:, None] / 60.0
    n = lam_h.shape[0]
    hg = np.zeros((n, n_sims), np.int16)
    ag = np.zeros((n, n_sims), np.int16)
    en_goal = _regulation(lam_h, lam_a, sim, rng, hg, ag)

    went_ot = hg == ag
    # Overtime: sudden death. Chance of any goal in a minute, then whose it is, in proportion to the two rates.
    ot = sim["ot_goal_rate"]
    p_goal = -np.expm1(-(lam_h + lam_a) * ot)
    p_home_goal = np.divide(lam_h, lam_h + lam_a, out=np.full_like(lam_h, 0.5), where=(lam_h + lam_a) > 0)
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
