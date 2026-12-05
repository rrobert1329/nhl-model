import numpy as np
import pandas as pd
import pytest

from nhl import settings
from nhl.engine.ratings import DEFAULT_PARAMS_PATH, RatingParams
from scripts.studies import history_run as hr
from scripts.studies.fit_latergame import real_en_games
from tests.test_ratings import synthetic_league

SIM = hr.load_sim()


def league(seasons=(2014, 2015, 2022, 2023)):
    games, tg, gg = synthetic_league(n_teams=8, seasons=seasons, days=14)
    games["home_win"] = games.home_goals > games.away_goals
    games["went_ot"] = games.home_goals == games.away_goals
    games["last_period"] = np.where(games.went_ot, "SO", "REG")
    return games, tg, gg


def test_history_stops_at_2024():
    games, tg, gg = league(seasons=(2014, 2015, 2024, 2025))
    games, tg, gg = hr.restrict_inputs(games, tg, gg)
    assert games.season.max() == 2024 and tg.season.max() == 2024
    out = hr.predict(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), SIM, n_sims=50, seed=1)
    assert out.season.min() == 2015 and out.season.max() == 2024
    # a 2025 row that slips past the filter is refused, never predicted
    late, _, _ = league(seasons=(2025,))
    with pytest.raises(ValueError, match="2025"):
        hr.predict(late, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), SIM, n_sims=50, seed=1)


def test_remove_en_applied(monkeypatch):
    games, tg, gg = league()
    seen = {}
    real = hr.simulate

    def spy(h, a, sim, n, seed):
        seen.setdefault("h", []).append(np.asarray(h).copy())
        return real(h, a, sim, n, seed)

    monkeypatch.setattr(hr, "simulate", spy)
    out = hr.predict(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), SIM, n_sims=20, seed=1)
    sent = np.concatenate(seen["h"])
    np.testing.assert_allclose(sent, np.maximum(out.home_xg.to_numpy() - SIM["en_offset"], 0.5))
    assert (sent < out.home_xg.to_numpy()).any()


def test_chunks_and_seed_reproducible():
    games, tg, gg = league()
    p = RatingParams.load(DEFAULT_PARAMS_PATH)
    a = hr.predict(games, tg, gg, p, SIM, n_sims=40, seed=7, chunk=10)
    b = hr.predict(games, tg, gg, p, SIM, n_sims=40, seed=7, chunk=10)
    pd.testing.assert_frame_equal(a, b)


def test_realism_table_shapes():
    games, tg, gg = league()
    out = hr.predict(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), SIM, n_sims=100, seed=1)
    real, sim = hr.total_goals_table(out.merge(games[["game_id", "home_goals", "away_goals"]], on="game_id"))
    assert len(real) == len(sim) == 11
    assert real.sum() == pytest.approx(1) and sim.sum() == pytest.approx(1)


def test_calibration_table_shape():
    games, tg, gg = league()
    out = hr.predict(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), SIM, n_sims=100, seed=1)
    y = out.merge(games[["game_id", "home_win"]], on="game_id").home_win
    cal = hr.calibration_table(out.p_home_win, y)
    assert len(cal) == 10 and cal.games.sum() == len(out)


def test_end_to_end(tmp_path, monkeypatch):
    games, tg, gg = league()
    shots = pd.DataFrame({"game_id": games.game_id.repeat(2).to_numpy(), "is_goal": True,
                          "shot_on_empty_net": [True, False] * len(games), "is_home": True, "period": 3,
                          "game_seconds": 3000, "home_goals_before": 2, "away_goals_before": 1})
    monkeypatch.setattr(hr, "load_inputs", lambda: (games, tg, gg, shots))
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    assert hr.run(str(tmp_path / "out"), sims=200, seed=3) == 0
    for f in (tmp_path / "out" / "history_predictions.parquet", tmp_path / "work" / "history_predictions.parquet"):
        df = pd.read_parquet(f)
        assert df.filter(regex=r"^p_h\d+_a\d+$").shape[1] == 121
        assert df.season.min() >= 2015 and df.season.max() <= 2024 and len(df) > 0
        assert df.model_version.notna().all()
    text = (tmp_path / "out" / "report.md").read_text()
    assert "Tuning seasons" in text and "Check seasons" in text and "empty-net" in text.lower()


def test_chunk_size_keeps_order_and_columns():
    games, tg, gg = league()
    p = RatingParams.load(DEFAULT_PARAMS_PATH)
    a = hr.predict(games, tg, gg, p, SIM, n_sims=3000, seed=7, chunk=10)
    b = hr.predict(games, tg, gg, p, SIM, n_sims=3000, seed=7, chunk=10_000)
    assert (a.game_id.to_numpy() == b.game_id.to_numpy()).all()
    np.testing.assert_array_equal(a.home_xg, b.home_xg)
    np.testing.assert_allclose(a.p_home_win, b.p_home_win, atol=0.06)  # different random draws, same game
    np.testing.assert_allclose(a.home_xg_sim, np.maximum(a.home_xg - SIM["en_offset"], 0.5))
    np.testing.assert_allclose(a.away_xg_sim, np.maximum(a.away_xg - SIM["en_offset"], 0.5))


def test_nan_xg_refused(monkeypatch):
    games, tg, gg = league()
    real = hr.expected_goals

    def bad(*a, **k):
        x = real(*a, **k)
        x.loc[x.index[0], "home_xg"] = np.nan
        return x

    monkeypatch.setattr(hr, "expected_goals", bad)
    with pytest.raises(ValueError, match="no expected goals"):
        hr.predict(games, tg, gg, RatingParams.load(DEFAULT_PARAMS_PATH), SIM, n_sims=20, seed=1)


def test_total_goals_float_goals_and_nan():
    n = 121
    row = np.zeros(n, np.float32)
    row[3 * 11 + 2] = 1.0  # all simulated mass on 3-2
    d = pd.DataFrame([row] * 2, columns=hr.SCORE_COLS)
    d["home_goals"], d["away_goals"] = [3.0, 6.0], [2.0, 5.0]
    real, sim = hr.total_goals_table(d)
    assert real[5] == 0.5 and real[10] == 0.5 and sim[5] == 1.0
    d.loc[0, "home_goals"] = np.nan
    with pytest.raises(ValueError, match="1 games"):
        hr.total_goals_table(d)


def _shots(rows):
    return pd.DataFrame(rows, columns=["game_id", "is_goal", "shot_on_empty_net", "is_home", "period",
                                       "game_seconds", "home_goals_before", "away_goals_before"])


def test_real_en_games_use_simulator_definition():
    shots = _shots([
        (1, True, True, True, 3, 3500, 2, 1),    # home leads by 1, empty-net goal, last 5 min: counts
        (2, True, True, True, 3, 3500, 1, 1),    # tied: not the simulator's event
        (3, True, True, True, 3, 1000, 2, 1),    # too early
        (4, True, True, False, 3, 3500, 2, 1),   # away shoots while trailing: not a leader's goal
        (5, True, True, True, 3, 3500, 6, 1),    # lead of 5: outside 1-3
        (6, True, True, True, 4, 3500, 2, 1),    # overtime
    ])
    assert real_en_games(shots) == {1}


def test_average_total_compares_capped_with_capped():
    n = 121
    row = np.zeros(n, np.float32)
    row[10 * 11 + 5] = 1.0  # simulated 10-5 = total capped to 10
    d = pd.DataFrame([row], columns=hr.SCORE_COLS)
    d["home_goals"], d["away_goals"] = [10.0], [5.0]  # real total 15, capped 10
    d["went_ot"], d["last_period"], d["home_win"] = False, "REG", True
    d["p_home_win"], d["p_ot"], d["p_en_goal"] = 0.5, 0.2, 0.3
    d["home_xg_sim"], d["away_xg_sim"], d["game_id"] = 3.0, 3.0, 1
    text = "\n".join(hr._section("t", d, 0.5, SIM, set()))
    assert "real 10.000, simulated 10.000" in text and "10+ counted as 10 on both sides" in text
