"""Tests for the final-chance shrink: identity at s=1, flat at s=0, and recovering a known s from synthetic games."""
import numpy as np

from nhl.engine.calibrate import fit_shrink, shrink


def test_shrink_identity_and_flat():
    p = np.array([0.2, 0.5, 0.7, 0.9])
    assert np.allclose(shrink(p, 1.0, 0.55), p)
    assert np.allclose(shrink(p, 0.0, 0.55), 0.55)


def test_fit_shrink_recovers_known_s():
    rng = np.random.default_rng(0)
    h = 0.55
    p = rng.uniform(0.2, 0.85, 5000)
    true = shrink(p, 0.8, h)
    y = (rng.random(5000) < true).astype(float)
    assert abs(fit_shrink(p, y, h) - 0.8) < 0.1
