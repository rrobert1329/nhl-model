"""Tests for the daily data run, using a generated fake league served through a fake web `get`."""
import io
import json
import zipfile
from datetime import date, timedelta

import pandas as pd
import pytest
import requests

from nhl import settings
from nhl.teams import TEAM_CODES
from scripts import update_data

DAY = date(2026, 12, 4)
CODES = sorted(TEAM_CODES)


def make_games(season, first_day, last_day, skip_team=None, per_day=16):
    """Up to per_day games every day (16 = every team plays), so there are no gaps and 2 rows per game."""
    rows, n, d = [], 1, first_day
    while d <= last_day:
        order = CODES[n % 32:] + CODES[:n % 32]
        for h, a in list(zip(order[0::2], order[1::2]))[:per_day]:
            if skip_team not in (h, a):
                rows.append((season * 1000000 + 20000 + n * 100 + len(rows) % 100, d, h, a))
        n, d = n + 1, d + timedelta(days=1)
    return rows


def history(last_season, skip=()):
    """Short fake seasons 2008..last_season (4 games a day, Oct 8 - Apr 15) so the "every past season is present" check passes."""
    return [g for s in range(2008, last_season + 1) if s not in skip
            for g in make_games(s, date(s, 10, 8), date(s + 1, 4, 15), per_day=4)]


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
    def __init__(self, body, ctype, status=200):
        self.body, self.headers = body, {"Content-Length": str(len(body)) if isinstance(body, bytes) else None}
        self.ctype, self.status_code = ctype, status

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def iter_content(self, n): yield self.body
    def json(self): return self.body


def fake_get(games, today_pairs, day=DAY, extra_final=(), fail_on=None, goalie_games=None, goalie_status=200):
    def get(url, **kw):
        if fail_on and fail_on in url:
            raise ConnectionError("network down")
        if url == settings.MP_TEAM_GAMES_URL:
            return Reply(team_csv(games), "csv")
        if "/goalies/" in url:
            return Reply(goalie_zip(games if goalie_games is None else goalie_games), "zip", goalie_status)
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
    return history(2025) + make_games(2026, date(2026, 10, 8), DAY - timedelta(days=1))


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
    games = history(2025) + make_games(2026, date(2026, 10, 8), DAY - timedelta(days=1), skip_team="SEA")
    assert update_data.run(DAY, get=fake_get(games, [("SEA", "BOS")])) == 1
    assert "These teams are missing: SEA" in report()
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
    assert update_data.run(day, get=fake_get(history(2025), [("TOR", "BOS")], day=day)) == 0
    assert "WARN" in report(day)


def stored(dirs):
    """Everything on disk except the report, which every run rewrites."""
    out = files(dirs)
    out.pop(f"reports/data_{DAY}.md", None)
    return out


def test_december_run_missing_the_whole_current_season_blocks(dirs):
    assert update_data.run(DAY, get=fake_get(history(2025), [("TOR", "BOS")])) == 1
    assert "All 32 teams present" in report() and "BLOCK" in report()
    assert not settings.WORK_DIR.exists()


def test_wrong_season_label_blocks(dirs, season_games, monkeypatch):
    real = update_data.load_team_games
    monkeypatch.setattr(update_data, "load_team_games", lambda p: real(p).assign(season=lambda d: d.season + 1))
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")])) == 1
    assert "Season labels match game dates" in report() and not settings.WORK_DIR.exists()


def test_missing_old_season_blocks_and_names_it(dirs):
    games = history(2025, skip=[2015]) + make_games(2026, date(2026, 10, 8), DAY - timedelta(days=1))
    assert update_data.run(DAY, get=fake_get(games, [("TOR", "BOS")])) == 1
    assert "2015-16" in report() and not settings.WORK_DIR.exists()


def test_goalie_history_missing_a_season_blocks_and_names_it(dirs, season_games):
    goalies = [g for g in season_games if g[1].year != 2011 and not (g[1].year == 2010 and g[1].month > 8)]  # drops season 2010-11
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")], goalie_games=goalies)) == 1
    assert "2010-11" in report() and not settings.WORK_DIR.exists()


def test_every_game_needs_exactly_one_home_row(dirs, season_games, monkeypatch):
    real = update_data.load_team_games
    monkeypatch.setattr(update_data, "load_team_games", lambda p: real(p).assign(is_home=False))  # like "HOME" being renamed
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")])) == 1
    assert "exactly one home row" in report()


def test_first_days_of_season_missing_team_is_only_a_warning(dirs):
    day = date(2026, 10, 9)
    games = history(2025) + make_games(2026, date(2026, 10, 8), date(2026, 10, 8), skip_team="SEA")
    assert update_data.run(day, get=fake_get(games, [("TOR", "BOS")], day=day)) == 0
    assert "WARN" in report(day) and "These teams are missing" in report(day)


def test_goalie_zip_not_published_yet_before_oct_20_is_a_warning(dirs):
    day = date(2026, 9, 20)
    settings.RAW_DIR.mkdir(parents=True)
    (settings.RAW_DIR / "goalies_2008_to_2025.zip").write_bytes(goalie_zip(history(2025)))
    assert update_data.run(day, get=fake_get(history(2025), [], day=day, goalie_status=404)) == 0
    assert "WARN" in report(day) and "goalies_2026.zip" in report(day)


def test_goalie_zip_404_after_oct_20_blocks(dirs, season_games):
    assert update_data.run(DAY, get=fake_get(season_games, [], goalie_status=404)) == 1


def test_failure_while_saving_is_reported_as_possibly_partial(dirs, season_games, monkeypatch):
    real = pd.DataFrame.to_parquet
    def flaky(self, path, *a, **kw):
        if "goalie_games" in str(path):
            raise OSError("disk full")
        return real(self, path, *a, **kw)
    monkeypatch.setattr(pd.DataFrame, "to_parquet", flaky)
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")])) == 1
    assert "BLOCKED while saving: some files may be partly updated" in report()
    assert not (settings.RAW_DIR / "sizes.json").exists()  # written last, so a failed save never records new sizes


def test_second_run_with_shorter_team_file_blocks_and_keeps_files(dirs, season_games):
    assert update_data.run(DAY, get=fake_get(season_games, [("TOR", "BOS")])) == 0
    before = stored(dirs)
    shorter = [g for g in season_games if g[1] < DAY - timedelta(days=30)]
    assert update_data.run(DAY, get=fake_get(shorter, [("TOR", "BOS")])) == 1
    assert "all_teams.csv not shrunk" in report() and "BLOCK" in report()
    assert stored(dirs) == before


def history_get(games, calls, **kw):
    """fake_get that also answers /score/<any date> from the fake league, recording which dates were asked for."""
    base = fake_get(games, [("TOR", "BOS")], **kw)
    def get(url, **k):
        if "/score/" in url and not url.endswith(str(DAY - timedelta(days=1))):
            d = date.fromisoformat(url.rsplit("/", 1)[1])
            calls.append(d)
            return Reply(score_json(games, d), "json")
        return base(url, **k)
    return get


def drop_home_flag(team, n, monkeypatch):
    """Make MoneyPuck mark `team`'s first n home games as not-home (like the Phoenix rows in 2011-14)."""
    real = update_data.load_team_games
    def load(p):
        df = real(p)
        hit = df[(df.team == team) & df.is_home].game_id.head(n)
        return df.assign(is_home=df.is_home & ~df.game_id.isin(hit))
    monkeypatch.setattr(update_data, "load_team_games", load)


def test_missing_home_flags_are_repaired_from_nhl_schedule(dirs, season_games, monkeypatch):
    drop_home_flag("UTA", 3, monkeypatch)
    calls = []
    assert update_data.run(DAY, get=history_get(season_games, calls)) == 0
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    assert (tg.groupby("game_id").is_home.sum() == 1).all()
    assert "repaired from the NHL schedule for 3 new games" in report()
    assert len(json.loads((settings.RAW_DIR / "home_fixes.json").read_text())) == 3
    # Second run uses the saved fixes: no more history lookups.
    calls.clear()
    assert update_data.run(DAY, get=history_get(season_games, calls)) == 0
    assert calls == []
    # Known repairs are no longer a warning; only new ones would be.
    assert "| Home/away repaired | PASS |" in report() and "3 known games" in report()
    assert "Data OK**" in report() or "**Data OK**" in report()


def test_home_flag_the_nhl_schedule_cannot_confirm_still_blocks(dirs, season_games, monkeypatch):
    drop_home_flag("UTA", 2, monkeypatch)
    calls = []
    get = history_get([], calls)  # the NHL "knows" no historical games
    base = fake_get(season_games, [("TOR", "BOS")])
    def mixed(url, **k):
        return get(url, **k) if "/score/" in url and not url.endswith(str(DAY - timedelta(days=1))) else base(url, **k)
    assert update_data.run(DAY, get=mixed) == 1
    assert "| Each game has exactly one home row | BLOCK |" in report()


def test_too_many_missing_home_flags_is_not_repaired(dirs, season_games, monkeypatch):
    real = update_data.load_team_games
    monkeypatch.setattr(update_data, "load_team_games", lambda p: real(p).assign(is_home=False))
    calls = []
    assert update_data.run(DAY, get=history_get(season_games, calls)) == 1
    assert calls == []  # a format change, not a quirk: no thousands of lookups
