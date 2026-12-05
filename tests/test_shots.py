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


def _season_with_bad_games(tmp_path, n_bad):
    ids = range(20001, 20101)  # 100 games
    rows = [r for g in ids for r in shot_rows(g, goals_home=2 if g < 20001 + n_bad else 1)]
    return slim_shots(make_zip(tmp_path / "s.zip", rows)), team_games(ids)


def test_goal_count_check_passes_at_2_percent_and_lists_them(tmp_path):
    out, tg = _season_with_bad_games(tmp_path, 2)
    msg = check_goal_counts(out, tg, 2023)
    assert msg.startswith("2 of 100") and "game 2023020001" in msg


def test_goal_count_check_blocks_at_4_percent(tmp_path):
    out, tg = _season_with_bad_games(tmp_path, 4)
    with pytest.raises(ValueError, match="Season 2023"):
        check_goal_counts(out, tg, 2023)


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


def test_results_check_ignores_games_outside_fetched_dates(tmp_path, monkeypatch):
    setup_results(tmp_path, monkeypatch)
    old = pd.DataFrame([dict(game_id=2014020001, game_date=dt.date(2014, 10, 10), team="TOR", playoff=False),
                        dict(game_id=2025020001, game_date=dt.date(2025, 10, 10), team="TOR", playoff=False)])
    path = tmp_path / "work" / "team_games.parquet"
    pd.concat([pd.read_parquet(path), old]).to_parquet(path)
    data = {"2023-10-10": [2023020001], "2023-10-11": [2023020002]}
    get = lambda url, timeout=30: Resp(score_json(url.rsplit("/", 1)[1], data[url.rsplit("/", 1)[1]]))  # noqa: E731
    assert fetch_results.run(str(tmp_path / "o"), get=get, sleep=lambda s: None) == 0


def test_goal_check_accepts_shootout_goal_in_period_5_but_not_real_mismatch():
    def row(game, team, period, goal=True):
        return dict(game_id=game, team=team, period=period, is_goal=goal)
    # game 1: TOR 2 goals in periods 1-4 + shootout winner in period 5; team_games counts 3 for TOR, 2 for BOS
    shots = pd.DataFrame([row(1, "TOR", 1), row(1, "TOR", 3), row(1, "TOR", 5), row(1, "BOS", 2), row(1, "BOS", 4),
                          row(2, "TOR", 1), row(2, "BOS", 2)])
    tg = pd.DataFrame([dict(game_id=1, season=2023, team="TOR", goals_for=3, playoff=False),
                       dict(game_id=1, season=2023, team="BOS", goals_for=2, playoff=False),
                       dict(game_id=2, season=2023, team="TOR", goals_for=1, playoff=False),
                       dict(game_id=2, season=2023, team="BOS", goals_for=1, playoff=False)])
    assert check_goal_counts(shots, tg, 2023).startswith("0 of 2")
    tg.loc[(tg.game_id == 2) & (tg.team == "BOS"), "goals_for"] = 4
    assert check_goal_counts(shots, tg, 2023, max_bad=0.6).startswith("1 of 2")


def test_results_carry_venue_fields_and_refetch_old_file(tmp_path, monkeypatch):
    setup_results(tmp_path, monkeypatch)
    # an old file saved without the venue columns: its dates must be fetched again
    old = pd.DataFrame([dict(game_id=2023020001, game_date=dt.date(2023, 10, 10), home="TOR", away="BOS",
                             home_goals=3, away_goals=2, last_period="OT")])
    (tmp_path / "raw").mkdir()
    old.to_parquet(tmp_path / "raw" / "results_history.parquet")

    def get(url, timeout=30):
        day = url.rsplit("/", 1)[1]
        js = score_json(day, [2023020001] if day == "2023-10-10" else [2023020002])
        if day == "2023-10-10":
            js["games"][0].update(neutralSite=True, venue={"default": "Avicii Arena"}, venueTimezone="Europe/Stockholm")
        return Resp(js)

    assert fetch_results.run(str(tmp_path / "o"), get=get, sleep=lambda s: None) == 0
    r = pd.read_parquet(tmp_path / "raw" / "results_history.parquet").set_index("game_id")
    assert len(r) == 2
    assert r.loc[2023020001, "neutral_site"] and r.loc[2023020001, "venue_tz"] == "Europe/Stockholm"
    assert r.loc[2023020001, "venue"] == "Avicii Arena"
    assert not r.loc[2023020002, "neutral_site"]
