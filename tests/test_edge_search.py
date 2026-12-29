import numpy as np
import pandas as pd
import pytest

from scripts.studies import edge_search as E


def test_starter_rows_use_only_the_past():
    days = pd.date_range("2024-10-10", periods=24, freq="2D")
    g = pd.DataFrame(dict(game_id=range(2024020000, 2024020024), game_date=days, team="TOR", goalie_id=[1, 1, 2] * 8, ice_time_s=3600.0))
    r = E.starter_rows(g)
    assert (r.a == 1).all() and (r.b == 2).all() and r.b2b.sum() == 0
    changed = g.assign(goalie_id=[*g.goalie_id[:-1], 9])
    r2 = E.starter_rows(changed)
    assert r2.real.iloc[-1] == 9
    pd.testing.assert_frame_equal(r.drop(columns="real"), r2.drop(columns="real"))   # who starts tonight changes no input


def test_best_opener_and_bets():
    d = pd.DataFrame(dict(season=[2023], game_date=pd.to_datetime(["2024-01-01"]), open=[0.5], close=[0.56], home_win=[True],
                          open_home=[-110], open_away=[-110]))
    pr = E.best_opener(d)
    assert 1 / pr.home[0] + 1 / pr.away[0] == pytest.approx(1.032)
    b = E.bets(d, np.array([0.55]))
    assert list(b.side) == ["home"] and b.clv.iloc[0] == pytest.approx(0.56 / 0.516 - 1)
    assert E.bets(d, np.array([0.51])).empty                              # a small predicted move does not pay the margin


def test_form_ignores_tonight():
    t = pd.DataFrame(dict(game_id=range(5), team="TOR", season=2024, game_date=pd.date_range("2024-10-10", periods=5),
                          goals_for=[3, 3, 3, 3, 9], goals_against=[1, 1, 1, 1, 0]))
    assert E.form(t).form.tolist() == [0, 0, 0, 2, 2]
