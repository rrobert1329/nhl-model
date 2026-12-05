import json

import numpy as np
import pandas as pd
import pytest

from nhl.engine.ratings import DEFAULT_PARAMS_PATH, RatingParams
from scripts.studies import tune_ratings as tr
from tests.test_ratings import synthetic_league


def league_with_wins():
    """Tiny league: warm-up 2014, tuning 2015-2016, check 2022-2023 pretend labels are fine for the splitter
    only if seasons match the real split, so use 2014, 2015, 2022, 2023."""
    games, tg, gg = synthetic_league(n_teams=8, seasons=(2014, 2015, 2022, 2023), days=14)
    games["home_win"] = (games.home_goals > games.away_goals)
    return games, tg, gg


def test_keep_rule():
    # (tune_with, tune_without, check_with, check_without)
    assert tr.keep_adjustment(0.6900, 0.6906, 0.6903, 0.6900)        # gain 0.0006, check worse 0.0003 -> keep
    assert not tr.keep_adjustment(0.6900, 0.6904, 0.6900, 0.6900)    # gain only 0.0004 -> drop
    assert not tr.keep_adjustment(0.6900, 0.6906, 0.6906, 0.6900)    # check worse by 0.0006 -> drop


def test_locked_season_never_loaded(tmp_path):
    _, tg, gg = league_with_wins()
    late = tg.iloc[:2].copy()
    late["season"] = 2025
    tg2 = pd.concat([tg, late])
    tg3, gg3 = tr.restrict_seasons(tg2, gg)
    assert tg3.season.max() <= 2024
    with pytest.raises(ValueError, match="2025"):
        tr.refuse_locked(tg2)


def test_nan_raises():
    games, tg, gg = league_with_wins()
    p = RatingParams.load(DEFAULT_PARAMS_PATH)
    tune = games[games.season.between(2015, 2022)].copy()
    tune["home_xg"], tune["away_xg"] = 3.0, 3.0
    tune.loc[tune.index[0], "home_xg"] = np.nan
    with pytest.raises(ValueError, match="NaN"):
        tr.log_loss(tune)
    tune["home_xg"] = 3.0
    tune["home_win"] = tune.home_win.astype(object)
    tune.loc[tune.index[0], "home_win"] = pd.NA
    with pytest.raises(ValueError, match="NaN"):
        tr.log_loss(tune)


def test_check_seasons_scored_after_choice(monkeypatch):
    games, tg, gg = league_with_wins()
    seen = []
    real = tr.expected_goals

    def spy(g, t, k, p, unlock_locked=False):
        seen.append((g.season.max(), t.season.max()))
        return real(g, t, k, p, unlock_locked)

    monkeypatch.setattr(tr, "expected_goals", spy)
    best, search, _ = tr.optimise(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), maxiter=3)
    assert seen and max(max(s) for s in seen) <= tr.TUNE_LAST       # no check-season row reached the optimizer
    assert len(search) == len(seen)
    seen.clear()
    tr.score(games, tg, gg, best, tr.CHECK_FIRST, tr.CHECK_LAST)
    assert len(seen) == 1 and seen[0][0] >= tr.CHECK_FIRST


def test_end_to_end_writes_four_files(tmp_path, monkeypatch):
    games, tg, gg = league_with_wins()
    monkeypatch.setattr(tr, "load_inputs", lambda: (games, tg, gg))
    assert tr.run(str(tmp_path), maxiter=5) == 0
    for f in ["report.md", "search.csv", "keep_drop.csv", "best_params.json"]:
        assert (tmp_path / f).exists()
    kd = pd.read_csv(tmp_path / "keep_drop.csv")
    assert list(kd.adjustment) == ["home", "b2b", "travel", "tz"]
    best = json.loads((tmp_path / "best_params.json").read_text())
    assert set(best["use"]) == set(kd.adjustment[kd.keep])
    assert "log loss" in (tmp_path / "report.md").read_text()


def test_nan_in_search_gets_penalty_and_is_recorded(monkeypatch):
    games, tg, gg = league_with_wins()
    real, calls = tr.expected_goals, []

    def nan_second(g, t, k, p, unlock_locked=False):
        out = real(g, t, k, p, unlock_locked)
        calls.append(1)
        if len(calls) == 2:
            out["home_xg"] = np.nan
        return out

    monkeypatch.setattr(tr, "expected_goals", nan_second)
    best, search, _ = tr.optimise(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), maxiter=3)
    assert search[1]["tuning_log_loss"] == tr.PENALTY
    assert tr.score(games, tg, gg, best, tr.TUNE_FIRST, tr.TUNE_LAST) < 1   # final scoring is strict again


def test_budget_stop_still_finishes_and_search_csv_is_incremental(tmp_path, monkeypatch):
    games, tg, gg = league_with_wins()
    monkeypatch.setattr(tr, "load_inputs", lambda: (games, tg, gg))
    assert tr.run(str(tmp_path), maxiter=400, budget_min=0.0005) == 0
    for f in ["report.md", "search.csv", "keep_drop.csv", "best_params.json"]:
        assert (tmp_path / f).exists()
    assert "stopped on the time budget" in (tmp_path / "report.md").read_text()
    assert len(pd.read_csv(tmp_path / "search.csv")) >= 1


def test_initial_simplex_has_a_step_for_every_setting():
    x0 = tr._to_x(RatingParams.load(DEFAULT_PARAMS_PATH))
    s = tr._simplex(x0)
    assert s.shape == (10, 9) and (s[1:] != x0).sum() == 9
