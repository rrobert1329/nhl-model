"""Tests for the score-first study (D54): fast tables match exact ones, 60-minute scores, keep rule, market round trip."""
import numpy as np
import pandas as pd
import pytest

from nhl.engine import scoretable as st
from scripts.studies import score_model as sm
from tests.test_simulate import SIM

H, A = np.array([3.4, 2.6, 0.7]), np.array([2.5, 2.9, 7.9])


def test_lattice_matches_exact():
    assert np.abs(sm.lattice(SIM)(H, A) - st.regulation_table(H, A, SIM)).max() < 1e-4


def test_implied_goals_round_trip():
    h, a = H[:2], A[:2]
    table = sm.lattice(SIM)
    p = st.price_tables(h, a, np.zeros(2), SIM, st.OFF, table)
    line = np.array([5.5, 6.0])
    over = [(lambda o, _, u: o / (o + u))(*(v[i] for v in st.total_chances(p, line[i]))) for i in range(2)]
    ph = sm.market_free_moneyline(p, h, a, SIM)
    gh, ga, _ = sm.implied_goals(ph, line, np.array(over), SIM, st.OFF, table)
    assert np.allclose(gh, h, atol=1e-3) and np.allclose(ga, a, atol=1e-3)


def test_games_played_restarts_each_season():
    g = pd.DataFrame({"game_id": [1, 2, 3], "season": [2020, 2020, 2021], "home": ["BOS", "NYR", "BOS"],
                      "away": ["NYR", "BOS", "NYR"], "game_date": pd.to_datetime(["2020-10-10", "2020-10-12", "2021-10-10"])})
    n = sm.season_games_played(g)
    assert n.home.tolist() == [0, 1, 0] and n.away.tolist() == [0, 1, 0]


def test_regulation_score_and_losses(monkeypatch):
    g = pd.DataFrame({"game_id": [1, 2], "season": 2020, "game_date": pd.to_datetime(["2020-10-10"] * 2),
                      "home": ["BOS", "TBL"], "away": ["NYR", "FLA"], "home_goals": [3, 5], "away_goals": [2, 1],
                      "last_period": ["SO", "REG"]})
    monkeypatch.setattr(sm, "expected_goals", lambda g, *a, **k: g.assign(home_xg=3.0, away_xg=3.0, league_goals=3.0))
    d = sm.prepare(g, None, None, None, [2020])
    assert d[["reg_h", "reg_a"]].to_numpy().tolist() == [[2, 2], [5, 1]]
    p = np.full((2, 11, 11), 1 / 121)
    assert np.allclose(sm.score_loss(p, d), np.log(121))
    assert np.allclose(sm.result_loss(p, d), [-np.log(11 / 121), -np.log(55 / 121)])
    with pytest.raises(ValueError):
        sm.prepare(g.assign(home_goals=[4, 5]), None, None, None, [2020])


def test_keep_rule():
    old = dict(score_tune=3.7, score_check=3.8, res_tune=1.0, res_check=1.0)
    assert sm.keep({**old, "score_tune": 3.699}, old)
    assert not sm.keep({**old, "score_tune": 3.6997}, old)
    assert not sm.keep({**old, "score_tune": 3.69, "score_check": 3.801}, old)
    assert not sm.keep({**old, "score_tune": 3.69, "res_check": 1.001}, old)


def test_committed_settings_give_agreeing_prices():
    sim, sp = sm.load_model()
    h, a = st.adjusted_goals(H, A, [3.0] * 3, [False] * 3, ["2026-12-28"] * 3, sim, sp, 0.032)
    p = st.price_tables(h, a, st.rate_sd([30] * 3, [30] * 3, sp), sim, sp)
    assert np.allclose(p.sum((1, 2)), 1) and np.allclose(sum(st.total_chances(p, 6.5)), 1)
    assert (st.home_covers_minus_1_5(p) < st.home_win(p, st.overtime_home_chance(h, a, sim))).all()


def test_holdout_runs_once(tmp_path, monkeypatch):
    """D54: once the committed report exists the 2025-26 holdout cannot be scored again."""
    monkeypatch.setattr(sm, "REPORT", tmp_path / "r.md")
    (tmp_path / "r.md").write_text("scored")
    with pytest.raises(RuntimeError):
        sm.run_holdout(tmp_path)
