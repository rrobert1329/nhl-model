import numpy as np
import pandas as pd
import pytest

from nhl import settings
from nhl.engine.ratings import DEFAULT_PARAMS_PATH, RatingParams
from scripts.studies import history_run as hr
from scripts.studies import score_holdout as sh
from tests.test_history_run import SIM, league

P = RatingParams.load(DEFAULT_PARAMS_PATH)


def setup(tmp_path, monkeypatch, seasons, locked=True):
    """Fake inputs: a small league; work/history_predictions.parquet written; loaders patched."""
    games, tg, gg = league(seasons=seasons)
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    (tmp_path / "work").mkdir()
    # stands in for history_predictions.parquet: the model's 2023/2024 numbers from a tiny real run
    hr.predict(games[games.season <= 2024], tg, gg, P, SIM, n_sims=50, seed=0, seasons=[2023, 2024]).to_parquet(tmp_path / "work" / "history_predictions.parquet", index=False)
    if locked:
        monkeypatch.setattr(hr, "load_inputs", lambda: (games, tg, gg, None))
        monkeypatch.setattr(sh, "load_holdout_inputs", lambda: pytest.fail("dry run must not use the unlocked loader"))
    else:
        monkeypatch.setattr(sh, "load_holdout_inputs", lambda: (games, tg, gg, None))
        monkeypatch.setattr(sh, "EXPECTED_2025_GAMES", int((games.season == 2025).sum()))  # small fake league
    return games, tg, gg


def test_predict_defaults_still_refuse_2025():
    games, tg, gg = league(seasons=(2014, 2024, 2025))
    with pytest.raises(ValueError, match="2025"):
        hr.predict(games, tg, gg, P, SIM, n_sims=20, seed=1)


def test_predict_unlocked_keeps_only_asked_seasons():
    games, tg, gg = league(seasons=(2014, 2024, 2025))
    out = hr.predict(games, tg, gg, P, SIM, n_sims=20, seed=1, seasons=[2025], unlock=True)
    assert set(out.season) == {2025} and len(out) == (games.season == 2025).sum()


def test_dry_run_refuses_2025_rows(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2023, 2024, 2025))
    assert sh.run(str(tmp_path / "out"), sims=50, dry_run=True) == 1
    assert "locked" in (tmp_path / "out" / "report.md").read_text()
    assert not (tmp_path / "work" / "holdout_predictions.parquet").exists()


def test_dry_run_end_to_end(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2022, 2023, 2024))
    assert sh.run(str(tmp_path / "out"), sims=50, dry_run=True) == 0
    text = (tmp_path / "out" / "report.md").read_text()
    assert "DRY RUN - 2023-24/2024-25 only, no verdict" in text and "PHASE 3:" not in text
    assert "seen once (D25)" in text and "information only" in text and "known biased" in text
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["report.md"]
    assert not (tmp_path / "work" / "holdout_predictions.parquet").exists()


def test_frozen_never_sees_season_or_later(monkeypatch):
    games, tg, gg = league(seasons=(2014, 2022, 2023, 2024))
    seen = []
    real = hr.expected_goals

    def spy(g, t, k, params, unlock_locked=False):
        seen.append((g.season.min(), g.season.max(), t.season.max(), k.season.max(), unlock_locked))
        return real(g, t, k, params, unlock_locked=unlock_locked)

    monkeypatch.setattr(hr, "expected_goals", spy)
    out = sh.frozen_predictions(games, tg, gg, P, SIM, 2023, n_sims=20, seed=1)
    assert seen == [(2023, 2023, 2022, 2022, False)]
    assert list(out.columns) == ["game_id", "p_home_win"] and len(out) == (games.season == 2023).sum()


def test_frozen_unknown_starters_become_missing(monkeypatch):
    games, tg, gg = league(seasons=(2022, 2023))
    games.loc[games.season == 2023, "home_starter_id"] = 999_999   # never seen before 2023
    seen = {}
    real = hr.expected_goals

    def spy(g, t, k, params, unlock_locked=False):
        seen["g"] = g.copy()
        return real(g, t, k, params, unlock_locked=unlock_locked)

    monkeypatch.setattr(hr, "expected_goals", spy)
    sh.frozen_predictions(games, tg, gg, P, SIM, 2023, n_sims=20, seed=1)
    assert seen["g"].home_starter_id.isna().all()
    assert seen["g"].away_starter_id.notna().any()    # known goalies stay


def test_home_rate_uses_2015_to_2022_only():
    g = pd.DataFrame({"season": [2014, 2015, 2022, 2023, 2025], "home_win": [False, True, False, False, False]})
    assert sh.home_rate(g) == 0.5
    with pytest.raises(ValueError):
        sh.home_rate(g[g.season > 2022])


def test_verdict_fails_when_model_equals_frozen():
    rng = np.random.default_rng(0)
    p = rng.uniform(0.3, 0.7, 2000)
    d = pd.DataFrame({"season": 2025, "p_model": p, "p_frozen": p, "p_home": 0.55, "y": rng.random(2000) < p})
    rows = sh.rule1_rows(d)
    assert not sh.rule1_passed(rows)
    assert sh.verdict_line(False, True) == "PHASE 3: FAIL (rule 1)"
    assert sh.verdict_line(True, False) == "PHASE 3: FAIL (rule 2)"
    assert sh.verdict_line(False, False) == "PHASE 3: FAIL (rules 1 and 2)"
    assert sh.verdict_line(True, True) == "PHASE 3: PASS"


def test_official_without_2026_says_not_available(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2022, 2023, 2024, 2025), locked=False)
    assert sh.run(str(tmp_path / "out"), sims=50) == 0
    text = (tmp_path / "out" / "report.md").read_text()
    assert "not available" in text and ("PHASE 3: PASS" in text or "PHASE 3: FAIL" in text)
    for f in (tmp_path / "out" / "holdout_predictions.parquet", tmp_path / "work" / "holdout_predictions.parquet"):
        df = pd.read_parquet(f)
        assert set(df.season) == {2025} and {"p_home_win", "p_frozen", "p_home_rate"} <= set(df.columns)


def test_official_raises_when_history_misses_a_game(tmp_path, monkeypatch):
    games, _, _ = setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2022, 2023, 2024, 2025), locked=False)
    f = tmp_path / "work" / "history_predictions.parquet"
    pd.read_parquet(f).iloc[1:].to_parquet(f, index=False)
    assert sh.run(str(tmp_path / "out"), sims=50) == 1
    assert "missing from history_predictions" in (tmp_path / "out" / "report.md").read_text()


def test_holdout_loader_trims_dates_and_drops_2026_without_shots(tmp_path, monkeypatch):
    raw, work = tmp_path / "raw", tmp_path / "work"
    (raw / "shots").mkdir(parents=True), work.mkdir()
    monkeypatch.setattr(settings, "RAW_DIR", raw)
    monkeypatch.setattr(settings, "WORK_DIR", work)
    tg = pd.DataFrame({"game_id": [1, 2, 3], "season": [2025, 2026, 2026],
                       "game_date": pd.to_datetime(["2026-03-01", "2026-11-01", "2026-12-06"]).date})
    tg.to_parquet(work / "team_games.parquet"), tg.to_parquet(work / "goalie_games.parquet")
    pd.DataFrame({"game_id": [1, 2], "game_date": ["2026-03-01", "2026-11-01"]}).to_parquet(
        raw / "results_history.parquet")
    shots = pd.DataFrame({"game_id": [1], "goalie_id": [8], "period": 1, "game_seconds": 5, "is_home": True,
                          "home": "AAA", "away": "BBB"})
    for s in range(2015, 2026):
        shots.to_parquet(raw / "shots" / f"shots_slim_{s}.parquet")
    seen = {}

    def fake_build(t, g, r, st, last_season):
        seen.update(t=t, g=g, last=last_season)
        return pd.DataFrame({"season": t.season})

    monkeypatch.setattr(sh, "build_games", fake_build)
    sh.load_holdout_inputs()
    assert seen["last"] == 2026 and list(seen["t"].game_id) == [1] and list(seen["g"].game_id) == [1]
    shots.to_parquet(raw / "shots" / "shots_slim_2026.parquet")
    sh.load_holdout_inputs()
    assert list(seen["t"].game_id) == [1, 2]   # game 3 is after the last result date
    (raw / "shots" / "shots_slim_2020.parquet").unlink()
    with pytest.raises(FileNotFoundError, match="shots_slim_2020"):
        sh.load_holdout_inputs()


def test_official_stops_on_short_or_starterless_2025(tmp_path, monkeypatch):
    games, _, _ = setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2022, 2023, 2024, 2025), locked=False)
    monkeypatch.setattr(sh, "frozen_predictions", lambda *a, **k: pytest.fail("scored despite incomplete inputs"))
    monkeypatch.setattr(sh, "EXPECTED_2025_GAMES", 1312)
    assert sh.run(str(tmp_path / "out"), sims=50) == 1
    assert "expected exactly 1,312" in (tmp_path / "out" / "report.md").read_text()
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["report.md"]
    assert not (tmp_path / "work" / "holdout_predictions.parquet").exists()
    monkeypatch.setattr(sh, "EXPECTED_2025_GAMES", int((games.season == 2025).sum()))
    idx = games.index[games.season == 2025]
    games.loc[idx[: len(idx) // 50 + 1], "home_starter_id"] = pd.NA   # just over 1% (2% here)
    assert sh.run(str(tmp_path / "out"), sims=50) == 1
    assert "missing starter" in (tmp_path / "out" / "report.md").read_text()


def test_official_report_shows_missing_starter_shares(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2022, 2023, 2024, 2025), locked=False)
    assert sh.run(str(tmp_path / "out"), sims=50) == 0
    text = (tmp_path / "out" / "report.md").read_text()
    assert "## Data" in text and "2025-26:" in text and "missing starter in 0.0%" in text
    assert "2026-27: 0 games" in text


def test_inputs_only_shows_no_outcomes(tmp_path, monkeypatch):
    games, _, _ = setup(tmp_path, monkeypatch, seasons=(2014, 2023, 2024, 2025, 2026), locked=False)
    for mod, name in [(sh, "frozen_predictions"), (sh, "rule1_rows"), (sh, "build_report"), (sh, "home_rate"),
                      (sh, "_score"), (hr, "predict"), (sh, "log_loss"), (sh, "calibration_checks")]:
        monkeypatch.setattr(mod, name, lambda *a, _n=name, **k: pytest.fail(f"{_n} called in inputs-only"))
    assert sh.run(str(tmp_path / "out"), inputs_only=True) == 0
    text = (tmp_path / "out" / "report.md").read_text()
    for word in ("log loss", "PASS", "FAIL (rule", "home_win", "goals", "p_home"):
        assert word not in text
    assert "2026-27" in text and "Completeness check: **ok**" in text
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["report.md"]
    assert not (tmp_path / "work" / "holdout_predictions.parquet").exists()
    monkeypatch.setattr(sh, "EXPECTED_2025_GAMES", 1312)
    assert sh.run(str(tmp_path / "out"), inputs_only=True) == 1
    assert "not ok" in (tmp_path / "out" / "report.md").read_text()


def test_frozen_goalie_only_seen_in_playoffs_is_unknown(monkeypatch):
    games, tg, gg = league(seasons=(2022, 2023))
    gid = tg[tg.season == 2022].game_id.iloc[0]
    tg = tg.copy()
    tg.loc[tg.game_id == gid, "playoff"] = True
    extra = gg[gg.game_id == gid].iloc[:1].assign(goalie_id=888_888)
    gg = pd.concat([gg, extra], ignore_index=True)
    games.loc[games.season == 2023, "home_starter_id"] = 888_888
    seen = {}
    real = hr.expected_goals

    def spy(g, t, k, params, unlock_locked=False):
        seen["g"] = g.copy()
        return real(g, t, k, params, unlock_locked=unlock_locked)

    monkeypatch.setattr(hr, "expected_goals", spy)
    sh.frozen_predictions(games, tg, gg, P, SIM, 2023, n_sims=20, seed=1)
    assert seen["g"].home_starter_id.isna().all()


def test_official_run_refuses_a_second_time(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2022, 2023, 2024, 2025), locked=False)
    monkeypatch.setattr(sh, "load_holdout_inputs", lambda: pytest.fail("must stop before loading"))
    (tmp_path / "work" / "holdout_predictions.parquet").write_text("x")
    assert sh.run(str(tmp_path / "out"), sims=50) == 1
    text = (tmp_path / "out" / "report.md").read_text()
    assert "FAILED" in text and "already ran" in text and "2026-27" in text


def retune_setup(tmp_path, monkeypatch, sim_extra=None):
    games, tg, gg = setup(tmp_path, monkeypatch, seasons=(2014, 2015, 2022, 2023, 2024, 2025, 2026), locked=False)
    monkeypatch.setattr(hr, "load_sim", lambda: {**SIM, **(sim_extra or {})})
    (tmp_path / "work" / "holdout_predictions.parquet").write_text("official")
    return games


def test_retune_runs_with_official_file_and_leaves_it_alone(tmp_path, monkeypatch):
    retune_setup(tmp_path, monkeypatch)
    assert sh.run(str(tmp_path / "out"), sims=50, retune=True) == 0
    text = (tmp_path / "out" / "report.md").read_text()
    assert ("RETUNE: PASS" in text or "RETUNE: FAIL (" in text) and "small" in text and "seen" in text
    assert "known biased" in text and "2026-27" in text
    assert (tmp_path / "work" / "holdout_predictions.parquet").read_text() == "official"
    for f in (tmp_path / "out" / "retune_predictions.parquet", tmp_path / "work" / "retune_predictions.parquet"):
        assert set(pd.read_parquet(f).season) == {2025, 2026}
    assert not (tmp_path / "out" / "holdout_predictions.parquet").exists()


def test_plain_mode_still_refuses_and_retune_needs_official_first(tmp_path, monkeypatch):
    retune_setup(tmp_path, monkeypatch)
    assert sh.run(str(tmp_path / "out"), sims=50) == 1
    assert "already ran" in (tmp_path / "out" / "report.md").read_text()
    (tmp_path / "work" / "holdout_predictions.parquet").unlink()
    assert sh.run(str(tmp_path / "out"), sims=50, retune=True) == 1
    assert "has not run yet" in (tmp_path / "out" / "report.md").read_text()


def test_retune_shrink_applied_once_with_s_by_month(tmp_path, monkeypatch):
    retune_setup(tmp_path, monkeypatch, {"shrink": {"s_early": 0.5, "s_late": 0.9, "home_rate": 0.55}})
    calls = []
    import nhl.engine.calibrate as cal  # shrink_probs lives there now
    real = cal.shrink
    monkeypatch.setattr(cal, "shrink", lambda p, s, h: calls.append((np.array(p), np.array(s))) or real(p, s, h))
    assert sh.run(str(tmp_path / "out"), sims=50, retune=True) == 0
    assert len(calls) == 2   # once for the model, once for the frozen baseline
    out = pd.read_parquet(tmp_path / "work" / "retune_predictions.parquet")
    month = pd.to_datetime(out.game_date).dt.month
    p, s = calls[0]
    assert np.allclose(s, np.where(month.isin([10, 11]), 0.5, 0.9))
    assert np.allclose(out.p_home_win, real(out.p_home_win_raw, s, 0.55))


def test_retune_verdict_rules():
    assert sh.retune_verdict(True, True) == "RETUNE: PASS"
    assert sh.retune_verdict(False, True) == "RETUNE: FAIL (log loss)"
    assert sh.retune_verdict(True, False) == "RETUNE: FAIL (calibration)"
    assert sh.retune_verdict(False, False) == "RETUNE: FAIL (log loss and calibration)"
