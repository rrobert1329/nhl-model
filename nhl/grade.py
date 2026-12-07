"""Scoring math for Phase 3: log loss (how good the chances are), a paired bootstrap against a baseline,
calibration checks (are the chances honest?) and a table of 5-point bins. numpy and pandas only.
"""
import numpy as np
import pandas as pd

EPS = 1e-6


def log_loss(p, y) -> float:
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, bool).astype(float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _check(*arrays):
    """Refuse empty, mismatched-length or non-finite inputs (a silent NaN would quietly corrupt the grade)."""
    arrs = [np.asarray(a, float) for a in arrays]
    if arrs[0].size == 0 or any(a.shape != arrs[0].shape for a in arrs) or not all(np.isfinite(a).all() for a in arrs):
        raise ValueError("inputs must be non-empty, the same length, and free of NaN/inf")


def bootstrap_share_better(p_model, p_base, y, n=10_000, seed=20261207) -> float:
    """Share of resamples of the games where the model's log loss is lower. Ties count as not better."""
    _check(p_model, p_base, y)
    p_model, p_base = (np.clip(np.asarray(a, float), EPS, 1 - EPS) for a in (p_model, p_base))
    y = np.asarray(y, bool).astype(float)
    # Per-game loss difference (baseline minus model); the same resampled games are used for both.
    diff = -(y * np.log(p_base) + (1 - y) * np.log(1 - p_base)) + (y * np.log(p_model) + (1 - y) * np.log(1 - p_model))
    rng = np.random.default_rng(seed)
    chunk = max(1, 2_000_000 // len(diff))
    better, done = 0, 0
    while done < n:
        k = min(chunk, n - done)
        idx = rng.integers(0, len(diff), size=(k, len(diff)))
        better += int((diff[idx].sum(axis=1) > 0).sum())
        done += k
    return better / n


def calibration_checks(p, y) -> dict:
    """Level: do predicted and actual home wins add up (|z| <= 1.96)? Slope: logistic fit of y on logit(p);
    honest chances give a slope of 1, so 1 must sit inside slope +- 1.96 se."""
    _check(p, y)
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, bool).astype(float)
    level_z = float((y.sum() - p.sum()) / np.sqrt((p * (1 - p)).sum()))
    X = np.column_stack([np.ones_like(p), np.log(p / (1 - p))])
    b = np.zeros(2)
    for _ in range(25):  # Newton-Raphson
        q = 1 / (1 + np.exp(-X @ b))
        H = X.T @ (X * (q * (1 - q))[:, None])
        step = np.linalg.solve(H, X.T @ (y - q))
        b += step
        if np.abs(step).max() < 1e-10:
            break
    q = 1 / (1 + np.exp(-X @ b))
    se = float(np.sqrt(np.linalg.inv(X.T @ (X * (q * (1 - q))[:, None]))[1, 1]))
    slope = float(b[1])
    low, high = slope - 1.96 * se, slope + 1.96 * se
    slope_ok, level_ok = bool(low <= 1 <= high), bool(abs(level_z) <= 1.96)
    return dict(slope=slope, slope_low=low, slope_high=high, level_z=level_z,
                slope_ok=slope_ok, level_ok=level_ok, passed=slope_ok and level_ok)


def bins_table(p, y, width=0.05) -> pd.DataFrame:
    """Games grouped by predicted chance in bins of `width`; empty bins skipped. luck_band = normal-luck wiggle room."""
    _check(p, y)
    d = pd.DataFrame({"p": np.asarray(p, float), "y": np.asarray(y, bool).astype(float)})
    d["bin"] = np.floor(d.p / width + 1e-9).astype(int)
    rows = []
    for k, b in d.groupby("bin"):
        avg, act = b.p.mean(), b.y.mean()
        rows.append(dict(low=k * width, high=(k + 1) * width, games=len(b), avg_predicted=avg, actual=act,
                         gap=act - avg, luck_band=1.96 * np.sqrt(avg * (1 - avg) / len(b))))
    return pd.DataFrame(rows)
