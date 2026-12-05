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


# --- D41: a pulled goalie stays out until the score changes -------------------------------------------------------
from nhl.engine.simulate import _regulation  # noqa: E402


def _share(rows):
    """pull_share from {deficit: [share at 5 left, 4, 3, 2, 1]}; missing deficits never pull."""
    return {d: {str(m): v for m, v in zip(range(5, 0, -1), rows.get(d, [0.0] * 5))} for d in ("1", "2", "3")}


def _late(sim, lam_h, lam_a, home_lead, n_sims=100_000, seed=21):
    """Play only the last 5 minutes from a set score; returns the log: (minutes_left, home, away, out) per minute."""
    log = []
    hg = np.full((1, n_sims), home_lead, np.int16)
    ag = np.zeros((1, n_sims), np.int16)
    _regulation(np.array([[lam_h]]), np.array([[lam_a]]), sim, np.random.default_rng(seed), hg, ag,
                first_minute=55, log=log)
    return log


def test_pulled_goalie_stays_out_without_a_goal():
    sim = dict(SIM, pull_share=_share({"1": [0.5] * 5}))
    log = _late(sim, 0.0, 0.0, home_lead=1)
    out5, out1 = log[0][3][0], log[-1][3][0]
    assert abs(out1.mean() - 0.5) < 0.01  # not more than the share
    assert np.array_equal(out5, out1)     # same sims out all window: nobody re-drawn


def test_empty_net_share_matches_pull_share_without_goals():
    share = [0.0, 0.1, 0.4, 0.7, 0.9]  # 5 left .. 1 left
    log = _late(dict(SIM, pull_share=_share({"1": share})), 0.0, 0.0, home_lead=1)
    assert [r[0] for r in log] == [5, 4, 3, 2, 1]
    assert np.allclose([r[3].mean() for r in log], share, atol=0.01)


def test_goal_puts_goalie_back_in_unless_a_new_pull_starts():
    # Away trails by 2 and pulls at 5 left (start 0.5). Down 1 never pulls; down 3 pulls for sure from 4 left.
    sim = dict(SIM, pull_share=_share({"2": [0.5] * 5, "3": [0.0, 1.0, 1.0, 1.0, 1.0]}))
    log = _late(sim, 0.05, 0.05, home_lead=2)
    (_, h5, a5, out5), (_, h4, a4, out4) = log[0], log[1]
    goal = (h4 + a4) > (h5 + a5)
    away_scored_only = out5 & (a4 == a5 + 1) & (h4 == h5)  # now down 1: back in, no new pull
    home_scored_only = out5 & (h4 == h5 + 1) & (a4 == a5)  # now down 3: back in, new pull starts
    assert away_scored_only.sum() > 50 and home_scored_only.sum() > 50
    assert not out4[away_scored_only].any()
    assert out4[home_scored_only].all()
    # No goal: still out.
    assert out4[out5 & ~goal].all()


def test_tied_or_leading_team_never_has_goalie_out():
    sim = dict(SIM, pull_share=_share({"1": [1.0] * 5, "2": [1.0] * 5, "3": [1.0] * 5}))
    for _, h, a, out in _late(sim, 0.1, 0.1, home_lead=1):
        assert not out[h == a].any()
