import zipfile
from datetime import date
from pathlib import Path

import pytest
import requests

from nhl.ingest import moneypuck as mp

FIX = Path(__file__).parent / "fixtures"
TEAMS = FIX / "all_teams_sample.csv"


def test_keeps_all_situation_only():
    df = mp.load_team_games(TEAMS)
    assert len(df) == 6
    assert df.game_date.iloc[0] == date(2026, 10, 8)


def test_codes_normalized():
    df = mp.load_team_games(TEAMS)
    assert "TBL" in set(df.team) and "T.B" not in set(df.team) | set(df.opponent)


def test_home_flag():
    df = mp.load_team_games(TEAMS)
    row = df[(df.game_id == 2026020001) & (df.team == "TBL")].iloc[0]
    assert row.is_home and not row.playoff and row.opponent == "NYR" and row.goals_for == 3


def test_missing_column_raises(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text(TEAMS.read_text().replace("xGoalsFor", "xGF", 1))
    with pytest.raises(ValueError, match="xGoalsFor"):
        mp.load_team_games(p)


def test_goalies_csv_and_zip(tmp_path):
    z = tmp_path / "g.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.write(FIX / "goalies_sample.csv", "goalies.csv")
    for path in (FIX / "goalies_sample.csv", z):
        df = mp.load_goalie_games(path)
        assert len(df) == 2 and set(df.team) == {"TBL", "NYR"}
        assert df.goals_against.sum() == 5


class FakeResp:
    def __init__(self, body, length, encoding=None, wire=None):
        self.body, self.headers = body, {"Content-Length": str(length)}
        if encoding:
            self.headers["Content-Encoding"] = encoding
        self.raw = type("Raw", (), {"tell": lambda _s: wire})()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.closed = True

    def raise_for_status(self):
        pass

    def iter_content(self, n):
        yield self.body


def test_download_keeps_old_file_on_short_read(tmp_path):
    dest = tmp_path / "all_teams.csv"
    dest.write_text("old")
    with pytest.raises(IOError):
        mp.download("http://x", dest, get=lambda *a, **k: FakeResp(b"abc", 10))
    assert dest.read_text() == "old"
    assert not (tmp_path / "all_teams.csv.part").exists()


def test_download_success(tmp_path):
    dest = tmp_path / "all_teams.csv"
    mp.download("http://x", dest, get=lambda *a, **k: FakeResp(b"abc", 3))
    assert dest.read_text() == "abc"


def test_download_http_error_keeps_old_file(tmp_path):
    dest = tmp_path / "a.csv"
    dest.write_text("old")

    def bad(*a, **k):
        r = FakeResp(b"", 0)
        r.raise_for_status = lambda: (_ for _ in ()).throw(requests.HTTPError("503"))
        return r

    with pytest.raises(requests.HTTPError):
        mp.download("http://x", dest, get=bad)
    assert dest.read_text() == "old"


def test_download_gzip_uses_wire_bytes(tmp_path):
    dest = tmp_path / "a.csv"
    mp.download("http://x", dest, get=lambda *a, **k: FakeResp(b"decoded-longer", 5, "gzip", 5))
    assert dest.read_text() == "decoded-longer"


def test_download_gzip_short_wire_read_keeps_old_file(tmp_path):
    dest = tmp_path / "a.csv"
    dest.write_text("old")
    with pytest.raises(IOError):
        mp.download("http://x", dest, get=lambda *a, **k: FakeResp(b"decoded-longer", 5, "gzip", 3))
    assert dest.read_text() == "old"
