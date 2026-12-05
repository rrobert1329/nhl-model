"""Fast home-win chance from each side's expected goals (per 60 minutes).
This is a quick approximation used ONLY while tuning the ratings; the minute-by-minute simulator replaces it later.
"""
from math import factorial

import numpy as np

MAX_GOALS = 25  # chance of either side scoring more than this in regulation is negligible


def home_win_prob(home_xg: np.ndarray, away_xg: np.ndarray) -> np.ndarray:
    """Chance the home team wins. Regulation goals for each side are independent Poisson counts with these means.
    Home wins if ahead after regulation; a regulation tie (OT/shootout) goes home's way in proportion to its share
    of the two scoring rates, home_xg / (home_xg + away_xg)."""
    h = np.asarray(home_xg, dtype=float)[:, None]
    a = np.asarray(away_xg, dtype=float)[:, None]
    k = np.arange(MAX_GOALS + 1)
    fact = np.array([factorial(int(i)) for i in k], dtype=float)
    ph = h ** k * np.exp(-h) / fact            # chance home scores exactly k, one row per game
    pa = a ** k * np.exp(-a) / fact
    away_below = np.cumsum(pa, axis=1) - pa    # chance away scores fewer than k
    ahead = (ph * away_below).sum(axis=1)
    tie = (ph * pa).sum(axis=1)
    return ahead + tie * h[:, 0] / (h[:, 0] + a[:, 0])
