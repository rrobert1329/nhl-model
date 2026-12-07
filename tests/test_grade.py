"""Tests for nhl/grade.py: log loss, paired bootstrap, calibration checks and the bins table."""
import numpy as np
import pytest

from nhl import grade


def _logit(p):
    return np.log(p / (1 - p))


def _season(rng, n=3900):
    p_true = 1 / (1 + np.exp(-rng.normal(0.15, 0.35, n)))
    return p_true, rng.random(n) < p_true


def test_log_loss_known_value():
    assert grade.log_loss([0.5, 0.5], [1, 0]) == pytest.approx(np.log(2))


def test_bootstrap_identical_models_never_pass():
    rng = np.random.default_rng(1)
    p, y = _season(rng, 1000)
    assert grade.bootstrap_share_better(p, p, y, n=500) < 0.95


def test_bootstrap_clearly_better_model_passes():
    rng = np.random.default_rng(2)
    p, y = _season(rng, 3000)
    assert grade.bootstrap_share_better(p, np.full(3000, 0.545), y, n=2000) >= 0.99


def test_calibration_perfect_model_usually_passes():
    rng = np.random.default_rng(3)
    passes = sum(grade.calibration_checks(*_season(rng))["passed"] for _ in range(200))
    assert passes >= 170


def test_calibration_catches_overconfident():
    rng = np.random.default_rng(4)
    fails = 0
    for _ in range(200):
        p, y = _season(rng)
        p_bad = 1 / (1 + np.exp(-1.6 * _logit(p)))
        fails += not grade.calibration_checks(p_bad, y)["passed"]
    assert fails >= 180


def test_calibration_catches_level_shift():
    rng = np.random.default_rng(5)
    p, y = _season(rng)
    assert not grade.calibration_checks(p + 0.05, y)["level_ok"]


def test_bins_table_luck_band():
    t = grade.bins_table(np.full(100, 0.6), np.arange(100) < 60)
    assert len(t) == 1
    assert t.low[0] == pytest.approx(0.60)
    assert t.luck_band[0] == pytest.approx(0.096, abs=0.001)


def test_nan_empty_or_mismatched_inputs_raise():
    p, y = np.array([0.5, np.nan]), np.array([1, 0])
    for call in (lambda: grade.bootstrap_share_better(p, p, y, n=10), lambda: grade.calibration_checks(p, y),
                 lambda: grade.bins_table(p, y), lambda: grade.bins_table([], []),
                 lambda: grade.calibration_checks([0.5, 0.6], [1])):
        with pytest.raises(ValueError):
            call()
