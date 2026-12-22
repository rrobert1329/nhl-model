from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from nhl.engine.ratings import RatingParams, expected_goals
from nhl.players import (league_rate, lineup_c, parse_box, player_ratings, roster_prior, skater_rows)
from tests.test_ratings import NO_ADJ, build, day, tor_mtl_history, xg_of


def rows(*players):
    """Hand-made 5-on-5 rows: (playerId, ice seconds, xg for, xg against)."""
    return pd.DataFrame(players, columns=["pid", "toi_s", "xgf", "xga"])


def test_skater_rows_keep_five_on_five_skaters_only():
    raw = pd.DataFrame({"playerId": [1, 1, 2], "situation": ["5on5", "all", "5on5"], "position": ["C", "C", "G"],
                        "icetime": [600, 900, 500], "OnIce_F_scoreVenueAdjustedxGoals": [1.0, 2.0, 3.0],
                        "OnIce_A_scoreVenueAdjustedxGoals": [0.5, 1.0, 1.5]})
    out = skater_rows(raw)
    assert out.pid.tolist() == [1] and out.toi_s.tolist() == [600] and out.xgf.tolist() == [1.0]


def test_regression_pulls_by_minutes():
    # one player with 100 minutes at twice the league rate; K = 100 minutes of "average" -> halfway
    lg = rows((1, 360_000, 36.0, 36.0), (2, 6_000, 0.0, 0.0))          # many average minutes + the test player...
    me = rows((3, 6_000, 0.0, 0.0))
    allp = pd.concat([lg, me])
    lf, la = league_rate(allp)
    allp.loc[allp.pid == 3, "xgf"] = 2 * lf * 6_000                      # player 3 sees twice the league's for-rate
    lf, la = league_rate(allp)
    obs = allp.loc[allp.pid == 3, "xgf"].iloc[0] / (lf * 6_000)
    r = player_ratings({2020: allp}, 2021, K=100).loc[3]
    assert r.rf == pytest.approx((100 * obs + 100) / 200)
    assert 1.0 < r.rf < obs


def test_older_seasons_count_less():
    old, new = rows((1, 6_000, 20.0, 20.0), (2, 600_000, 2000.0, 2000.0)), rows((1, 6_000, 20.0, 20.0), (2, 600_000, 2000.0, 2000.0))
    r = player_ratings({2019: old, 2020: new}, 2021, K=0.0, fade=0.6)
    assert r.loc[1, "minutes"] == pytest.approx(100 + 60)


def test_player_without_history_is_not_listed():
    assert 99 not in player_ratings({2020: rows((1, 6_000, 20.0, 20.0))}, 2021, K=100).index


def lineup(team, game, date_, pids, toi=1000):
    return pd.DataFrame([dict(game_id=game, date=date_, team=team, pid=p, toi_s=toi) for p in pids])


def test_roster_prior_is_ice_time_weighted_and_unknowns_are_average():
    ratings = {2021: pd.DataFrame({"rf": [2.0, 1.0], "ra": [0.5, 1.0]}, index=[1, 2])}
    lu = pd.concat([lineup("TOR", 1, date(2021, 10, 1), [1], toi=3000), lineup("TOR", 1, date(2021, 10, 1), [2], toi=1000),
                    lineup("TOR", 1, date(2021, 10, 1), [77], toi=0)])        # 77 is a newcomer with no history
    got = roster_prior(lu, ratings, {("TOR", 2021): 1})
    assert got[("TOR", 2021)] == pytest.approx((1.75, 0.625))


def test_lineup_difference_is_zero_for_the_usual_lineup_and_negative_without_the_star():
    ratings = {2021: pd.DataFrame({"rf": [1.3, 1.0, 1.0], "ra": [0.8, 1.0, 1.0]}, index=[1, 2, 3])}
    games = [lineup("TOR", g, date(2021, 10, g), [1, 2]) for g in range(1, 11)] + [lineup("TOR", 11, date(2021, 10, 11), [3, 2])]
    lu = pd.concat(games)
    meta = pd.DataFrame({"game_id": range(1, 12), "season": 2021})
    actual = lineup_c(lu, meta, ratings, "actual").set_index(["game_id", "team"]).c
    proj = lineup_c(lu, meta, ratings, "projected").set_index(["game_id", "team"]).c
    assert actual[(10, "TOR")] == pytest.approx(0.0) and actual[(11, "TOR")] < 0
    assert proj[(11, "TOR")] == pytest.approx(0.0)                    # last game had the star, so the projection does too


def test_parse_box_reads_dressed_skaters_and_the_starter():
    side = lambda goalie: {"forwards": [{"playerId": 1, "toi": "15:00"}], "defense": [{"playerId": 2, "toi": "20:30"}],
                           "goalies": [{"playerId": goalie, "toi": "60:00", "starter": True}]}
    d = {"id": 5, "gameType": 2, "gameDate": "2021-10-01", "homeTeam": {"abbrev": "TOR"}, "awayTeam": {"abbrev": "MTL"},
         "playerByGameStats": {"homeTeam": side(30), "awayTeam": side(31)}}
    lu, st = parse_box(d)
    assert sorted(lu.pid.tolist()) == [1, 1, 2, 2] and lu.toi_s.max() == 1230
    assert st.set_index("team").starter_id.to_dict() == {"TOR": 30, "MTL": 31}


# ---------- engine hooks ----------

def new_season_game():
    return build(tor_mtl_history(season=2020, start=-365) + [dict(d=day(0), season=2021, home="TOR", away="MTL", hg=0, ag=0)])


def test_roster_prior_off_changes_nothing():
    games, tg, gg = new_season_game()
    base = xg_of(games, tg, gg, 1006, replace(NO_ADJ, carryover=0.0))
    roster = {("TOR", 2021): (2.0, 0.5)}
    assert expected_goals(games, tg, gg, replace(NO_ADJ, carryover=0.0, roster_lambda=0.0), roster=roster).set_index(
        "game_id").loc[1006, ["home_xg", "away_xg"]].tolist() == pytest.approx(list(base))


def test_roster_prior_replaces_the_start_in_proportion_to_lambda():
    games, tg, gg = new_season_game()
    for lam, att in ((1.0, 6.0), (0.5, 4.5)):                       # league 3.0; roster says TOR attack x2
        p = replace(NO_ADJ, carryover=0.0, roster_lambda=lam)
        out = expected_goals(games, tg, gg, p, roster={("TOR", 2021): (2.0, 0.5)}).set_index("game_id").loc[1006]
        assert out.home_xg == pytest.approx(3 * att / 3)             # MTL has no roster entry: league-average defense
        assert out.away_xg == pytest.approx(3 * (1 - lam / 2) )    # TOR defense 3 x (1 - lam + lam x 0.5)


def test_lineup_column_moves_both_teams_opposite_ways():
    games, tg, gg = new_season_game()
    games["home_lineup_c"], games["away_lineup_c"] = 0.1, 0.0
    base = xg_of(games, tg, gg, 1006)
    got = xg_of(games, tg, gg, 1006, replace(NO_ADJ, lineup_beta=1.0))
    assert got[0] == pytest.approx(base[0] * np.exp(0.1)) and got[1] == pytest.approx(base[1] * np.exp(-0.1))
    assert xg_of(games, tg, gg, 1006, replace(NO_ADJ, lineup_beta=0.0)) == pytest.approx(base)


def test_first_game_of_each_team_season_is_found():
    from scripts.studies.player_model import firsts_of
    lu = pd.concat([lineup("TOR", 2, date(2021, 10, 3), [1]), lineup("TOR", 1, date(2021, 10, 1), [1]),
                    lineup("TOR", 3, date(2022, 10, 1), [1])])
    games = pd.DataFrame({"game_id": [1, 2, 3], "season": [2021, 2021, 2022]})
    assert firsts_of(lu, games) == {("TOR", 2021): 1, ("TOR", 2022): 3}


def test_absence_load_counts_missing_share_of_the_usual_top_ten():
    from nhl.players import absence_c
    usual = [lineup("TOR", g, date(2021, 10, g), list(range(1, 11))) for g in range(1, 11)]
    today = lineup("TOR", 11, date(2021, 10, 11), [1, 2, 3, 4, 5, 6, 7, 8, 9, 50])      # skater 10 is out, 50 replaces him
    meta = pd.DataFrame({"game_id": range(1, 12), "season": 2021})
    a = absence_c(pd.concat(usual + [today]), meta, "actual").set_index(["game_id", "team"]).c
    p = absence_c(pd.concat(usual + [today]), meta, "projected").set_index(["game_id", "team"]).c
    assert a[(11, "TOR")] == pytest.approx(-0.1) and a[(10, "TOR")] == pytest.approx(0.0) and a[(1, "TOR")] == 0.0
    assert p[(11, "TOR")] == pytest.approx(0.0)           # last game still had everyone
