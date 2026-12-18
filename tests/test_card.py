from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from nhl.card import plays as P
from nhl.card import slate as S
from tests.test_ratings import NO_ADJ, build

TODAY = date(2026, 12, 8)
MORNING = pd.Timestamp("2026-12-08T12:07:00Z")  # card run time, so tests never depend on the real clock
SIM = {"score_effect": {str(k): 1.0 for k in range(-3, 4)},
       "pull_share": {str(d): {str(m): 0.0 for m in range(1, 6)} for d in (1, 2, 3)},
       "en_goal_for_mult": 1.0, "en_goal_against_mult": 1.0, "ot_goal_rate": 1.0, "shootout_home_win": 0.5,
       "en_offset": 0.0}


def history():
    """20 days of TOR/MTL/BOS/NYR games before TODAY. TOR and BOS use goalie 1/3 mostly, 2/4 sometimes."""
    rows = []
    for i in range(20):
        d = TODAY - timedelta(days=20 - i)
        rows.append(dict(d=d, season=2026, home="TOR", away="MTL", hg=4, ag=2, hs=1 if i % 3 else 2, as_=5))
        rows.append(dict(d=d, season=2026, home="BOS", away="NYR", hg=3, ag=3, hs=3 if i % 3 else 4, as_=6))
    _, tg, gg = build(rows)
    return tg, gg


def slate_df():
    return pd.DataFrame(dict(game_id=[9001, 9002], game_date=[TODAY, TODAY],
                             start_utc=pd.to_datetime(["2026-12-09T00:00:00Z", "2026-12-09T01:00:00Z"]),
                             home=["TOR", "BOS"], away=["MTL", "NYR"], season=[2026, 2026],
                             neutral=[False, False], venue=[None, None], venue_tz=[None, None]))


def starters_df(confirmed=False):
    return pd.DataFrame(dict(game_id=[9001, 9001, 9002, 9002], team=["TOR", "MTL", "BOS", "NYR"],
                             goalie_id=[1, 5, 3, 6], source="fallback", confirmed=confirmed))


# ---------- slate ----------

def test_parse_day_keeps_regular_season_of_that_day():
    js = {"gameWeek": [{"date": "2026-12-08", "games": [
        {"id": 1, "gameType": 2, "gameScheduleState": "OK", "startTimeUTC": "2026-12-09T00:00:00Z",
         "homeTeam": {"abbrev": "TOR"}, "awayTeam": {"abbrev": "MTL"}, "neutralSite": False},
        {"id": 2, "gameType": 2, "gameScheduleState": "PPD", "startTimeUTC": "2026-12-09T00:00:00Z",
         "homeTeam": {"abbrev": "BOS"}, "awayTeam": {"abbrev": "NYR"}},
        {"id": 3, "gameType": 1, "gameScheduleState": "OK", "startTimeUTC": "2026-12-09T00:00:00Z",
         "homeTeam": {"abbrev": "BOS"}, "awayTeam": {"abbrev": "NYR"}}]},
        {"date": "2026-12-09", "games": [
        {"id": 4, "gameType": 2, "gameScheduleState": "OK", "startTimeUTC": "2026-12-10T00:00:00Z",
         "homeTeam": {"abbrev": "TOR"}, "awayTeam": {"abbrev": "MTL"}}]}]}
    d = S.parse_day(js, TODAY)
    assert list(d.game_id) == [1] and d.season.iloc[0] == 2026 and not d.neutral.iloc[0]


def test_today_rows_have_b2b_and_no_result():
    tg, _ = history()
    rows = S.today_rows(slate_df(), starters_df(), tg)
    assert list(rows.game_id) == [9001, 9002]
    assert rows.home_b2b.all() and rows.away_b2b.all()          # all four played yesterday
    assert rows.home_goals.isna().all()
    assert list(rows.home_starter_id) == [1, 3]


def test_today_games_never_update_ratings():
    tg, gg = history()
    a = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, n_sims=2000)
    # a result for today's game sneaking into the tables must change nothing
    extra = tg[tg.game_date == tg.game_date.max()].assign(game_date=TODAY, game_id=9001, goals_for=12,
                                                           sva_xg_for=12.0)
    b = S.price_slate(slate_df(), starters_df(), (pd.concat([tg, extra]), gg), NO_ADJ, SIM, n_sims=2000)
    pd.testing.assert_frame_equal(a, b)
    assert a.p_home.between(0, 1).all() and a.p_home.iloc[0] > 0.5  # TOR has beaten MTL 4-2 every game


def test_price_slate_columns_and_alternates():
    tg, gg = history()
    out = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, n_sims=2000)
    assert list(out.columns[:4]) == ["game_id", "p_home", "p_home_alt_home_goalie", "p_home_alt_away_goalie"]
    assert out.home_alt_goalie.tolist() == [2, 4]


def test_shrink_applied_once_with_s_early():
    tg, gg = history()
    base = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, n_sims=2000)
    sim = {**SIM, "shrink": {"s_early": 0.5, "s_late": 1.0, "home_rate": 0.5}}
    sh = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, sim, n_sims=2000)
    assert np.allclose(sh.p_home, base.p_home)  # December: s_late = 1, no change
    oct_slate = slate_df().assign(game_date=date(2026, 11, 30))
    sh2 = S.price_slate(oct_slate, starters_df(), (tg, gg), NO_ADJ, sim, n_sims=2000)
    from nhl.engine.calibrate import shrink
    b2 = S.price_slate(oct_slate, starters_df(), (tg, gg), NO_ADJ, SIM, n_sims=2000)
    assert np.allclose(sh2.p_home, shrink(b2.p_home, 0.5, 0.5))


def test_other_goalie_is_second_most_used():
    _, gg = history()
    assert S.other_goalie("TOR", 1, TODAY, gg) == 2
    assert S.other_goalie("TOR", 2, TODAY, gg) == 1
    assert S.other_goalie("MTL", 5, TODAY, gg) is None   # MTL used one goalie only


# ---------- plays ----------

def priced(p, alt_h=None, alt_a=None):
    return pd.DataFrame(dict(game_id=[1], game_date=[TODAY], home=["TOR"], away=["MTL"], p_home=[p],
                             p_home_alt_home_goalie=[alt_h if alt_h is not None else p],
                             p_home_alt_away_goalie=[alt_a if alt_a is not None else p]))


def fair(h_price, a_price, fair_home=0.5):
    return pd.DataFrame(dict(game=["g1"], commence_utc=["2026-12-09T00:00:00Z"], home=["TOR"], away=["MTL"],
                             fair_home=[fair_home], best_home_price=[h_price], best_home_book=["dk"],
                             best_away_price=[a_price], best_away_book=["fd"]))


CONF = pd.DataFrame(dict(game_id=[1, 1], team=["TOR", "MTL"], confirmed=[True, True]))


def test_ev_bar_by_price_band():
    assert P.ev_bar(-150) == 0.03 and P.ev_bar(110) == 0.03 and P.ev_bar(-110) == 0.03
    assert P.ev_bar(111) == 0.05 and P.ev_bar(250) == 0.05
    # +120 (decimal 2.2): p=0.47 -> EV 3.4%: below the underdog bar; p=0.48 -> 5.6%: a play
    assert P.plays(priced(0.53), fair(-200, 120), CONF).empty
    got = P.plays(priced(0.52), fair(-200, 120), CONF)
    assert list(got.side) == ["away"] and got.ev.iloc[0] == pytest.approx(0.48 * 2.2 - 1)
    # -110 (decimal 1.909): p=0.545 -> 4.0%: clears the 3% bar
    assert list(P.plays(priced(0.545), fair(-110, -110), CONF).side) == ["home"]


def test_no_daily_cap_all_plays_by_ev():
    pr = pd.concat([priced(0.50 + 0.02 * i).assign(game_id=i, home=f"H{i}", away=f"A{i}") for i in range(5)])
    fb = pd.concat([fair(110, -200).assign(game=f"g{i}", home=f"H{i}", away=f"A{i}") for i in range(5)])
    conf = pd.DataFrame(dict(game_id=list(range(5)) * 2, team=[f"H{i}" for i in range(5)] + [f"A{i}" for i in range(5)],
                             confirmed=True))
    got = P.plays(pr, fb, conf)
    assert list(got.game_id) == sorted(got.game_id, reverse=True) and len(got) > 3  # D44 amendment 3: no cap


def test_alt_goalie_rule():
    unconf = CONF.assign(confirmed=[False, True])  # TOR's goalie unconfirmed
    # betting TOR: with TOR's backup the home chance falls below the bar -> no play
    assert P.plays(priced(0.56, alt_h=0.50), fair(-110, -110), unconf).empty
    # same numbers but TOR confirmed -> the play stands
    assert len(P.plays(priced(0.56, alt_h=0.50), fair(-110, -110), CONF)) == 1
    # only the bet team's backup counts: MTL unconfirmed does not block a TOR play
    unconf_a = CONF.assign(confirmed=[True, False])
    assert len(P.plays(priced(0.56, alt_a=0.40), fair(-110, -110), unconf_a)) == 1
    # betting MTL (p_home 0.44 -> MTL 0.56) with MTL unconfirmed: its backup (home 0.50 -> MTL 0.50) fails
    assert P.plays(priced(0.44, alt_a=0.50), fair(-110, -110), unconf_a).empty
    assert list(P.plays(priced(0.44, alt_a=0.42), fair(-110, -110), unconf_a).side) == ["away"]


def test_stakes_flat_and_quarter_kelly_capped():
    got = P.plays(priced(0.60), fair(-110, -110), CONF).iloc[0]
    d = 1 + 100 / 110
    assert got.stake_flat == 1.0
    assert got.stake_kelly == pytest.approx(min(0.25 * (0.6 * d - 1) / (d - 1), 0.01))


def test_missing_price_is_no_play():
    assert P.plays(priced(0.7), fair(None, None), CONF).empty


def test_append_day_is_idempotent():
    new = P.plays(priced(0.60), fair(-110, -110), CONF)
    log = P.append_day(P.append_day(None, new, TODAY), new, TODAY)
    assert len(log) == 1
    other = new.assign(date=TODAY - timedelta(days=1))
    log = P.append_day(other, new, TODAY)
    assert len(log) == 2


# ---------- settle ----------

def bet(side="home", american=-110, gid=1):
    return P.plays(priced(0.6 if side == "home" else 0.4), fair(american if side == "home" else -300,
                                                                 american if side == "away" else -300), CONF
                   ).assign(game_id=gid)


def odds_log():
    def snap(t, h, a, book="pinnacle"):
        return [dict(game="g1", commence_utc="2026-12-09T00:00:00Z", home="TOR", away="MTL", book=book, side="home",
                     american=h, taken_at=t),
                dict(game="g1", commence_utc="2026-12-09T00:00:00Z", home="TOR", away="MTL", book=book, side="away",
                     american=a, taken_at=t)]
    return pd.DataFrame(snap("2026-12-08T12:07:00Z", -110, -110) + snap("2026-12-08T23:47:00Z", -150, 130)
                        + snap("2026-12-09T02:47:00Z", -300, 250))  # last one is after the start: ignored


def test_settle_win_loss_void_and_clv():
    from nhl.card.odds import devig_power, _prob
    log = pd.concat([bet("home"), bet("home", gid=2).assign(game="g2")])
    results = pd.DataFrame(dict(game_id=[1], home_goals=[3], away_goals=[2]))
    out = P.settle(log, results, odds_log(), TODAY + timedelta(days=1)).set_index("game_id")
    d = 1 + 100 / 110
    assert out.loc[1, "result"] == "win" and out.loc[1, "units"] == pytest.approx(d - 1)
    fair_close = devig_power(_prob(-150), _prob(130))[0]
    assert out.loc[1, "clv"] == pytest.approx(d / (1 / fair_close) - 1)
    assert out.loc[2, "result"] == "open"   # no final yet, schedule not saying postponed: retry tomorrow
    lost = P.settle(bet("away"), results, odds_log(), TODAY + timedelta(days=1)).iloc[0]
    assert lost.result == "loss" and lost.units == -1 and lost.units_kelly == -lost.stake_kelly


def test_settle_clv_needs_a_close_later_than_the_bet():
    from nhl.card.odds import devig_power, _prob
    results = pd.DataFrame(dict(game_id=[1], home_goals=[3], away_goals=[2]))
    day = TODAY + timedelta(days=1)
    # morning bet: close = the 23:47 Pinnacle snapshot
    ok = P.settle(bet("home").assign(taken_at="2026-12-08T12:07:00Z"), results, odds_log(), day).iloc[0]
    d = 1 + 100 / 110
    assert ok.clv == pytest.approx(d * devig_power(_prob(-150), _prob(130))[0] - 1)
    assert ok.close_source == "pinnacle" and (pd.isna(ok.clv_note) or ok.clv_note == "")
    # bet taken from the 23:47 snapshot itself (hand re-run): no later close -> CLV blank, flagged
    same = P.settle(bet("home").assign(taken_at="2026-12-08T23:47:00Z"), results, odds_log(), day).iloc[0]
    assert same.result == "win" and pd.isna(same.clv) and "not later" in same.clv_note
    # no Pinnacle in the close -> median, and it says so
    med = odds_log().assign(book="draftkings")
    m = P.settle(bet("home").assign(taken_at="2026-12-08T12:07:00Z"), results, med, day).iloc[0]
    assert m.close_source == "median" and not pd.isna(m.clv)
    # no snapshot at all before the start
    none = P.settle(bet("home"), results, odds_log().iloc[:0], day).iloc[0]
    assert pd.isna(none.clv) and none.clv_note


def test_clv_summary_ignores_blank_clv():
    done = pd.DataFrame(dict(units=[1.0, -1.0, 0.5], clv=[0.04, np.nan, -0.02]))
    line = C.clv_summary(done)
    assert "+1.0%" in line and "beat the close 50%" in line and "2 of 3" in line


def test_fair_and_best_keeps_snapshot_time_and_source():
    from nhl.card.odds import odds_table, fair_and_best
    ev = {"id": "g1", "commence_time": "2026-12-09T00:00:00Z", "home_team": "Toronto Maple Leafs",
          "away_team": "Montréal Canadiens", "bookmakers": [{"key": "draftkings", "markets": [{"key": "h2h", "outcomes": [
              {"name": "Toronto Maple Leafs", "price": -120}, {"name": "Montréal Canadiens", "price": 100}]}]}]}
    f = fair_and_best(odds_table([ev], "2026-12-08T12:07:00Z")).iloc[0]
    assert f.taken_at == "2026-12-08T12:07:00Z" and f.fair_source == "median"
    got = P.plays(priced(0.7), fair(-110, -110).assign(taken_at="2026-12-08T12:07:00Z"), CONF)
    assert got.taken_at.iloc[0] == "2026-12-08T12:07:00Z"


def test_settle_void_only_when_postponed_or_three_days():
    empty = pd.DataFrame(columns=["game_id", "home_goals", "away_goals"])
    # one day later, no final, schedule still OK (or game not listed): stays open, retried tomorrow
    ok = pd.DataFrame(dict(game_id=[1], schedule_state=["OK"], home_goals=[np.nan], away_goals=[np.nan]))
    assert P.settle(bet("home"), ok, odds_log(), TODAY + timedelta(days=1)).result.iloc[0] == "open"
    assert P.settle(bet("home"), empty, odds_log(), TODAY + timedelta(days=2)).result.iloc[0] == "open"
    # schedule says postponed -> void
    ppd = ok.assign(schedule_state="PPD")
    assert P.settle(bet("home"), ppd, odds_log(), TODAY + timedelta(days=1)).result.iloc[0] == "void"
    # three days with no final -> void
    assert P.settle(bet("home"), empty, odds_log(), TODAY + timedelta(days=3)).result.iloc[0] == "void"


def test_settle_leaves_todays_plays_open():
    out = P.settle(bet("home"), pd.DataFrame(columns=["game_id", "home_goals", "away_goals"]), odds_log(), TODAY)
    assert out.result.iloc[0] == "open"


# ---------- card script ----------

from scripts import card as C  # noqa: E402


@pytest.fixture
def data(tmp_path, monkeypatch):
    from nhl import settings
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    monkeypatch.setattr(settings, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(settings, "REPORT_DIR", tmp_path / "reports")
    (tmp_path / "work").mkdir()
    tg, gg = history()
    tg.to_parquet(tmp_path / "work" / "team_games.parquet")
    gg.to_parquet(tmp_path / "work" / "goalie_games.parquet")
    monkeypatch.setattr(C, "load_models", lambda: (NO_ADJ, SIM))
    monkeypatch.setattr(C, "N_SIMS", 1000)
    monkeypatch.setattr(C, "fetch_dailyfaceoff", lambda d: "")
    monkeypatch.setattr(C, "fetch_results", lambda d: pd.DataFrame(columns=["game_id", "schedule_state", "home_goals", "away_goals"]))
    monkeypatch.setattr(C, "last_night", lambda d: pd.DataFrame(columns=["game_id", "home", "away"]))
    return tmp_path


def _events(home_price=-110, away_price=-110):
    def bk(key, h, a):
        return {"key": key, "markets": [{"key": "h2h", "outcomes": [
            {"name": "Toronto Maple Leafs", "price": h}, {"name": "Montréal Canadiens", "price": a}]}]}
    return [{"id": "g1", "commence_time": "2026-12-09T00:00:00Z", "home_team": "Toronto Maple Leafs",
             "away_team": "Montréal Canadiens", "bookmakers": [bk("pinnacle", -400, 300), bk("draftkings", 250, -300)]},
            {"id": "g2", "commence_time": "2026-12-11T00:00:00Z", "home_team": "Toronto Maple Leafs",  # later day
             "away_team": "Montréal Canadiens", "bookmakers": [bk("pinnacle", -400, 300), bk("draftkings", 250, -300)]},
            {"id": "gX", "commence_time": "2026-12-09T00:00:00Z", "home_team": "Nowhere Rovers",
             "away_team": "Montréal Canadiens", "bookmakers": []}]


def test_morning_card_idempotent_and_no_key(data, monkeypatch):
    monkeypatch.setattr(C, "slate", lambda d: slate_df())
    monkeypatch.setenv("ODDS_API_KEY", "SECRET-KEY-123")
    monkeypatch.setattr(C, "fetch_odds", lambda key: (_events(), 77))
    assert C.run("morning", TODAY, now=MORNING) == 0
    assert C.run("morning", TODAY, now=MORNING) == 0
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "SECRET-KEY-123" not in card
    assert "77" in card and "Phase 3 grade" in card and "paper" in card.lower()
    assert "Nowhere Rovers" in card  # unmapped team: WARN, game skipped
    assert f"WARN: No data report for {TODAY}" in card   # reports/data_<date>.md missing
    assert "MTL has used no other goalie this season" in card and "TOR has used no other" not in card
    log = pd.read_parquet(data / "work" / "bet_log.parquet")
    assert len(log) == 1 and log.side.iloc[0] == "home"  # TOR at +250 at DraftKings
    assert len(pd.read_parquet(data / "work" / "goalie_log.parquet")) == 4
    assert pd.read_parquet(data / "work" / "odds_log.parquet").taken_at.nunique() == 2


def test_stale_teams_finds_last_nights_games_missing_from_the_tables():
    tg, _ = history()
    known = int(tg.game_id.iloc[0])
    scores = pd.DataFrame(dict(game_id=[known, 99999], home=list(tg[tg.game_id == known].team[:1]) + ["MTL"],
                               away=["XXX", "OTT"]))
    assert C.stale_teams(scores, tg) == {"MTL", "OTT"}
    assert C.stale_teams(scores.iloc[:0], tg) == set()


def test_no_play_when_a_team_played_last_night_and_the_tables_miss_it(data, monkeypatch):
    # D49: the 5:13 a.m. tables did not yet hold last night's games, so back-to-back teams were priced as rested
    monkeypatch.setattr(C, "slate", lambda d: slate_df())
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key: (_events(), 7))
    monkeypatch.setattr(C, "last_night", lambda d: pd.DataFrame(dict(game_id=[99999], home=["MTL"], away=["OTT"])))
    assert C.run("morning", TODAY, now=MORNING) == 0
    assert len(pd.read_parquet(data / "work" / "bet_log.parquet")) == 0   # the TOR play is held back
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "Last night's games of MTL, OTT are not in the data yet" in card


def test_rerun_after_a_start_keeps_started_games(data, monkeypatch):
    monkeypatch.setattr(C, "slate", lambda d: slate_df())
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key: (_events(), 7))
    morning_utc = pd.Timestamp("2026-12-08T12:07:00Z")
    assert C.run("morning", TODAY, now=morning_utc) == 0
    before = pd.read_parquet(data / "work" / "bet_log.parquet")
    glog = pd.read_parquet(data / "work" / "goalie_log.parquet")
    assert list(before.game_id) == [9001] and len(glog) == 4
    # hand re-run after TOR-MTL (9001, 00:00 UTC) started, with odds that would no longer be a play
    monkeypatch.setattr(C, "fetch_odds", lambda key: (_events(-400, 300), 7))
    assert C.run("morning", TODAY, now=pd.Timestamp("2026-12-09T00:30:00Z")) == 0
    after = pd.read_parquet(data / "work" / "bet_log.parquet")
    pd.testing.assert_frame_equal(after[after.game_id == 9001].reset_index(drop=True), before)
    g2 = pd.read_parquet(data / "work" / "goalie_log.parquet")
    assert len(g2) == 4 and sorted(g2.game_id.tolist()) == [9001, 9001, 9002, 9002]
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "| MTL @ TOR |" not in card and "| NYR @ BOS |" in card and "already started" in card


def test_append_day_keeps_started_games():
    new = P.plays(priced(0.60), fair(-110, -110), CONF)
    log = P.append_day(None, new, TODAY)
    assert len(P.append_day(log, new.iloc[:0], TODAY, keep_ids={1})) == 1   # game 1 started: kept
    assert len(P.append_day(log, new.iloc[:0], TODAY)) == 0                  # not started: replaced


def test_no_key_card_has_model_prices_only(data, monkeypatch):
    monkeypatch.setattr(C, "slate", lambda d: slate_df())
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    assert C.run("morning", TODAY, now=MORNING) == 0
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "WARN" in card and "TOR" in card
    assert not (data / "work" / "bet_log.parquet").exists() or pd.read_parquet(data / "work" / "bet_log.parquet").empty


def test_split_unknown_venues():
    sl = slate_df().assign(neutral=[True, False], venue=["Nowhere Arena", None], venue_tz=["Europe/Oslo", None])
    ok, bad = S.split_unknown_venues(sl)
    assert list(ok.game_id) == [9002] and list(bad.game_id) == [9001]


def test_unknown_neutral_venue_skips_game_not_card(data, monkeypatch):
    sl = slate_df().assign(neutral=[True, False], venue=["Nowhere Arena", None], venue_tz=["Europe/Oslo", None])
    monkeypatch.setattr(C, "slate", lambda d: sl)
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    assert C.run("morning", TODAY, now=MORNING) == 0
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "Nowhere Arena" in card and "| NYR @ BOS |" in card and "| MTL @ TOR |" not in card


def test_no_games_day(data, monkeypatch):
    monkeypatch.setattr(C, "slate", lambda d: slate_df().iloc[:0])
    assert C.run("morning", TODAY, now=MORNING) == 0
    assert "No NHL games today" in (data / "cards" / f"card_{TODAY}.md").read_text()


def test_block_day_writes_no_card(data, monkeypatch):
    (data / "reports").mkdir()
    (data / "reports" / f"data_{TODAY}.md").write_text("# NHL data run\n\n**BLOCKED: nothing was updated**\n")
    monkeypatch.setattr(C, "slate", lambda d: slate_df())
    assert C.run("morning", TODAY, now=MORNING) == 1
    assert not (data / "cards" / f"card_{TODAY}.md").exists()


def test_close_appends_snapshot_only(data, monkeypatch):
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key: (_events(), 5))
    assert C.run("close", TODAY) == 0
    assert C.run("close", TODAY) == 0
    log = pd.read_parquet(data / "work" / "odds_log.parquet")
    assert len(log) == 16 and not (data / "cards").exists()
