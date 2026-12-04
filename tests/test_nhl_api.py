import datetime as dt
import json
from pathlib import Path

import pytest

from nhl.ingest.nhl_api import fetch_json, parse_schedule, parse_scores
from nhl.teams import TEAM_CODES

FIX = Path(__file__).parent / "fixtures"
sched = parse_schedule(json.loads((FIX / "schedule_2026-12-04.json").read_text()))
scores = parse_scores(json.loads((FIX / "score_2026-12-03.json").read_text()))


def test_drops_postponed():
    assert 2026020462 not in set(sched.game_id)


def test_drops_preseason():
    assert 2026010001 not in set(sched.game_id)
    assert set(sched.game_type) <= {2, 3}


def test_late_game_keeps_local_date():
    row = sched[sched.game_id == 2026020461].iloc[0]
    assert row.game_date == dt.date(2026, 12, 4)
    assert row.start_utc.hour == 3 and row.start_utc.day == 5


def test_includes_other_days_in_week():
    assert dt.date(2026, 12, 5) in set(sched.game_date)


def test_shootout_flag():
    assert dict(zip(scores.game_id, scores.last_period)) == {2026020448: "REG", 2026020449: "SO", 2026020450: "OT"}


def test_scores_drop_unfinished_and_read_goals():
    assert 2026020451 not in set(scores.game_id)
    r = scores[scores.game_id == 2026020448].iloc[0]
    assert (r.home, r.away, r.home_goals, r.away_goals, r.game_date) == ("TOR", "FLA", 1, 2, dt.date(2026, 12, 3))


def test_codes_are_nhl_codes():
    assert set(sched.home) | set(sched.away) | set(scores.home) | set(scores.away) <= TEAM_CODES


def test_empty_days_give_empty_tables():
    s = parse_schedule({"gameWeek": [{"date": "2026-07-01", "games": []}]})
    c = parse_scores({"currentDate": "2026-07-01", "games": []})
    assert s.empty and "game_id" in s.columns and c.empty and "last_period" in c.columns


class FakeResp:
    def __init__(self, fail): self.fail = fail
    def raise_for_status(self):
        if self.fail: raise IOError("boom")
    def json(self): return {"ok": 1}


def make_getter(outcomes):
    calls = []
    def get(url, timeout=None):
        calls.append(url)
        return FakeResp(outcomes[len(calls) - 1])
    get.calls = calls
    return get


def test_fetch_retries_then_succeeds():
    get = make_getter([True, True, False])
    assert fetch_json("/schedule/2026-12-04", get=get, sleep=lambda s: None) == {"ok": 1}
    assert get.calls[0] == "https://api-web.nhle.com/v1/schedule/2026-12-04" and len(get.calls) == 3


def test_fetch_raises_after_three_failures():
    get = make_getter([True, True, True])
    with pytest.raises(IOError):
        fetch_json("/x", get=get, sleep=lambda s: None)
    assert len(get.calls) == 3


def test_scores_drop_all_star_games():
    assert 2026040001 not in set(scores.game_id)


def test_finished_game_missing_score_raises_clear_error():
    js = {"currentDate": "2026-12-03", "games": [{"id": 7, "gameState": "OFF", "gameType": 2,
          "homeTeam": {"abbrev": "TOR"}, "awayTeam": {"abbrev": "FLA", "score": 1},
          "gameOutcome": {"lastPeriodType": "REG"}}]}
    with pytest.raises(ValueError, match="7.*score"):
        parse_scores(js)
