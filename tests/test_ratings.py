import json
import time
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from nhl.engine.ratings import DEFAULT_PARAMS_PATH, RatingParams, expected_goals

# Fixed test settings, so exact-number tests do not move when the tuned file changes.
START = dict(half_life_games=30, carryover=0.5, prior_games=10, xg_weight=0.7, goalie_prior_xga=60,
             home_ice=0.05, b2b=-0.05, travel_per_1000mi=-0.01, tz_jump=-0.02,
             use=["home", "b2b", "travel", "tz"])
NO_ADJ = RatingParams(**{**START, "use": frozenset()})


def build(rows):
    """Turn a list of hand-written games into the three tables the engine reads.
    Each row: d (date), home, away, hg, ag (goals), optional hxg/axg (default = goals), season (default 2021),
    hs/as_ (starter ids, default none), neutral, playoff, extra game-table columns via `cols`."""
    games, tg, gg = [], [], []
    for i, r in enumerate(rows):
        gid, season = 1000 + i, r.get("season", 2021)
        hxg, axg = r.get("hxg", r["hg"]), r.get("axg", r["ag"])
        if not r.get("playoff"):
            g = dict(game_id=gid, season=season, game_date=r["d"], home=r["home"], away=r["away"],
                     neutral=r.get("neutral", False), home_goals=r["hg"], away_goals=r["ag"], went_ot=False,
                     home_rest_days=2, away_rest_days=2, home_b2b=False, away_b2b=False,
                     home_travel_miles=0.0, away_travel_miles=0.0, home_tz_jump=False, away_tz_jump=False,
                     home_starter_id=r.get("hs", pd.NA), away_starter_id=r.get("as_", pd.NA))
            g.update(r.get("cols", {}))
            games.append(g)
        for team, opp, home, gf, ga, xf, xa, starter in [
            (r["home"], r["away"], True, r["hg"], r["ag"], hxg, axg, r.get("hs")),
            (r["away"], r["home"], False, r["ag"], r["hg"], axg, hxg, r.get("as_")),
        ]:
            tg.append(dict(game_id=gid, season=season, game_date=r["d"], team=team, opponent=opp, is_home=home,
                           goals_for=gf, goals_against=ga, xg_for=xf, xg_against=xa, sva_xg_for=xf,
                           sva_xg_against=xa, ice_time_s=3600.0, playoff=bool(r.get("playoff"))))
            if starter is not None:
                gg.append(dict(game_id=gid, season=season, game_date=r["d"], team=team, goalie_id=starter,
                               goalie_name=f"G{starter}", ice_time_s=3600.0, xg_against=xa, goals_against=ga))
    gcols = ["game_id", "season", "game_date", "team", "goalie_id", "goalie_name", "ice_time_s", "xg_against",
             "goals_against"]
    return pd.DataFrame(games), pd.DataFrame(tg), pd.DataFrame(gg, columns=gcols)


def synthetic_league(n_teams=12, seasons=(2015, 2016), days=60, seed=0):
    """A random league: each day every team plays at most once; each team has two goalies who start at random."""
    rng = np.random.default_rng(seed)
    teams = [f"T{i:02d}" for i in range(n_teams)]
    rows = []
    for s in seasons:
        start = date(s, 10, 1)
        for day in range(days):
            order = rng.permutation(n_teams)
            for k in range(0, n_teams - 1, 2):
                h, a = teams[order[k]], teams[order[k + 1]]
                hxg, axg = rng.gamma(6, 0.5, 2)
                rows.append(dict(d=start + timedelta(days=day), season=s, home=h, away=a,
                                 hg=int(rng.poisson(hxg)), ag=int(rng.poisson(axg)), hxg=hxg, axg=axg,
                                 hs=order[k] * 10 + int(rng.integers(2)), as_=order[k + 1] * 10 + int(rng.integers(2))))
    return build(rows)


D = date(2021, 10, 1)
day = lambda n: D + timedelta(days=n)


def tor_mtl_history(n=6, season=2021, start=0):
    """TOR beats MTL 5-1 every time (expected goals 5 and 1 as well)."""
    return [dict(d=day(start + i), season=season, home="TOR", away="MTL", hg=5, ag=1) for i in range(n)]


def xg_of(games, tg, gg, gid, params=NO_ADJ):
    out = expected_goals(games, tg, gg, params)
    row = out.set_index("game_id").loc[gid]
    return row.home_xg, row.away_xg


# ---------- walk-forward ----------

def test_rating_ignores_same_day_and_later_games():
    games, tg, gg = synthetic_league()
    params = RatingParams.load(DEFAULT_PARAMS_PATH)
    before = expected_goals(games, tg, gg, params)
    cut = sorted(games.game_date.unique())[70]
    rng = np.random.default_rng(1)
    tg2, gg2 = tg.copy(), gg.copy()
    m, mg = tg2.game_date >= cut, gg2.game_date >= cut
    for c in ["goals_for", "goals_against"]:
        tg2.loc[m, c] = rng.integers(0, 9, m.sum())
    for c in ["xg_for", "xg_against", "sva_xg_for", "sva_xg_against"]:
        tg2.loc[m, c] = rng.uniform(0, 8, m.sum())
    gg2.loc[mg, "goals_against"] = rng.integers(0, 9, mg.sum())
    gg2.loc[mg, "xg_against"] = rng.uniform(0, 8, mg.sum())
    after = expected_goals(games, tg2, gg2, params)
    same_day_or_before = games.game_date <= cut
    pd.testing.assert_frame_equal(before[same_day_or_before], after[same_day_or_before])
    assert not np.allclose(before.loc[~same_day_or_before, "home_xg"], after.loc[~same_day_or_before, "home_xg"])


def test_locked_season_refused():
    games, tg, gg = build(tor_mtl_history(3, season=2025))
    games["game_date"] = [date(2025, 10, i + 1) for i in range(3)]
    with pytest.raises(ValueError, match="2025"):
        expected_goals(games, tg, gg, NO_ADJ)
    expected_goals(games, tg, gg, NO_ADJ, unlock_locked=True)


def test_playoff_rows_ignored():
    rows = tor_mtl_history() + [dict(d=day(6), home="MTL", away="TOR", hg=9, ag=0, hs=1, as_=2, playoff=True),
                                dict(d=day(7), home="SEA", away="MTL", hg=0, ag=0, as_=2)]
    with_po = xg_of(*build(rows), gid=1007)
    without = xg_of(*build(rows[:6] + rows[7:]), gid=1006)
    assert np.allclose(with_po, without)


# ---------- priors ----------

def test_new_team_starts_at_league_average():
    # League average is 3 goals; MTL allows 5 and scores 1. SEA has no history, so it is exactly average:
    # SEA's goals = 3 x (3/3) x (5/3) = 5, MTL's goals = 3 x (1/3) x (3/3) = 1.
    games, tg, gg = build(tor_mtl_history() + [dict(d=day(10), home="SEA", away="MTL", hg=0, ag=0)])
    home_xg, away_xg = xg_of(games, tg, gg, 1006)
    assert home_xg == pytest.approx(5.0) and away_xg == pytest.approx(1.0)


def test_first_day_has_no_league_average_yet():
    games, tg, gg = build(tor_mtl_history(2))
    out = expected_goals(games, tg, gg, NO_ADJ)
    assert out.home_xg.isna().iloc[0] and out.home_xg.notna().iloc[1]


def test_carryover_pulls_toward_league_average():
    # TOR beat MTL 5-1 all last season. First game of the new season, before any new data:
    rows = tor_mtl_history(season=2020, start=-365) + [dict(d=day(0), season=2021, home="TOR", away="MTL", hg=0, ag=0)]
    games, tg, gg = build(rows)
    got = {c: xg_of(games, tg, gg, 1006, replace(NO_ADJ, carryover=c))[0] for c in (0.0, 0.5, 1.0)}
    assert got[0.0] == pytest.approx(3.0)                  # nothing carried: league average
    assert got[0.5] == pytest.approx(3 * (4 / 3) * (4 / 3))  # half way: attack 4, defense 4
    assert got[1.0] == pytest.approx(3 * (5 / 3) * (5 / 3))  # all carried: attack 5, defense 5 as last season


# ---------- goalies ----------

def test_goalie_without_history_is_average():
    p = RatingParams(half_life_games=30, carryover=0.5, prior_games=10, xg_weight=0.7, goalie_prior_xga=60,
                     home_ice=0.05, b2b=-0.05, travel_per_1000mi=-0.01, tz_jump=-0.02, use=frozenset())
    hot = [dict(d=day(i), home="TOR", away="MTL", hg=2, ag=1, hxg=3, axg=3, hs=7, as_=8) for i in range(6)]
    base = xg_of(*build(hot + [dict(d=day(10), home="SEA", away="MTL", hg=0, ag=0)]), gid=1006, params=p)
    new_goalie = xg_of(*build(hot + [dict(d=day(10), home="SEA", away="MTL", hg=0, ag=0, as_=99)]), gid=1006, params=p)
    hot_goalie = xg_of(*build(hot + [dict(d=day(10), home="SEA", away="MTL", hg=0, ag=0, as_=8)]), gid=1006, params=p)
    assert np.allclose(base, new_goalie)
    # goalie 8 saved 1 goal on 3 expected in each of 6 games (older games fade): quality = saved / (expected + 60)
    w = sum(0.5 ** (k / 30) for k in range(6))
    assert hot_goalie[0] == pytest.approx(base[0] * (1 - w / (3 * w + 60)))
    assert hot_goalie[1] == pytest.approx(base[1])


def test_goalie_switches_summer_new_level_and_memory():
    from nhl.engine.ratings import goalie_factor, goalie_sums
    d1, d2, d3 = date(2021, 10, 5), date(2021, 10, 7), date(2022, 10, 5)
    rows = [dict(d=d1, home="BOS", away="MTL", hg=1, ag=3, hxg=3, axg=3, as_=8, hs=1),
            dict(d=d2, home="BOS", away="MTL", hg=3, ag=3, hxg=3, axg=3, as_=8, hs=1),
            dict(d=d3, home="BOS", away="MTL", hg=3, ag=3, hxg=3, axg=3, as_=8, hs=99, season=2022)]
    games, _, gg = build(rows)
    p = replace(NO_ADJ, goalie_carry=0.5, goalie_new=-0.06, goalie_half_life=1.0)
    s = goalie_sums(games, gg[gg.game_id < 1002], p)
    # goalie 8: saved 2 then 0, faced 3 then 3; half-life one game; then one summer keeps half
    assert s["away"][1] == pytest.approx([2, 3, 3])                      # before his second game, same season
    assert s["away"][2] == pytest.approx([1 * 0.5, 4.5 * 0.5, 6])        # career total does not fade
    level = -0.06 * 60 / 66
    assert goalie_factor(s["away"], p)[2] == pytest.approx(1 - (0.5 + 60 * level) / (2.25 + 60))
    assert goalie_factor(s["home"], p)[2] == pytest.approx(1.06)         # never seen: the newcomer level
    assert goalie_factor(goalie_sums(games, gg, NO_ADJ)["home"], NO_ADJ)[2] == 1.0


def test_defense_ignores_past_goalie_luck():
    # A and B allow the same shot quality (3 expected goals a game); A's goalie stops far more.
    # Same attack too. Tonight their starters are unknown, so their defenses must look identical.
    rows = []
    for i in range(6):
        rows.append(dict(d=day(i), home="A", away="C", hg=2, ag=1, hxg=2, axg=3, hs=1, as_=3))
        rows.append(dict(d=day(i), home="B", away="D", hg=2, ag=5, hxg=2, axg=3, hs=2, as_=4))
    rows += [dict(d=day(10), home="E", away="A", hg=0, ag=0), dict(d=day(10), home="E", away="B", hg=0, ag=0)]
    out = expected_goals(*build(rows), NO_ADJ).set_index("game_id")
    assert out.loc[1012, "home_xg"] == pytest.approx(out.loc[1013, "home_xg"])
    assert out.loc[1012, "away_xg"] == pytest.approx(out.loc[1013, "away_xg"])


# ---------- adjustments ----------

def target_game(**cols):
    rows = tor_mtl_history() + [dict(d=day(10), home="TOR", away="MTL", hg=0, ag=0, cols=cols)]
    return build(rows)


def test_adjustment_skipped_when_not_in_use():
    p = replace(NO_ADJ, home_ice=0.1, b2b=-0.2, travel_per_1000mi=-0.05, tz_jump=-0.03)
    cols = dict(away_b2b=True, home_travel_miles=2000.0, away_tz_jump=True)
    games, tg, gg = target_game(**cols)
    h0, a0 = xg_of(games, tg, gg, 1006, p)
    for name, c_home in [("home", 0.1), ("b2b", 0.2), ("travel", -0.1), ("tz", 0.03)]:
        h, a = xg_of(games, tg, gg, 1006, replace(p, use=frozenset({name})))
        assert h == pytest.approx(h0 * np.exp(c_home)) and a == pytest.approx(a0 * np.exp(-c_home)), name
    h, a = xg_of(games, tg, gg, 1006, replace(p, use=frozenset({"home", "b2b", "travel", "tz"})))
    assert h == pytest.approx(h0 * np.exp(0.23)) and a == pytest.approx(a0 * np.exp(-0.23))


def test_neutral_site_has_no_home_ice():
    p = replace(NO_ADJ, use=frozenset({"home"}))
    assert np.allclose(xg_of(*target_game(neutral=True), 1006, p), xg_of(*target_game(), 1006, NO_ADJ))
    assert not np.allclose(xg_of(*target_game(), 1006, p), xg_of(*target_game(), 1006, NO_ADJ))


def test_missing_rest_and_travel_count_as_none():
    p = RatingParams.load(DEFAULT_PARAMS_PATH)
    na = dict(home_b2b=pd.NA, away_b2b=pd.NA, home_travel_miles=np.nan, away_travel_miles=np.nan,
              home_tz_jump=pd.NA, away_tz_jump=pd.NA)
    assert np.allclose(xg_of(*target_game(**na), 1006, p),
                       xg_of(*target_game(), 1006, replace(p, use=frozenset({"home"}))))


# ---------- params ----------

def test_params_load_and_roundtrip(tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps(START))
    p = RatingParams.load(f)
    assert p.half_life_games == 30 and p.goalie_prior_xga == 60 and p.use == frozenset({"home", "b2b", "travel", "tz"})
    f2 = tmp_path / "roundtrip.json"
    f2.write_text(json.dumps(p.to_dict()))
    assert RatingParams.load(f2) == p


def test_tuned_params_file_loads():
    p = RatingParams.load(DEFAULT_PARAMS_PATH)
    assert p.use <= {"home", "b2b", "travel", "tz"}


# ---------- speed ----------

def test_speed_20000_games():
    games, tg, gg = synthetic_league(n_teams=32, seasons=tuple(range(2008, 2024)), days=79, seed=2)
    assert len(games) >= 20000
    t = time.perf_counter()
    out = expected_goals(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH))
    elapsed = time.perf_counter() - t
    print(f"\n20,000-game league: {elapsed:.1f} s")
    assert out.home_xg.notna().sum() > 19900 and elapsed < 60


# ---------- review fixes ----------

def test_starter_ids_as_digit_strings_are_matched():
    hot = [dict(d=day(i), home="TOR", away="MTL", hg=2, ag=1, hxg=3, axg=3, hs=7, as_=8) for i in range(6)]
    rows = hot + [dict(d=day(10), home="SEA", away="MTL", hg=0, ag=0, as_=8)]
    games, tg, gg = build(rows)
    want = xg_of(games, tg, gg, 1006)
    games["home_starter_id"] = games.home_starter_id.map(lambda x: pd.NA if pd.isna(x) else str(x))
    games["away_starter_id"] = games.away_starter_id.map(lambda x: pd.NA if pd.isna(x) else f"{x}.0")
    assert np.allclose(xg_of(games, tg, gg, 1006), want)


def test_unmatched_starter_ids_raise():
    games, tg, gg = synthetic_league(seasons=(2015,), days=10)
    games["home_starter_id"] = "G" + games.home_starter_id.astype(str)
    with pytest.raises(ValueError, match="starter ids never found"):
        expected_goals(games, tg, gg, NO_ADJ)


def test_playoff_rows_in_games_refused():
    games, tg, gg = build(tor_mtl_history(3))
    games["playoff"] = [False, False, True]
    with pytest.raises(ValueError, match="playoff"):
        expected_goals(games, tg, gg, NO_ADJ)
    games["playoff"] = False
    expected_goals(games, tg, gg, NO_ADJ)
