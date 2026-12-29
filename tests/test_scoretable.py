"""Tests for the score-first table (D54): equals the simulator with every new setting off, and all markets agree."""
import numpy as np
import pytest

from nhl.engine import scoretable as st
from nhl.engine.simulate import simulate
from tests.test_simulate import SIM

H, A = np.array([3.4, 2.6, 2.0]), np.array([2.5, 2.9, 4.2])


def test_equals_the_simulator():
    r = simulate(H, A, SIM, 200_000, seed=3)
    p = st.price_tables(H, A, np.zeros(3), SIM, st.OFF)
    assert np.allclose(p.sum((1, 2)), 1)
    tw = st.three_way(p)
    assert np.allclose(tw[:, 1], r.p_ot, atol=0.004)
    assert np.allclose(st.home_win(p, st.overtime_home_chance(H, A, SIM)), r.p_home_win, atol=0.005)
    assert np.allclose(st.home_covers_minus_1_5(p), r.p_home_cover_minus_1_5, atol=0.005)
    assert np.allclose(st.regulation_table(H, A, SIM, split=True)[1].sum((1, 2)), r.p_en_goal, atol=0.004)
    total = np.add.outer(np.arange(11), np.arange(11))
    for line in (5.5, 6, 6.5):
        over, push, under = st.total_chances(p, line)
        assert np.allclose(over + push + under, 1)
        assert np.allclose(over, r.score_probs[:, total > line].sum(1), atol=0.005)
        assert np.allclose(push, r.score_probs[:, total == line].sum(1), atol=0.005)


def test_uncertainty_keeps_goals_and_calms_favourites():
    sd = st.rate_sd([0, 0, 0], [0, 0, 0], dict(sigma0=0.2, sigma_k=20))
    assert np.allclose(sd, 0.2 * np.sqrt(2))
    assert (st.rate_sd([40], [40], dict(sigma0=0.2, sigma_k=20)) < sd[:1]).all()
    calm = {**SIM, "score_effect": {k: 1.0 for k in SIM["score_effect"]},  # no score rules: plain goals
            "pull_share": {d: {m: 0.0 for m in v} for d, v in SIM["pull_share"].items()}}
    a, b = st.price_tables(H, A, 0 * sd, calm, st.OFF), st.price_tables(H, A, sd, calm, st.OFF)
    goals = lambda p: (p.sum(2) * np.arange(11)).sum(1)
    assert np.allclose(goals(a), goals(b), atol=0.02)
    for p in (a, b):
        assert np.allclose(p.sum((1, 2)), 1)
    fav = lambda p: st.three_way(p)[:, [0, 2]].max(1) / st.three_way(p)[:, [0, 2]].sum(1)
    assert (fav(b)[[0, 2]] < fav(a)[[0, 2]]).all()


def test_adjusted_goals_off_changes_nothing_and_pulls_when_on():
    dates = ["2024-10-20", "2025-01-10", "2025-01-10"]
    kw = dict(league_goals=[3.0] * 3, neutral=[False, False, True], game_date=dates, sim=SIM, home_ice=0.03)
    h, a = st.adjusted_goals(H, A, sp=st.OFF, **kw)
    assert np.allclose(h, H - 0.15) and np.allclose(a, A - 0.15)
    flat = {**st.OFF, "total_keep": 0.0, "gap_early": 0.0, "gap_late": 0.0}
    h, a = st.adjusted_goals(H, A, sp=flat, **kw)
    assert np.allclose(h + a, 2 * 2.85)
    assert np.allclose(np.log(h / a), [0.06, 0.06, 0.0])


def test_tie_weight_and_line_limit():
    p = st.regulation_table(H, A, SIM)
    q = st.weight_ties(p, 1.2)
    assert np.allclose(q.sum((1, 2)), 1) and (st.three_way(q)[:, 1] > st.three_way(p)[:, 1]).all()
    with pytest.raises(ValueError):
        st.total_chances(p, 10.5)


def test_goalie_back_after_an_empty_net_goal():
    """A3: with no pulls after the first empty-net goal, a two-goal lead is never padded by a second one."""
    never = {d: {m: 0.0 for m in v} for d, v in SIM["pull_share"].items()}
    sim = {**SIM, "pull_share_after": never}
    p, en = st.regulation_table(H, A, sim, split=True)
    assert np.allclose((p + en).sum((1, 2)), 1) and (p >= 0).all() and (en >= -1e-15).all()
    goals = lambda t: (t * np.add.outer(np.arange(11), np.arange(11))).sum((1, 2))
    assert (goals(p + en) < goals(st.regulation_table(H, A, SIM))).all()
