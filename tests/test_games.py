"""Tests for the game table: rest, back-to-backs, travel, time zones, neutral sites, results and starters."""
import datetime as dt

import pandas as pd
import pytest

from nhl.engine.arenas import arena_for
from nhl.engine.games import build_games, starters_from_shots


def _tg(rows):
    """rows: (game_id, season, date, home, away, home_goals, away_goals[, playoff])"""
    out = []
    for r in rows:
        gid, season, d, h, a, hg, ag = r[:7]
        po = r[7] if len(r) > 7 else False
        for team, opp, home, gf, ga in ((h, a, True, hg, ag), (a, h, False, ag, hg)):
            out.append(dict(game_id=gid, season=season, game_date=pd.Timestamp(d).date(), team=team, opponent=opp,
                            is_home=home, goals_for=gf, goals_against=ga, playoff=po))
    return pd.DataFrame(out)


def _res(rows):
    """rows: (game_id, date, home, away, hg, ag, last_period[, neutral, venue, tz])"""
    cols = ["game_id", "game_date", "home", "away", "home_goals", "away_goals", "last_period",
            "neutral_site", "venue", "venue_tz"]
    return pd.DataFrame([tuple(r) + (False, "x", "America/New_York")[len(r) - 7:] for r in rows], columns=cols)


def _build(tg, res, starters=None):
    st = starters if starters is not None else pd.DataFrame(
        {"game_id": [], "team": [], "starter_id": []}).astype({"starter_id": "Int64"})
    return build_games(_tg(tg), pd.DataFrame(), res, st)


def test_back_to_back_uses_local_dates():
    tg = [(2015020001, 2015, "2015-10-10", "BOS", "NYR", 1, 2), (2015020002, 2015, "2015-10-11", "BOS", "PHI", 3, 1)]
    res = _res([(2015020001, "2015-10-10", "BOS", "NYR", 1, 2, "REG"), (2015020002, "2015-10-11", "BOS", "PHI", 3, 1, "REG")])
    g = _build(tg, res).set_index("game_id")
    assert g.loc[2015020002, "home_b2b"] and g.loc[2015020002, "home_rest_days"] == 1
    assert g.loc[2015020001, "home_rest_days"] == 7 and not g.loc[2015020001, "home_b2b"]  # season opener


def test_travel_miles_between_arenas_and_tz_jump():
    tg = [(1, 2015, "2015-10-10", "BOS", "NYR", 1, 2), (2, 2015, "2015-10-12", "LAK", "BOS", 3, 1),
          (3, 2015, "2015-10-14", "SJS", "NYR", 3, 1), (4, 2015, "2015-10-16", "PHI", "NYR", 1, 0)]
    res = _res([(1, "2015-10-10", "BOS", "NYR", 1, 2, "REG"), (2, "2015-10-12", "LAK", "BOS", 3, 1, "REG"),
                (3, "2015-10-14", "SJS", "NYR", 3, 1, "REG"), (4, "2015-10-16", "PHI", "NYR", 1, 0, "REG")])
    g = _build(tg, res).set_index("game_id")
    assert abs(g.loc[2, "away_travel_miles"] - 2600) < 50       # BOS home -> LAK
    assert g.loc[2, "away_tz_jump"]
    assert g.loc[3, "away_tz_jump"]                              # NYR: BOS -> SJS is 3 hours
    assert g.loc[4, "away_tz_jump"]                              # NYR: SJS -> PHI jumps back
    assert not g.loc[1, "away_tz_jump"] and g.loc[1, "away_travel_miles"] == 0  # first game of the season


def test_tz_jump_false_inside_one_zone():
    tg = [(1, 2015, "2015-10-10", "NYR", "BOS", 1, 2), (2, 2015, "2015-10-12", "PHI", "BOS", 3, 1)]
    res = _res([(1, "2015-10-10", "NYR", "BOS", 1, 2, "REG"), (2, "2015-10-12", "PHI", "BOS", 3, 1, "REG")])
    g = _build(tg, res).set_index("game_id")
    assert not g.loc[2, "away_tz_jump"] and 0 < g.loc[2, "away_travel_miles"] < 300


def test_neutral_site_has_no_home_ice_and_uses_venue_coordinates():
    tg = [(1, 2019, "2019-11-01", "BOS", "NYR", 1, 2), (2, 2019, "2019-11-08", "OTT", "TBL", 3, 1),
          (3, 2019, "2019-11-12", "BOS", "OTT", 1, 0)]
    res = _res([(1, "2019-11-01", "BOS", "NYR", 1, 2, "REG"),
                (2, "2019-11-08", "OTT", "TBL", 3, 1, "OT", True, "Ericsson Globe", "Europe/Stockholm"),
                (3, "2019-11-12", "BOS", "OTT", 1, 0, "REG")])
    g = _build(tg, res).set_index("game_id")
    assert g.loc[2, "neutral"] and not g.loc[1, "neutral"]
    assert g.loc[2, "went_ot"] and not g.loc[1, "went_ot"]
    assert g.loc[3, "away_travel_miles"] > 3000          # OTT travelled home from Stockholm region to Boston
    assert g.loc[3, "away_tz_jump"]                       # Stockholm (+1) -> Boston (-5): 6 hours


def test_playoffs_dropped_and_2025_never_included():
    tg = [(1, 2015, "2015-10-10", "BOS", "NYR", 1, 2), (2, 2015, "2016-04-20", "BOS", "NYR", 1, 2, True),
          (3, 2025, "2025-10-10", "BOS", "NYR", 1, 2)]
    g = _build(tg, _res([(1, "2015-10-10", "BOS", "NYR", 1, 2, "REG")]))
    assert list(g.game_id) == [1]


def test_missing_starter_is_na_and_warmup_season_rows():
    tg = [(1, 2008, "2008-10-10", "BOS", "NYR", 1, 2), (2, 2015, "2015-10-10", "BOS", "NYR", 4, 2)]
    st = pd.DataFrame({"game_id": [2], "team": ["BOS"], "starter_id": pd.array([77], dtype="Int64")})
    g = _build(tg, _res([(2, "2015-10-10", "BOS", "NYR", 4, 2, "SO")]), st).set_index("game_id")
    assert g.loc[2, "home_starter_id"] == 77 and pd.isna(g.loc[2, "away_starter_id"])
    assert pd.isna(g.loc[1, "home_starter_id"]) and pd.isna(g.loc[1, "went_ot"]) and not g.loc[1, "neutral"]
    assert g.home_starter_id.dtype == "Int64"
    assert g.loc[2, "home_win"] and g.loc[2, "last_period"] == "SO"


def test_result_missing_raises():
    tg = [(1, 2015, "2015-10-10", "BOS", "NYR", 1, 2), (2, 2015, "2015-10-11", "BOS", "NYR", 1, 2)]
    with pytest.raises(ValueError, match="missing from results_history"):
        _build(tg, _res([(1, "2015-10-10", "BOS", "NYR", 1, 2, "REG")]))


def test_unknown_neutral_venue_raises():
    tg = [(1, 2019, "2019-11-08", "OTT", "TBL", 3, 1)]
    res = _res([(1, "2019-11-08", "OTT", "TBL", 3, 1, "REG", True, "Moon Dome", "Europe/Stockholm")])
    with pytest.raises(ValueError, match="Moon Dome"):
        _build(tg, res)


def test_relocated_franchises_resolve_to_different_places():
    assert arena_for("WPG", 2010)[:2] != arena_for("WPG", 2011)[:2]
    assert arena_for("UTA", 2023)[:2] != arena_for("UTA", 2024)[:2]
    with pytest.raises(ValueError):
        arena_for("SEA", 2020)


def test_starter_is_first_goalie_faced_ignoring_empty_net():
    shots = pd.DataFrame({
        "game_id": [1, 1, 1, 1, 1], "period": [1, 1, 1, 2, 1], "game_seconds": [50, 10, 30, 5, 20],
        "is_home": [True, True, False, False, True],
        "goalie_id": pd.array([11, pd.NA, 22, 23, 12], dtype="Int64"),
        "home": "BOS", "away": "NYR"})
    out = starters_from_shots(shots).set_index("team").starter_id
    assert out["NYR"] == 12     # home shot at 20s is the first NON-empty-net shot NYR faced (10s was empty net)
    assert out["BOS"] == 22
    assert out.dtype == "Int64"


NINE = ["Commonwealth Stadium, Edmonton", "Cotton Bowl Stadium", "Exhibition Stadium", "Investors Group Field",
        "Lansdowne Park", "O2 Czech Republic", "Ohio Stadium", "T-Mobile Park", "Wrigley Field"]


def test_real_neutral_venue_names_resolve():
    from nhl.engine.arenas import NEUTRAL_VENUES
    assert all(n in NEUTRAL_VENUES for n in NINE)


def test_nan_neutral_flag_is_false_and_missing_last_period_is_na():
    tg = [(1, 2015, "2015-10-10", "BOS", "NYR", 1, 2)]
    res = _res([(1, "2015-10-10", "BOS", "NYR", 1, 2, None)])
    res["neutral_site"] = pd.array([None], dtype="object")
    g = _build(tg, res)
    assert g.neutral.tolist() == [False] and g.went_ot.isna().all()


def test_every_team_resolves_every_season_it_existed():
    from nhl.teams import TEAM_CODES
    for team in TEAM_CODES:
        for season in range(2008, 2025):
            if (team == "SEA" and season < 2021) or (team == "VGK" and season < 2017):
                with pytest.raises(ValueError):
                    arena_for(team, season)
            else:
                arena_for(team, season)


def test_last_season_keyword_keeps_2026_rows_default_still_drops_them():
    tg = [(1, 2024, "2024-10-10", "BOS", "NYR", 1, 2), (2, 2026, "2026-10-10", "BOS", "NYR", 3, 2)]
    res = _res([(1, "2024-10-10", "BOS", "NYR", 1, 2, "REG"), (2, "2026-10-10", "BOS", "NYR", 3, 2, "REG")])
    st = pd.DataFrame({"game_id": [], "team": [], "starter_id": []}).astype({"starter_id": "Int64"})
    assert list(build_games(_tg(tg), pd.DataFrame(), res, st, last_season=2026).game_id) == [1, 2]
    assert list(build_games(_tg(tg), pd.DataFrame(), res, st).game_id) == [1]


def test_all_unknown_neutral_venues_listed_at_once():
    tg = [(1, 2019, "2019-11-08", "OTT", "TBL", 3, 1), (2, 2019, "2019-11-09", "BOS", "NYR", 3, 1)]
    res = _res([(1, "2019-11-08", "OTT", "TBL", 3, 1, "REG", True, "Moon Dome", "Europe/Stockholm"),
                (2, "2019-11-09", "BOS", "NYR", 3, 1, "REG", True, "Mars Arena", "Europe/Stockholm")])
    with pytest.raises(ValueError) as e:
        _build(tg, res)
    assert "Moon Dome" in str(e.value) and "Mars Arena" in str(e.value)


def test_results_home_team_must_match_team_games():
    # goals come from the NHL feed by game id, so its home/away must be the same teams as MoneyPuck's
    tg = [(1, 2015, "2015-10-10", "BOS", "NYR", 1, 2)]
    with pytest.raises(ValueError, match="home/away differ"):
        _build(tg, _res([(1, "2015-10-10", "NYR", "BOS", 2, 1, "REG")]))
