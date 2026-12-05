import numpy as np

from nhl.engine.winprob import home_win_prob


def test_home_win_prob_symmetric():
    p = home_win_prob(np.array([3.0, 2.2]), np.array([3.0, 2.2]))
    assert np.allclose(p, 0.5)


def test_home_win_prob_monotonic():
    away = np.full(5, 3.0)
    p = home_win_prob(np.array([2.0, 2.5, 3.0, 3.5, 4.0]), away)
    assert np.all(np.diff(p) > 0)
    assert np.all((p > 0) & (p < 1))


def test_home_win_prob_matches_hand_value():
    # Both rates almost zero -> almost always 0-0 after regulation; the tie is split 1:3 by the rates.
    p = home_win_prob(np.array([1e-9]), np.array([3e-9]))
    assert np.isclose(p[0], 0.25)
