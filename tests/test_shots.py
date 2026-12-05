"""Shot-file slimming, the goal-count check, and the fetch_shots / fetch_results studies (no network)."""
import datetime as dt
import zipfile

import pandas as pd
import pytest

from nhl import settings
from nhl.ingest.shots import check_goal_counts, slim_shots
from scripts.studies import fetch_results, fetch_shots


def shot_rows(game, goals_home=1, goals_away=1, playoff=0):
    rows = []
    for team, n in (("TOR", goals_home), ("BOS", goals_away)):
        for i in range(max(n, 1)):
            rows.append(dict(game_id=game, season=2023, isPlayoffGame=playoff, period=1, time=100 + i,
                             homeTeamCode="TOR", awayTeamCode="BOS", teamCode=team, isHomeTeam=int(team == "TOR"),
                             goal=int(i < n), shotOnEmptyNet=0, homeEmptyNet=0, awayEmptyNet=0, homeTeamGoals=0,
                             awayTeamGoals=0, goalieIdForShot=None if i else 8.0, homeTeamWon=1))
    return rows


def make_zip(path, rows):
    csv = path.with_suffix(".csv")
    pd.DataFrame(rows).to_csv(csv, index=False)
    with zipfile.ZipFile(path, "w") as z:
        z.write(csv, "shots_2023.csv")
    return path


def team_games(ids, season=2023):
    rows = [dict(game_id=season * 1_000_000 + g, season=season, team=t, is_home=t == "TOR", goals_for=1,
                 playoff=False, game_date=dt.date(2023, 10, 10)) for g in ids for t in ("TOR", "BOS")]
    return pd.DataFrame(rows)


def test_slim_keeps_regular_season_only(tmp_path):
    z = make_zip(tmp_path / "s.zip", shot_rows(20001) + shot_rows(30001, playoff=1))
    out = slim_shots(z)
    assert set(out.game_id) == {2023020001} and out.is_goal.any()
    assert str(out.goalie_id.dtype) == "Int64"


def test_game_id_matches_team_games_format(tmp_path):
    out = slim_shots(make_zip(tmp_path / "s.zip", shot_rows(20001)))
    assert set(out.game_id) <= set(team_games([20001]).game_id)
    assert check_goal_counts(out, team_games([20001]), 2023).startswith("0 of 1")


def test_goal_count_check_blocks_when_off(tmp_path):
    ids = range(20001, 20101)  # 100 games, 2 with an extra goal = 2% off
    rows = [r for g in ids for r in shot_rows(g, goals_home=2 if g in (20001, 20002) else 1)]
    out = slim_shots(make_zip(tmp_path / "s.zip", rows))
    with pytest.raises(ValueError, match="Season 2023"):
        check_goal_counts(out, team_games(ids), 2023)


def test_fetch_shots_writes_good_season_and_fails_bad_one(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    (tmp_path / "work").mkdir()
    pd.concat([team_games([20001], 2015), team_games([20001], 2016)]).to_parquet(tmp_path / "work" / "team_games.parquet")
    monkeypatch.setattr(fetch_shots, "SEASONS", [2015, 2016])
    good, bad = shot_rows(20001), shot_rows(20001, goals_home=3)

    def fake_download(url, dest, get=None):
        rows = good if "2015" in url else bad
        for r in rows:
            r["season"] = 2015 if "2015" in url else 2016
        return make_zip(dest, rows)

    monkeypatch.setattr(fetch_shots, "download", fake_download)
    assert fetch_shots.run(str(tmp_path / "out")) == 1
    assert (tmp_path / "raw" / "shots" / "shots_slim_2015.parquet").exists()
    assert not (tmp_path / "raw" / "shots" / "shots_slim_2016.parquet").exists()
    assert "2016: FAILED" in (tmp_path / "out" / "report.md").read_text()


# ---- fetch_results ----
def score_json(day, ids):
    games = [dict(id=i, gameDate=day, gameState="OFF", gameType=int(str(i)[4:6]), homeTeam=dict(abbrev="TOR", score=3),
                  awayTeam=dict(abbrev="BOS", score=2), gameOutcome=dict(lastPeriodType="OT")) for i in ids]
    return dict(currentDate=day, games=games)


class Resp:
    def __init__(self, js): self.js = js
    def raise_for_status(self): pass
    def json(self): return self.js


def setup_results(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    (tmp_path / "work").mkdir()
    rows = [dict(game_id=2023020001, game_date=dt.date(2023, 10, 10), team="TOR", playoff=False),
            dict(game_id=2023020002, game_date=dt.date(2023, 10, 11), team="TOR", playoff=False)]
    pd.DataFrame(rows).to_parquet(tmp_path / "work" / "team_games.parquet")


def test_results_filters_regular_season_and_skips_covered_dates(tmp_path, monkeypatch):
    setup_results(tmp_path, monkeypatch)
    calls = []
    data = {"2023-10-10": [2023020001, 2023030001], "2023-10-11": [2023020002]}

    def get(url, timeout=30):
        calls.append(url)
        day = url.rsplit("/", 1)[1]
        return Resp(score_json(day, data[day]))

    assert fetch_results.run(str(tmp_path / "o1"), get=get, sleep=lambda s: None) == 0
    saved = pd.read_parquet(tmp_path / "raw" / "results_history.parquet")
    assert sorted(saved.game_id) == [2023020001, 2023020002]  # playoff game dropped
    assert len(calls) == 2
    assert fetch_results.run(str(tmp_path / "o2"), get=get, sleep=lambda s: None) == 0
    assert len(calls) == 2  # nothing refetched


def test_results_missing_game_exits_1(tmp_path, monkeypatch):
    setup_results(tmp_path, monkeypatch)
    get = lambda url, timeout=30: Resp(score_json(url.rsplit("/", 1)[1], []))  # noqa: E731
    assert fetch_results.run(str(tmp_path / "o"), get=get, sleep=lambda s: None) == 1
    assert "2023020001" in (tmp_path / "o" / "report.md").read_text()
