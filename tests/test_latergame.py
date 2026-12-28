"""Tests for fitting late-game rates from shot data: tuning seasons only, normalized score effects, pulls, OT, shootouts."""
import numpy as np
import pandas as pd
import pytest

from nhl.engine.latergame import fit_latergame, fit_time_bands


def _shot(gid, season, t, shooter_home, goal=False, hgb=0, agb=0, hen=False, aen=False, period=None):
    return dict(game_id=gid, season=season, period=period or min(int(t // 1200) + 1, 3), game_seconds=t,
                team="HHH" if shooter_home else "AAA", is_home=shooter_home, is_goal=goal,
                shot_on_empty_net=(aen if shooter_home else hen), home_empty_net=hen, away_empty_net=aen,
                home_goals_before=hgb, away_goals_before=agb, goalie_id=1, home="HHH", away="AAA", home_won=True)


def _synthetic(season=2016, n=40, seed=0):
    """n games: home scores at 600 s, away shoots a lot; away pulls its goalie at 3480 s, home scores into the empty
    net at 3540 s in half the games. Every other game goes to OT (away wins at 3720 s) or a shootout (home wins)."""
    rng = np.random.default_rng(seed)
    shots, games = [], []
    for i in range(n):
        gid = season * 1_000_000 + i
        rows = [_shot(gid, season, 300, True), _shot(gid, season, 600, True, goal=True)]
        for t in rng.uniform(601, 3400, 20):
            rows.append(_shot(gid, season, float(t), False, hgb=1))
        rows.append(_shot(gid, season, 3420, False, hgb=1))  # goalie still in
        rows.append(_shot(gid, season, 3480, False, hgb=1, aen=True))
        en_goal = i % 2 == 0
        rows.append(_shot(gid, season, 3540, True, goal=en_goal, hgb=1, aen=True))
        shots += rows
        games.append(dict(game_id=gid, season=season, home_goals=2 if en_goal else 1, away_goals=0, home_win=True,
                          went_ot=False, last_period="REG"))
    for j in range(n, n + 10):  # tied games: OT goal (away) or shootout (home)
        gid = season * 1_000_000 + j
        ot = j % 2 == 0
        shots += [_shot(gid, season, 500, True), _shot(gid, season, 2000, False)]
        if ot:
            shots.append(_shot(gid, season, 3720, False, goal=True, period=4))
        games.append(dict(game_id=gid, season=season, home_goals=0 if ot else 1, away_goals=1 if ot else 0,
                          home_win=not ot, went_ot=True, last_period="OT" if ot else "SO"))
    return pd.DataFrame(shots), pd.DataFrame(games)


def test_fit_uses_tuning_seasons_only():
    shots, games = _synthetic(season=2023)
    with pytest.raises(ValueError, match="2015-2022"):
        fit_latergame(shots, games)
    s2, g2 = _synthetic(season=2016)
    with pytest.raises(ValueError, match="2015-2022"):
        fit_latergame(pd.concat([s2, shots]), g2)
    fit_latergame(s2, g2)  # tuning season is fine


def test_score_effect_time_weighted_average_is_one():
    shots, games = _synthetic()
    fit = fit_latergame(shots, games)
    occ = fit["_samples"]["score_minutes"]  # minutes spent in each lead state (both nets in)
    se = fit["score_effect"]
    avg = sum(occ[k] * se[k] for k in se) / sum(occ[k] for k in se)
    assert avg == pytest.approx(1.0, abs=1e-9)
    assert set(se) == {str(k) for k in range(-3, 4)}


def test_pull_share_and_empty_net_goals():
    shots, games = _synthetic()
    fit = fit_latergame(shots, games)
    ps = fit["pull_share"]
    assert ps["1"]["1"] > 0.5            # last minute, down one: net mostly empty
    assert ps["1"]["5"] == 0.0           # 5 minutes left: never pulled here
    assert fit["en_goal_against_mult"] > 1  # goals into the empty net come much faster than normal


def test_ot_rate_and_shootout_share():
    shots, games = _synthetic()
    fit = fit_latergame(shots, games)
    assert fit["shootout_home_win"] == 1.0
    assert fit["ot_goal_rate"] > 0


def test_en_offset_is_empty_net_goals_per_team_game():
    shots, games = _synthetic()  # 20 empty-net goals in 50 games
    assert fit_latergame(shots, games)["en_offset"] == pytest.approx(20 / 100)


def test_study_writes_sim_json_and_report(tmp_path, monkeypatch):
    import json
    from nhl import settings
    from scripts.studies import fit_latergame as study
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "raw")
    out = tmp_path / "out"
    assert study.run(str(out)) == 1 and "FAILED" in (out / "report.md").read_text()

    (tmp_path / "work").mkdir()
    (tmp_path / "raw" / "shots").mkdir(parents=True)
    tg, res = [], []
    for s in study.SEASONS:
        shots, games = _synthetic(season=s, n=6)
        shots = shots.replace({"HHH": "BOS", "AAA": "NYR"})
        shots.to_parquet(tmp_path / "raw" / "shots" / f"shots_slim_{s}.parquet")
        for k, g in enumerate(games.itertuples()):
            d = pd.Timestamp(f"{s}-11-01") + pd.Timedelta(days=2 * k)
            for team, opp, home, gf, ga in (("BOS", "NYR", True, g.home_goals, g.away_goals),
                                            ("NYR", "BOS", False, g.away_goals, g.home_goals)):
                tg.append(dict(game_id=g.game_id, season=s, game_date=d.date(), team=team, opponent=opp,
                               is_home=home, goals_for=gf, goals_against=ga, playoff=False))
            res.append(dict(game_id=g.game_id, game_date=d.date(), home="BOS", away="NYR", home_goals=g.home_goals,
                            away_goals=g.away_goals, last_period=g.last_period, neutral_site=False, venue="x",
                            venue_tz="America/New_York"))
    pd.DataFrame(tg).to_parquet(tmp_path / "work" / "team_games.parquet")
    pd.DataFrame(res).to_parquet(tmp_path / "raw" / "results_history.parquet")
    assert study.run(str(out)) == 0
    sim = json.loads((out / "sim.json").read_text())
    assert set(sim) == {"_notes", "score_effect", "pull_share", "en_goal_for_mult", "en_goal_against_mult",
                        "ot_goal_rate", "shootout_home_win", "en_offset"}
    report = (out / "report.md").read_text()
    assert "Share of games reaching overtime" in report and "Empty-net offset" in report


def test_one_time_band_equals_the_whole_game_fit():
    """D54: with a single 60-minute band the time-band fit must give back fit_latergame's score effects."""
    rng = np.random.default_rng(5)
    rows = []
    for g in range(300):
        hg = ag = 0
        for t in np.sort(rng.uniform(0, 3600, 40)):
            home, goal = bool(rng.random() < 0.5), bool(rng.random() < 0.08)
            late, d = t > 3400, hg - ag
            rows.append(dict(game_id=2016020000 + g, season=2016, period=3 if t > 2400 else 1, game_seconds=t,
                             team="BOS" if home else "NYR", is_home=home, is_goal=goal, shot_on_empty_net=False,
                             home_empty_net=late and d < 0, away_empty_net=late and d > 0, home_goals_before=hg,
                             away_goals_before=ag, home="BOS", away="NYR"))
            hg, ag = hg + (goal and home), ag + (goal and not home)
    shots = pd.DataFrame(rows)
    games = pd.DataFrame({"game_id": [], "season": [], "last_period": [], "home_win": []})
    one, whole = fit_time_bands(shots, (60,)), fit_latergame(shots, games)
    for k, v in whole["score_effect"].items():
        assert abs(one["score_effect_bands"][0][k] - v) < 1e-9
    three = fit_time_bands(shots, (40, 55, 60))
    assert len(three["score_effect_bands"]) == 3 and set(three["en_goal_for_mult"]) == {"1", "2", "3"}
