import numpy as np
import pandas as pd
import pytest

from scripts.studies import edge_totals as T


def test_implied_goals_round_trip_and_moving_line():
    o, u = T.over_under(6.2, 6.5)
    assert T.implied_goals(6.5, 1 / o[0], 1 / u[0]) == pytest.approx(6.2, abs=0.01)
    o, u = T.over_under(6.2, 6.0)                                            # a whole line can push
    assert o[0] + u[0] < 0.92
    assert T.implied_goals(6.0, (o + u)[0] / o[0], (o + u)[0] / u[0]) == pytest.approx(6.2, abs=0.01)


def test_bets_use_the_opening_price_and_settle_a_push():
    d = pd.DataFrame(dict(season=2024, game_date=pd.to_datetime(["2024-11-01"]), open=6.0, close=6.5, open_line=6.0, open_over=1.95,
                          open_under=1.95, home_goals=3, away_goals=3, **{x: [0.0] for x in T.X}))
    b = T.bets(d, np.array([np.log(6.5 / 6.0)] + [0.0] * 5), 0.0)
    assert list(b.side) == ["over"] and b.units.iloc[0] == 0.0 and b.clv.iloc[0] == pytest.approx(b.ev.iloc[0])


def test_exactly_six_goals_is_as_rare_as_in_real_games():
    o, u = T.over_under(5.94, 6.0)
    assert 1 - o[0] - u[0] == pytest.approx(0.108, abs=0.005)                # real 2015-2022 share; plain Poisson says 0.161
