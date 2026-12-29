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


def test_market_rating_finds_the_stronger_team_and_ignores_recent_games():
    r, days = np.random.default_rng(1), pd.date_range("2024-10-10", periods=60)
    teams = ["TOR", "MTL", "BOS", "NYR"]
    m = pd.DataFrame([(i, 2024, d, *r.choice(teams, 2, replace=False)) for i, d in enumerate(days)], columns=["game_id", "season", "game_date", "home", "away"])
    s = dict(TOR=0.5, MTL=-0.5, BOS=0.0, NYR=0.0)
    m["mkt_h"] = 1 / (1 + np.exp(-(0.2 + m.home.map(s) - m.away.map(s))))
    tg = pd.DataFrame(dict(team=["X"], game_date=[days[0]]))
    d = pd.DataFrame(dict(season=[2024], game_date=[days[-1]], home=["TOR"], away=["MTL"]))
    got = E.market_rating(d, m, tg)[0]
    assert got == pytest.approx(1.2, abs=0.15)
    m.loc[m.game_date >= days[-2], "mkt_h"] = 0.01                         # yesterday's and today's closes are not used
    assert E.market_rating(d, m, tg)[0] == got


def test_missing_load_counts_regulars_who_missed_the_last_known_game():
    days = pd.date_range("2024-10-10", periods=8, freq="2D")
    toi = pd.DataFrame([(i, d, 2024, "TOR", p, 20.0) for i, d in enumerate(days) for p in ("star", "other") if not (p == "star" and i >= 6)],
                       columns=["game_id", "game_date", "season", "team", "player", "minutes"])
    d = pd.DataFrame(dict(season=2024, home="TOR", away="MTL", game_date=[days[6], days[7], days[7] - pd.Timedelta(days=1)]))
    assert E.missing_load(toi, d).tolist() == [0.0, 20.0, 0.0]     # his first missed game is not known the same or the next day


def test_market_rating_separates_the_goalie_from_the_team():
    days = pd.date_range("2024-10-10", periods=80)
    m = pd.DataFrame(dict(game_id=range(80), season=2024, game_date=days, home=["TOR", "MTL"] * 40, away=["MTL", "TOR"] * 40))
    backup = np.arange(80) % 4 == 0                                       # TOR's backup starts every other TOR home game
    tor = 0.6 - 1.0 * backup
    m["mkt_h"] = 1 / (1 + np.exp(-np.where(m.home == "TOR", tor, -tor)))
    g = np.where(backup, 2, 1)
    real = pd.DataFrame(dict(game_id=m.game_id, home_starter_id=np.where(m.home == "TOR", g, 5), away_starter_id=np.where(m.home == "TOR", 5, g)))
    d = pd.DataFrame(dict(season=2024, game_date=[days[-1]] * 2, home="TOR", away="MTL"))
    likely = pd.DataFrame(dict(home_starter_id=[1, 2], away_starter_id=[5, 5]))
    r = E.market_rating(d, m, pd.DataFrame(dict(team=["X"], game_date=[days[0]])), goalies=(real, likely))
    assert r[0] > r[1] + 0.4


def test_past_moves_uses_both_sides_and_only_older_games():
    days = pd.date_range("2024-10-10", periods=5, freq="2D")
    d = pd.DataFrame(dict(season=2024, game_date=[*days, days[-1] + pd.Timedelta(days=1)], home=["TOR", "MTL"] * 3, away=["MTL", "TOR"] * 3))
    move = np.array([0.1, -0.1, 0.1, -0.1, 9.0, 9.0])                      # always 0.1 toward TOR, then two huge moves
    got = E.past_moves(d, move)
    assert got[2] == 0 and got[4] == pytest.approx(0.2)                    # TOR +0.1, MTL -0.1; under 3 games gives 0
    assert got[5] == pytest.approx(-0.2)                                   # yesterday's 9.0 is not used, nor tonight's
