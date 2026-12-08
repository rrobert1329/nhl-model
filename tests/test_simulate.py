"""Tests for the minute-by-minute game simulator: repeatable, fair, sums to one, empty nets, overtime, speed."""
import copy
import time

import numpy as np

from nhl.engine.simulate import remove_en, simulate

# Round test values (not fitted ones), so every test has a known answer.
SIM = {
    "score_effect": {"-3": 1.1, "-2": 1.08, "-1": 1.05, "0": 1.0, "1": 0.95, "2": 0.93, "3": 0.9},
    "pull_share": {d: {m: v for m, v in zip(["1", "2", "3", "4", "5"], row)}
                   for d, row in {"1": [0.9, 0.6, 0.2, 0.05, 0.0], "2": [0.95, 0.8, 0.5, 0.2, 0.05],
                                  "3": [0.6, 0.5, 0.3, 0.1, 0.0]}.items()},
    "en_goal_for_mult": 2.0,
    "en_goal_against_mult": 6.0,
    "ot_goal_rate": 2.0,
    "shootout_home_win": 0.5,
    "en_offset": 0.15,
}


def _even(n, xg=3.0):
    return np.full(n, xg), np.full(n, xg)


def test_same_seed_same_result():
    h, a = np.array([3.2, 2.5]), np.array([2.7, 3.1])
    r1, r2 = simulate(h, a, SIM, 2000, seed=7), simulate(h, a, SIM, 2000, seed=7)
    assert np.array_equal(r1.score_probs, r2.score_probs) and np.array_equal(r1.p_home_win, r2.p_home_win)
    assert not np.array_equal(r1.score_probs, simulate(h, a, SIM, 2000, seed=8).score_probs)


def test_equal_teams_win_half():
    r = simulate(*_even(1), SIM, 20_000, seed=1)
    assert abs(r.p_home_win[0] - 0.5) < 0.01


def test_score_grid_sums_to_one():
    r = simulate(np.array([3.0, 4.5, 1.5]), np.array([2.0, 1.0, 5.0]), SIM, 3000, seed=2)
    assert r.score_probs.shape == (3, 11, 11)
    assert np.allclose(r.score_probs.sum(axis=(1, 2)), 1.0)
    assert np.allclose(r.p_home_cover_minus_1_5 + r.p_away_cover_plus_1_5, 1.0)


def test_shootout_winner_gets_a_goal_so_no_tied_finals():
    r = simulate(*_even(2), SIM, 5000, seed=3)
    assert np.trace(r.score_probs, axis1=1, axis2=2).max() == 0.0  # the diagonal = tied finals
    assert r.p_ot.min() > 0.1


def _margin_share(sim, margin, seed=4):
    g = simulate(*_even(1), sim, 100_000, seed=seed).score_probs[0]
    i, j = np.indices(g.shape)
    return g[np.abs(i - j) == margin].sum()


def test_empty_net_raises_late_goals():
    no_pull = copy.deepcopy(SIM)
    no_pull["pull_share"] = {d: {m: 0.0 for m in row} for d, row in SIM["pull_share"].items()}
    down_one_only = copy.deepcopy(no_pull)
    down_one_only["pull_share"]["1"] = SIM["pull_share"]["1"]
    # Pulling when down one turns one-goal games into two-goal games.
    assert _margin_share(down_one_only, 2) > _margin_share(no_pull, 2) + 0.02
    # With pulls at every deficit, two-goal games also become three-goal games, so the clean signal is that
    # one-goal games get rarer (whether two-goal games net out up or down depends on the rates).
    assert _margin_share(SIM, 1) < _margin_share(no_pull, 1) - 0.03
    # The share of games with an empty-net goal by the leading team (for the study's sanity check).
    assert simulate(*_even(1), no_pull, 5000, seed=9).p_en_goal[0] == 0.0
    assert simulate(*_even(1), SIM, 5000, seed=9).p_en_goal[0] > 0.05


def test_no_shootout_if_ot_goal():
    # Shootout always won by home. If an OT goal still led to a shootout, home would win every OT game.
    certain_ot_goal = simulate(*_even(1), dict(SIM, ot_goal_rate=1000.0, shootout_home_win=1.0), 20_000, seed=5)
    assert certain_ot_goal.p_ot[0] > 0.1
    assert abs(certain_ot_goal.p_home_win[0] - 0.5) < 0.015  # OT is a coin flip between equal teams
    # Control: no OT goals at all -> every OT game goes to the shootout and home wins all of them.
    no_ot_goal = simulate(*_even(1), dict(SIM, ot_goal_rate=0.0, shootout_home_win=1.0), 20_000, seed=5)
    expected = (1 - no_ot_goal.p_ot[0]) / 2 + no_ot_goal.p_ot[0]
    assert abs(no_ot_goal.p_home_win[0] - expected) < 0.015


def test_slate_speed():
    t = time.perf_counter()
    simulate(np.full(16, 3.1), np.full(16, 2.9), SIM, 10_000, seed=6)
    assert time.perf_counter() - t < 10


def test_regulation_goals_not_lost():
    plain = copy.deepcopy(SIM)
    plain["score_effect"] = {k: 1.0 for k in SIM["score_effect"]}
    plain["pull_share"] = {d: {m: 0.0 for m in row} for d, row in SIM["pull_share"].items()}
    r = simulate(*_even(1), plain, 200_000, seed=11)
    i, j = np.indices((11, 11))
    reg_total = (r.score_probs[0] * (i + j)).sum() - r.p_ot[0]  # every OT game adds exactly one goal
    assert abs(reg_total - 6.0) < 0.03


def test_remove_en():
    out = remove_en(np.array([3.0, 0.6, 0.2]), SIM)
    assert np.allclose(out, [2.85, 0.5, 0.5])


def test_ot_edge_zero_makes_overtime_a_coin_flip_and_leaves_regulation_alone():
    h, a = np.array([5.0]), np.array([1.5])
    flip = {**SIM, "ot_goal_rate": 0.0, "shootout_home_win": 0.5}  # every OT game goes to a 50/50 shootout
    k0 = simulate(h, a, {**SIM, "ot_edge": 0.0}, 20_000, seed=5)
    k1 = simulate(h, a, {**SIM, "ot_edge": 1.0}, 20_000, seed=5)
    ref = simulate(h, a, flip, 20_000, seed=5)
    assert np.array_equal(k0.p_ot, k1.p_ot) and np.array_equal(k0.p_ot, ref.p_ot)  # same regulation draws
    assert abs(k0.p_home_win[0] - ref.p_home_win[0]) < 0.01  # OT winners split ~50/50
    assert k1.p_home_win[0] - k0.p_home_win[0] > 0.005  # the strong team's edge is gone at k=0


def test_missing_ot_edge_equals_one():
    h, a = np.array([3.2, 2.5]), np.array([2.7, 3.1])
    r0, r1 = simulate(h, a, SIM, 2000, seed=7), simulate(h, a, {**SIM, "ot_edge": 1.0}, 2000, seed=7)
    assert np.array_equal(r0.score_probs, r1.score_probs)
