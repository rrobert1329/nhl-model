"""Tests for the daily data run, using a generated fake league served through a fake web `get`."""
import io
import json
import zipfile
from datetime import date, timedelta

import pandas as pd
import pytest

from nhl import settings
from nhl.teams import TEAM_CODES
from scripts import update_data

DAY = date(2026, 12, 4)
CODES = sorted(TEAM_CODES)


def make_games(season, first_day, last_day, skip_team=None):
    """One game per pair of teams per day, every day, so there are no gaps and 2 rows per game."""
    rows, n, d = [], 1, first_day
    while d <= last_day:
        order = CODES[n % 32:] + CODES[:n % 32]
        for h, a in zip(order[0::2], order[1::2]):
            if skip_team not in (h, a):
                rows.append((season * 1000000 + 20000 + n * 100 + len(rows) % 100, d, h, a))
        n, d = n + 1, d + timedelta(days=1)
    return rows


def team_csv(games):
    out = []
    for gid, d, h, a in games:
        for t, o, side in ((h, a, "HOME"), (a, h, "AWAY")):
            out.append(dict(gameId=gid, season=gid // 1000000, gameDate=d.strftime("%Y%m%d"), playerTeam=t, opposingTeam=o,
                            home_or_away=side, situation="all", goalsFor=3, goalsAgainst=2, xGoalsFor=2.5, xGoalsAgainst=2.0,
                            scoreVenueAdjustedxGoalsFor=2.4, scoreVenueAdjustedxGoalsAgainst=2.1, iceTime=3600, playoffGame=0))
    return pd.DataFrame(out).to_csv(index=False).encode()


def goalie_zip(games):
    rows = [dict(playerId=hash(t) % 9000, name=f"G {t}", gameId=gid, season=gid // 1000000, gameDate=d.strftime("%Y%m%d"),
                 playerTeam=t, situation="all", icetime=3600, xGoals=2.0, goals=2) for gid, d, h, a in games for t in (h, a)]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("goalies.csv", pd.DataFrame(rows).to_csv(index=False))
    return buf.getvalue()


def score_json(games, day, extra=()):
    done = [dict(id=gid, gameDate=str(d), gameState="OFF", gameType=2, homeTeam=dict(abbrev=h, score=3),
                 awayTeam=dict(abbrev=a, score=2), gameOutcome=dict(lastPeriodType="REG")) for gid, d, h, a in games if d == day]
    return dict(currentDate=str(day), games=done + list(extra))


def schedule_json(day, pairs):
    games = [dict(id=2026029000 + i, gameType=2, startTimeUTC=f"{day}T23:00:00Z", gameState="FUT", gameScheduleState="OK",
                  homeTeam=dict(abbrev=h), awayTeam=dict(abbrev=a)) for i, (h, a) in enumerate(pairs)]
    return dict(gameWeek=[dict(date=str(day), games=games)])


class Reply:
    def __init__(self, body, ctype):
        self.body, self.headers = body, {"Content-Length": str(len(body)) if isinstance(body, bytes) else None}
        self.ctype = ctype

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def raise_for_status(self): pass
    def iter_content(self, n): yield self.body
    def json(self): return self.body


def fake_get(games, today_pairs, day=DAY, extra_final=(), fail_on=None):
    def get(url, **kw):
        if fail_on and fail_on in url:
            raise ConnectionError("network down")
        if url == settings.MP_TEAM_GAMES_URL:
            return Reply(team_csv(games), "csv")
        if "/goalies/" in url:
            return Reply(goalie_zip(games), "zip")
        if "/score/" in url:
            return Reply(score_json(games, day - timedelta(days=1), extra_final), "json")
        if "/schedule/" in url:
            return Reply(schedule_json(day, today_pairs), "json")
        raise AssertionError(f"unexpected url {url}")
    return get


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    for name, sub in (("RAW_DIR", "raw"), ("WORK_DIR", "work"), ("REPORT_DIR", "reports")):
        monkeypatch.setattr(settings, name, tmp_path / sub)
    return tmp_path


@pytest.fixture
def season_games():
    return make_games(2026, date(2026, 10, 8), DAY - timedelta(days=1))


def files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def report(day=DAY):
    return (settings.REPORT_DIR / f"data_{day}.md").read_text()


def test_clean_run_writes_outputs(dirs, season_games):
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")])) == 0
    for name in ("team_games", "goalie_games", "results", "schedule_today"):
        assert (settings.WORK_DIR / f"{name}.parquet").exists()
    assert (settings.RAW_DIR / "sizes.json").exists()
    assert (settings.RAW_DIR / "nhl_api" / "score_2026-12-03.json").exists()
    assert len(pd.read_parquet(settings.WORK_DIR / "schedule_today.parquet")) == 1
    assert "Data OK" in report()


def test_truncated_file_blocks_and_keeps_old_outputs(dirs, season_games):
    settings.WORK_DIR.mkdir(parents=True)
    (settings.WORK_DIR / "team_games.parquet").write_bytes(b"old good data")
    settings.RAW_DIR.mkdir()
    (settings.RAW_DIR / "sizes.json").write_text(json.dumps({"all_teams.csv": 10**9}))
    before = files(dirs)
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")])) == 1
    after = files(dirs)
    after.pop(f"reports/data_{DAY}.md")
    assert after == before
    assert "BLOCK" in report() and "BLOCKED: nothing was updated" in report()


def test_moneypuck_lag_is_warning(dirs, season_games):
    late = dict(id=2026029999, gameDate="2026-12-03", gameState="FINAL", gameType=2, homeTeam=dict(abbrev="TOR", score=1),
                awayTeam=dict(abbrev="BOS", score=0), gameOutcome=dict(lastPeriodType="REG"))
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")], extra_final=[late])) == 0
    assert "WARN" in report() and "Data OK with warnings" in report()


def test_team_without_games_blocks(dirs):
    games = make_games(2026, date(2026, 10, 8), DAY - timedelta(days=1), skip_team="SEA")
    assert update_data.run(DAY, get=fake_get(games, [("SEA", "BOS")])) == 1
    assert "have no games this season" in report()
    assert not settings.WORK_DIR.exists()


def test_exception_during_download_blocks_and_changes_nothing(dirs, season_games):
    before = files(dirs)
    assert update_data.run(DAY, get=fake_get(season_games, [], fail_on="all_teams")) == 1
    after = files(dirs)
    after.pop(f"reports/data_{DAY}.md")
    assert after == before
    assert "BLOCKED" in report() and "network down" in report()


def test_opening_day_is_a_warning(dirs):
    day = date(2026, 10, 7)
    last_season = make_games(2025, date(2025, 10, 8), date(2026, 4, 15))
    assert update_data.run(day, get=fake_get(last_season, [("TOR", "BOS")], day=day)) == 0
    assert "WARN" in report(day)
