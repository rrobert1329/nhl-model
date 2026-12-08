"""Final-chance shrink: pulls a win chance toward the league home win rate by a factor s (1 = no change).
fit_shrink finds the s that best fits real results (maximum likelihood, searched between 0.3 and 1.5)."""
import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

EPS = 1e-6


def _logit(p):
    return np.log(p / (1 - p))


def shrink(p: np.ndarray, s: float, home_rate: float) -> np.ndarray:
    """sigmoid(h + s * (logit(p) - h)), h = logit(home_rate); p is clipped away from 0 and 1 first."""
    h = _logit(home_rate)
    z = h + s * (_logit(np.clip(np.asarray(p, float), EPS, 1 - EPS)) - h)
    return 1 / (1 + np.exp(-z))


def fit_shrink(p: np.ndarray, y: np.ndarray, home_rate: float) -> float:
    """The s in [0.3, 1.5] with the lowest log loss on outcomes y (1 = home win)."""
    y = np.asarray(y, float)

    def loss(s):
        q = np.clip(shrink(p, s, home_rate), EPS, 1 - EPS)
        return -np.mean(y * np.log(q) + (1 - y) * np.log(1 - q))

    return float(minimize_scalar(loss, bounds=(0.3, 1.5), method="bounded").x)


def shrink_probs(p, game_date, sim) -> np.ndarray:
    """D43 piece (c): one shrink toward the home rate, s_early for Oct-Nov games, s_late otherwise.
    No-op if sim.json has no 'shrink' entry."""
    p = np.asarray(p, float)
    sh_ = sim.get("shrink")
    if not sh_:
        return p
    early = pd.to_datetime(pd.Series(list(game_date))).dt.month.isin([10, 11]).to_numpy()
    return shrink(p, np.where(early, sh_["s_early"], sh_["s_late"]), sh_["home_rate"])
