from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from nhl.projections import (age_in, age_shift, fit_aging, newcomer_prior, parse_box, project, sit_rows, team_rates)
from tests.test_ratings import NO_ADJ, build, day, tor_mtl_history, xg_of


def raw(*players):
    """MoneyPuck-shaped rows: (playerId, position, situation, icetime s, on-ice xgf, on-ice xga, ixg, goals)."""
    df = pd.DataFrame(players, columns=["playerId", "position", "situation", "icetime", "OnIce_F_scoreVenueAdjustedxGoals",
                                        "OnIce_A_scoreVenueAdjustedxGoals", "I_F_xGoals", "I_F_goals"])
    return sit_rows(df)


def full(pid, pos, es_min, es_f, es_a, pp_min=0, pp_f=0.0, pk_min=0, pk_a=0.0, ixg=0.0, g=0.0):
    """All four situation rows of one player-season (other situations empty)."""
    tot = es_min + pp_min + pk_min
    return [(pid, pos, "5on5", es_min * 60, es_f, es_a, 0, 0), (pid, pos, "5on4", pp_min * 60, pp_f, 0, 0, 0),
            (pid, pos, "4on5", pk_min * 60, 0, pk_a, 0, 0), (pid, pos, "all", tot * 60, es_f + pp_f, es_a + pk_a, ixg, g)]


def league(season_pids, scale=None):
    """A season of 20 average skaters (10 F, 10 D, 1000 5-on-5 minutes each at 2.5 xG/60), plus extra rows."""
    rows = []
    for i in range(20):
        rows += full(9000 + i, "C" if i < 10 else "D", 1000, 2.5 * 1000 / 60, 2.5 * 1000 / 60, 100, 7 * 100 / 60, 100, 7 * 100 / 60, 10, 10)
    return rows


NO_AGING = {"f": (0.0, 0.0, 0.0), "a": (0.0, 0.0, 0.0)}


def test_sit_rows_map_situations_and_positions():
    r = raw((1, "C", "5on5", 600, 1, 1, 0, 0), (1, "C", "other", 60, 1, 1, 0, 0), (2, "D", "5on4", 60, 1, 0, 0, 0), (3, "G", "all", 9, 0, 0, 0, 0))
    assert set(zip(r.pid, r.pos, r.sit)) == {(1, "F", "es"), (2, "D", "pp")}


def test_age_and_age_shift():
    assert age_in(2020, "2000-03-01") == 20.0 and np.isnan(age_in(2020, None))
    assert age_shift((0.01, 0.0, 0.0), 20, 23) == pytest.approx(0.03)
    assert age_shift((0.01, 0.0, 0.0), 23, 23) == 0.0 and age_shift((0.01, 0, 0), np.nan, 23) == 0.0


def test_fit_aging_finds_growth():
    # every player's for-rate grows 5% a year (the league filler does not); against-rate is flat
    births, by = {}, {}
    for t in (2010, 2011, 2012):
        rows = league(None)
        for p in range(50):
            births[p] = f"{1980 + p % 15}-06-01"
            rows += full(p, "C", 600, 2.5 * 10 * np.exp(0.05 * (t - 2010)) * (1 + 0.01 * p), 2.5 * 10)
        by[t] = raw(*rows)
    curve = fit_aging(by, births, last=2012)
    assert age_shift(curve["f"], 25, 26) > 0.01 and age_shift(curve["a"], 25, 26) == pytest.approx(0.0, abs=1e-9)
    assert fit_aging(by, births, last=2011)["f"] != curve["f"]       # pairs ending after `last` are not used


def test_newcomer_gets_the_newcomer_prior_and_veterans_shrink_by_minutes():
    by = {2019: raw(*league(None), *full(1, "C", 2000, 2.5 * 2000 / 60 * 1.5, 2.5 * 2000 / 60)),
          2020: raw(*league(None), *full(1, "C", 2000, 2.5 * 2000 / 60 * 1.5, 2.5 * 2000 / 60), *full(2, "C", 500, 2.5 * 500 / 60 * 0.8, 2.5 * 500 / 60 * 1.2))}
    prior = newcomer_prior(by, 2020, 2020)
    assert prior[("F", "es")][0] < 1.0           # newcomers (player 2) were below average
    pr = project(by, {}, 2021, K=1000, aging=NO_AGING, prior=prior)
    star = pr["players"].loc[1]
    assert 1.0 < star.es_f < 1.5                 # shrunk, but stays above average
    assert pr["default"]["F"]["es_f"] == pytest.approx(prior[("F", "es")][0])


def lineup(team, game, d, pids, toi=900, pos="F"):
    return pd.DataFrame([dict(game_id=game, date=d, team=team, pid=p, pos=pos, toi_s=toi) for p in pids])


def fake_proj(star_f=1.5):
    players = pd.DataFrame({"pos": ["F", "F", "F"], "es_f": [star_f, 1.0, 1.0], "es_a": [1.0, 1.0, 1.0], "pp_f": [1.0] * 3, "pk_a": [1.0] * 3,
                            "fin": [0.0] * 3, "sh_es": [0.8] * 3, "sh_pp": [0.1] * 3, "sh_pk": [0.1] * 3, "ixg60": [1.0] * 3}, index=[1, 2, 3])
    default = {q: {"pos": q, "es_f": 0.9, "es_a": 1.1, "pp_f": 1.0, "pk_a": 1.0, "fin": 0.0, "sh_es": 0.8, "sh_pp": 0.1, "sh_pk": 0.1, "ixg60": 1.0}
               for q in ("F", "D")}
    return {2021: {"players": players, "default": default, "weights": {"f_es": 0.7, "f_pp": 0.2, "a_es": 0.7, "a_pk": 0.2}}}


def test_team_rates_weight_by_ice_time_and_projected_uses_the_last_game():
    lu = pd.concat([lineup("TOR", g, date(2021, 10, g), [1, 2]) for g in range(1, 4)] + [lineup("TOR", 4, date(2021, 10, 4), [3, 2])])
    season = {g: 2021 for g in range(1, 5)}
    act = team_rates(lu, season, fake_proj(), "actual").set_index("game_id")
    proj = team_rates(lu, season, fake_proj(), "projected").set_index("game_id")
    # star plays half the 5-on-5 time: es attack 1.25 -> patt = 0.7 x 1.25 + 0.2 + 0.1
    assert act.patt[3] == pytest.approx(0.7 * 1.25 + 0.3)
    assert act.patt[4] == pytest.approx(1.0) and proj.patt[4] == pytest.approx(act.patt[3])
    assert act.pdef[4] == pytest.approx(1.0)


def test_unknown_skater_gets_the_default_and_median_ice_time():
    lu = pd.concat([lineup("TOR", 1, date(2021, 10, 1), [1, 2], toi=600), lineup("TOR", 2, date(2021, 10, 2), [2, 77], toi=600)])
    r = team_rates(lu, {1: 2021, 2: 2021}, fake_proj(), "actual").set_index("game_id")
    assert r.patt[2] == pytest.approx(0.7 * (1.0 + 0.9) / 2 + 0.3)


def test_parse_box_keeps_positions():
    d = {"id": 5, "gameDate": "2021-10-01", "homeTeam": {"abbrev": "TOR"}, "awayTeam": {"abbrev": "MTL"},
         "playerByGameStats": {"homeTeam": {"forwards": [{"playerId": 1, "toi": "15:30"}], "defense": [{"playerId": 2, "toi": "20:00"}],
                                            "goalies": [{"playerId": 30, "starter": True}]},
                               "awayTeam": {"forwards": [], "defense": [{"playerId": 3, "toi": "00:00"}], "goalies": []}}}
    lu, st = parse_box(d)
    assert lu[["pid", "pos", "toi_s"]].values.tolist() == [[1, "F", 930], [2, "D", 1200], [3, "D", 0]] and st.starter_id.tolist() == [30]


def player_game():
    games, tg, gg = build(tor_mtl_history() + [dict(d=day(10), home="TOR", away="MTL", hg=0, ag=0)])
    games["home_patt"], games["home_pdef"], games["away_patt"], games["away_pdef"] = 2.0, 1.0, 1.0, 1.0
    return games, tg, gg


def test_player_weight_zero_changes_nothing_and_one_uses_only_players():
    games, tg, gg = player_game()
    base = xg_of(games, tg, gg, 1006)
    assert np.allclose(xg_of(games, tg, gg, 1006, replace(NO_ADJ, player_w=0.0)), base)
    # w = 1: TOR attack index is the player rate 2.0, MTL defence index 1.0 -> 3 goals x 2 x 1
    h, a = xg_of(games, tg, gg, 1006, replace(NO_ADJ, player_w=1.0))
    assert h == pytest.approx(3.0 * 2.0) and a == pytest.approx(3.0)


def test_player_weight_fades_with_games_played():
    games, tg, gg = player_game()
    full_w = xg_of(games, tg, gg, 1006, replace(NO_ADJ, player_w=1.0))[0]
    faded = xg_of(games, tg, gg, 1006, replace(NO_ADJ, player_w=1.0, player_k=6.0))[0]   # 6 games played -> w = 0.5
    base = xg_of(games, tg, gg, 1006)[0]
    assert faded == pytest.approx(np.sqrt(base * full_w))


def test_fetch_births_uses_season_lists_then_player_pages(tmp_path, monkeypatch):
    import scripts.studies.player_proj as pp

    class R:
        status_code = 200
        def __init__(self, data): self.data = data
        def json(self): return {"data": self.data}

    monkeypatch.setattr(pp, "SK_DIR", tmp_path)
    monkeypatch.setattr(pp.time, "sleep", lambda s: None)
    monkeypatch.setattr(pp, "fetch_json", lambda path: {"birthDate": "1990-01-01"} if "/2/" in path else {})
    pp.fetch_births([1, 2, 3], get=lambda url, timeout: R([{"playerId": 1, "birthDate": "2000-05-05"}]))
    got = pd.read_csv(tmp_path / "births.csv")
    assert dict(zip(got.playerId, got.birthDate)) == {1: "2000-05-05", 2: "1990-01-01"}   # 3 not found: not saved


def test_bios_season_tries_other_spellings_after_400(monkeypatch):
    import scripts.studies.player_proj as pp
    monkeypatch.setattr(pp.time, "sleep", lambda s: None)
    calls = []

    class R:
        def __init__(self, code): self.status_code, self.text = code, "bad"
        def json(self): return {"data": [{"playerId": 9, "birthDate": "1999-09-09"}]}

    def get(url, timeout):
        calls.append(url)
        return R(200 if len(calls) == 3 else 400)
    assert pp._bios_season(2010, get) == [{"playerId": 9, "birthDate": "1999-09-09"}]
    assert "%20and%20" in calls[0] and "+" not in calls[0]
    assert pp._bios_season(2010, lambda url, timeout: R(400)) == []
