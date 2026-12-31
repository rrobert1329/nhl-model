from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from nhl.card import cashouts as K
from nhl.card import plays as P
from nhl.card import slate as S
from nhl.engine.scoretable import OFF as SP  # score-model settings with every adjustment off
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


def _tonight(day):
    """The schedule: two games on TODAY, none on other days."""
    return slate_df() if day == TODAY else slate_df().iloc[:0]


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


def _yesterday_scores(tg):
    """Last night's games in the NHL score-feed shape (what last_night returns)."""
    y = tg[tg.game_date == tg.game_date.max()]
    h, a = y[y.is_home.astype(bool)], y[~y.is_home.astype(bool)]
    return pd.DataFrame(dict(game_id=h.game_id.values, game_date=h.game_date.values, home=h.team.values,
                             away=h.opponent.values, home_goals=h.goals_for.values, away_goals=h.goals_against.values,
                             last_period="REG"))


def test_last_nights_games_filled_from_the_feed_give_the_right_rest():
    # D49: the 5 a.m. tables can miss last night's games; filled from the NHL feed, the back-to-back is still seen
    tg, gg = history()
    stale = tg[tg.game_date < tg.game_date.max()]
    extra_tg, extra_gg, notes = C.fill_last_night(_yesterday_scores(tg), stale, gg[gg.game_id.isin(stale.game_id)],
                                                  lambda gid: pd.DataFrame(columns=["game_id", "team", "starter_id"]))
    assert sorted(extra_tg.team) == ["BOS", "MTL", "NYR", "TOR"] and extra_gg.empty
    assert "no box score" not in " ".join(notes)
    rows = S.today_rows(slate_df(), starters_df(), pd.concat([stale, extra_tg]))
    assert rows.home_b2b.all() and rows.away_b2b.all()
    assert not S.today_rows(slate_df(), starters_df(), stale).home_b2b.any()   # without the fill: priced as rested
    assert len(S.price_slate(slate_df(), starters_df(), (stale, gg), NO_ADJ, SIM, SP, extra_games=extra_tg)) == 2
    # games already in the tables are not filled twice
    assert C.fill_last_night(_yesterday_scores(tg), tg, gg, lambda gid: None)[0].empty


def test_fill_last_night_adds_starters_for_the_goalie_fallback_and_notes_a_missing_box_score():
    tg, gg = history()
    stale = tg[tg.game_date < tg.game_date.max()]
    sc = _yesterday_scores(tg)
    tor = int(sc.game_id[sc.home == "TOR"].iloc[0])

    def box(gid):
        if gid == tor:
            return pd.DataFrame(dict(game_id=[tor, tor], team=["TOR", "MTL"], starter_id=[2, 5]))
        raise RuntimeError("feed down")
    _, extra_gg, notes = C.fill_last_night(sc, stale, gg, box)
    assert sorted(zip(extra_gg.team, extra_gg.goalie_id)) == [("MTL", 5), ("TOR", 2)]
    assert any("No box score" in n and "BOS" in n for n in notes)


def test_today_games_never_update_ratings():
    tg, gg = history()
    a = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, SP)
    # a result for today's game sneaking into the tables must change nothing
    extra = tg[tg.game_date == tg.game_date.max()].assign(game_date=TODAY, game_id=9001, goals_for=12,
                                                           sva_xg_for=12.0)
    b = S.price_slate(slate_df(), starters_df(), (pd.concat([tg, extra]), gg), NO_ADJ, SIM, SP)
    pd.testing.assert_frame_equal(a, b)
    assert a.p_home.between(0, 1).all() and a.p_home.iloc[0] > 0.5  # TOR has beaten MTL 4-2 every game


def test_price_slate_columns_and_alternates():
    tg, gg = history()
    out = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, SP)
    assert list(out.columns[:4]) == ["game_id", "p_home", "p_home_alt_home_goalie", "p_home_alt_away_goalie"]
    assert out.home_alt_goalie.tolist() == [2, 4]


def test_price_slate_is_the_score_model():
    # D55: the win chance is ahead after 60 + tied x overtime rule, from the score table, with no shrink on top
    from nhl.engine import scoretable as st
    from nhl.engine.ratings import expected_goals
    tg, gg = history()
    sp = {**SP, "gap_late": 0.5, "tie": 1.1}
    out = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, sp)
    x = expected_goals(S.today_rows(slate_df(), starters_df(), tg), tg, gg, NO_ADJ, unlock_locked=True)
    h, a = st.adjusted_goals(x.home_xg, x.away_xg, x.league_goals, [False] * 2, [TODAY] * 2, SIM, sp, NO_ADJ.home_ice)
    want = st.home_win(st.price_tables(h, a, np.zeros(2), SIM, sp), st.overtime_home_chance(h, a, SIM))
    assert np.allclose(out.p_home, want)
    shrunk = {**SIM, "shrink": {"s_early": 0.5, "s_late": 0.5, "home_rate": 0.5}}
    assert np.allclose(S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, shrunk, sp).p_home, want)
    # the setting acts on the card's price: a smaller gap brings the chance nearer the average
    base = S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, SP)
    assert 0.5 < out.p_home[0] < base.p_home[0]


def test_rating_uncertainty_is_refused_until_wired():
    tg, gg = history()
    with pytest.raises(ValueError, match="sigma0"):
        S.price_slate(slate_df(), starters_df(), (tg, gg), NO_ADJ, SIM, {**SP, "sigma0": 0.1})


def test_live_models_are_the_committed_score_model():
    from nhl.engine import scoretable as st
    params, sim, sp = C.load_models()
    assert sp == st.load_params() and sim["pull_share_after"] == sp["late"]["pull_share_after"]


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


def test_every_play_names_its_model_and_old_rows_are_the_simulator(data):
    new = P.plays(priced(0.60), fair(-110, -110), CONF)
    assert new.model.tolist() == [P.MODEL] and P.MODEL != P.OLD_MODEL
    old = new.drop(columns="model").assign(game_id=7, date=TODAY - timedelta(days=1))
    C._write_log(P.append_day(old, new, TODAY))
    assert pd.read_parquet(data / "work" / "bet_log.parquet").model.tolist() == [P.OLD_MODEL, P.MODEL]
    C._write_log(old)                                                     # a log with no new plays yet
    assert pd.read_parquet(data / "work" / "bet_log.parquet").model.tolist() == [P.OLD_MODEL]


def test_record_is_kept_per_model(data):
    row = P.plays(priced(0.60), fair(-110, -110), CONF).assign(date=TODAY - timedelta(days=3), clv=0.01)
    log = pd.concat([row.assign(model=None, result="loss", units=-1.0), row.assign(result="win", units=0.91)])
    C._write_log(log)
    lines, _ = C._yesterday(TODAY, pd.read_parquet(data / "work" / "goalie_games.parquet"), [])
    rec = [x for x in lines if "All settled plays" in x]
    assert len(rec) == 2 and P.OLD_MODEL in rec[0] and "-1.00" in rec[0] and P.MODEL in rec[1] and "+0.91" in rec[1]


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
    monkeypatch.setattr(C, "load_models", lambda: (NO_ADJ, SIM, SP))
    monkeypatch.setattr(C, "_formula", lambda day, games, priced, *a: priced[["game_id"]].assign(p_close=priced.p_score, goals_close=np.nan))
    monkeypatch.setattr(C.opening, "update_history", lambda *a: None)
    monkeypatch.setattr(C, "fetch_dailyfaceoff", lambda d: "")
    monkeypatch.setattr(C, "fetch_results", lambda d: pd.DataFrame(columns=["game_id", "schedule_state", "home_goals", "away_goals"]))
    monkeypatch.setattr(C, "last_night", lambda d: _yesterday_scores(tg))
    monkeypatch.setattr(C, "box_starters", lambda gid: pd.DataFrame(columns=["game_id", "team", "starter_id"]))
    return tmp_path


def _events(home_price=-110, away_price=-110):
    def bk(key, h, a):
        return {"key": key, "markets": [{"key": "h2h", "outcomes": [
            {"name": "Toronto Maple Leafs", "price": h}, {"name": "Montréal Canadiens", "price": a}]},
            {"key": "totals", "outcomes": [{"name": n, "price": -110, "point": 6.5} for n in ("Over", "Under")]}]}
    return [{"id": "g1", "commence_time": "2026-12-09T00:00:00Z", "home_team": "Toronto Maple Leafs",
             "away_team": "Montréal Canadiens", "bookmakers": [bk("pinnacle", -400, 300), bk("draftkings", 250, -300)]},
            {"id": "g2", "commence_time": "2026-12-11T00:00:00Z", "home_team": "Toronto Maple Leafs",  # later day
             "away_team": "Montréal Canadiens", "bookmakers": [bk("pinnacle", -400, 300), bk("draftkings", 250, -300)]},
            {"id": "gX", "commence_time": "2026-12-09T00:00:00Z", "home_team": "Nowhere Rovers",
             "away_team": "Montréal Canadiens", "bookmakers": []}]


def _bet_early():
    """The opening look the evening before: one play, TOR at +250 (game 9001)."""
    assert C.run("open", TODAY - timedelta(days=1), now=MORNING - pd.Timedelta(hours=14)) == 0


def test_open_look_bets_each_later_game_once(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    asked = []
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: asked.append(k) or (_events(), 7))
    monkeypatch.setattr(C, "_formula", lambda day, games, priced, *a: priced[["game_id"]].assign(p_close=priced.p_score, goals_close=8.0))
    _bet_early()
    log, looks, tot = (pd.read_parquet(data / "work" / f"{n}.parquet") for n in ("bet_log", "opener_looks", "totals_log"))
    assert log[["game_id", "side", "american", "result"]].values.tolist() == [[9001, "home", 250, "open"]] and log.date.iloc[0] == TODAY
    assert looks.game_id.tolist() == [9001] and tot.side.tolist() == ["over"]                                  # BOS game: no price yet, no look
    assert "TOR to win" in (data / "cards" / f"opening_{TODAY}.md").read_text() and asked == [dict(regions="us", markets="h2h,totals")]
    _bet_early()                                                                                             # a second look changes nothing
    assert len(pd.read_parquet(data / "work" / "bet_log.parquet")) == 1 and len(pd.read_parquet(data / "work" / "totals_log.parquet")) == 1
    for _ in range(4):
        _bet_early()
    assert len(asked) == C.MAX_LOOKS                                                                         # odds credits: 4 looks a day


def test_open_look_keeps_tonights_games_out_of_the_odds_log_and_bets(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))
    assert C.run("open", TODAY, now=MORNING) == 0                       # TOR-MTL is tonight, g2 is two days later
    assert set(pd.read_parquet(data / "work" / "odds_log.parquet").game) == {"g2"}
    assert not (data / "work" / "bet_log.parquet").exists()


def test_a_game_the_night_before_makes_a_team_tired(data, monkeypatch):
    # looking two days ahead: TOR plays tomorrow (not played yet), so on the day itself it is tired
    tom = TODAY + timedelta(days=1)
    monkeypatch.setattr(C, "slate", lambda d: slate_df().iloc[:1].assign(game_id=9100, game_date=d) if d == tom else slate_df().iloc[:0])
    tg = pd.read_parquet(data / "work" / "team_games.parquet")
    x = C._scheduled(TODAY, TODAY + timedelta(days=2), tg)
    assert sorted(x.team) == ["MTL", "TOR"] and x.goals_for.isna().all()
    rows = S.today_rows(slate_df().assign(game_date=TODAY + timedelta(days=2)), starters_df(), pd.concat([tg, x], ignore_index=True))
    assert rows.home_b2b.tolist() == [True, False]


def test_morning_makes_no_new_bets(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))
    assert C.run("morning", TODAY, now=MORNING) == 0
    assert not (data / "work" / "bet_log.parquet").exists()
    assert "No bets for today's games" in (data / "cards" / f"card_{TODAY}.md").read_text()


def test_morning_card_idempotent_and_no_key(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "SECRET-KEY-123")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 77))
    _bet_early()
    assert C.run("morning", TODAY, now=MORNING) == 0
    assert C.run("morning", TODAY, now=MORNING) == 0
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "SECRET-KEY-123" not in card
    assert "77" in card and "Opening-line formula" in card and "NOT VERIFIED" in card and "paper" in card.lower()
    assert "Nowhere Rovers" in card  # unmapped team: WARN, game skipped
    assert f"WARN: No data report for {TODAY}" in card   # reports/data_<date>.md missing
    assert "MTL has used no other goalie this season" in card and "TOR has used no other" not in card
    log = pd.read_parquet(data / "work" / "bet_log.parquet")
    assert len(log) == 1 and log.side.iloc[0] == "home"  # TOR at +250 at DraftKings
    assert len(pd.read_parquet(data / "work" / "goalie_log.parquet")) == 4
    assert pd.read_parquet(data / "work" / "odds_log.parquet").taken_at.nunique() == 3   # the look and two mornings


def test_morning_prices_every_game_when_last_night_is_missing_from_the_tables(data, monkeypatch):
    tg = pd.read_parquet(data / "work" / "team_games.parquet")
    tg[tg.game_date < tg.game_date.max()].to_parquet(data / "work" / "team_games.parquet")
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))
    assert C.run("morning", TODAY, now=MORNING) == 0
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "filled in from the NHL feed" in card and "BOS, MTL, NYR, TOR" in card


def test_morning_holds_plays_when_last_night_cannot_be_read(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))

    def down(d):
        raise RuntimeError("feed down")
    monkeypatch.setattr(C, "last_night", down)
    assert C.run("morning", TODAY, now=MORNING) == 0
    assert C.run("open", TODAY - timedelta(days=1), now=MORNING - pd.Timedelta(hours=14)) == 1               # no bets on stale rest
    assert not (data / "work" / "bet_log.parquet").exists() and not (data / "work" / "opener_looks.parquet").exists()
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "Could not read last night's games" in card and "feed down" in card


def _dfo(starters):
    """A DailyFaceoff-like page is not needed: recheck uses goalies.project, patched here."""
    return lambda games, html, gg, tg, day: starters


def test_recheck_flags_a_play_whose_starter_changed_and_reprices_it(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))
    _bet_early()
    assert C.run("morning", TODAY, now=MORNING) == 0
    morning = pd.read_parquet(data / "work" / "goalie_log.parquet")
    play = pd.read_parquet(data / "work" / "bet_log.parquet").iloc[0]           # TOR, game 9001
    new = morning.drop(columns="date").copy()
    alt = 1 if int(new.goalie_id[new.team == "TOR"].iloc[0]) == 2 else 2
    new.loc[new.team == "TOR", ["goalie_id", "source", "confirmed"]] = [alt, "dailyfaceoff", True]   # a different starter
    new.loc[new.team == "BOS", ["source", "confirmed"]] = ["dailyfaceoff", True]                   # confirmed, same
    monkeypatch.setattr(C, "project", _dfo(new))
    assert C.run("recheck", TODAY, now=pd.Timestamp("2026-12-08T22:45:00Z")) == 0
    log = pd.read_parquet(data / "work" / "bet_log.parquet")
    note = log.recheck_note.iloc[0]
    assert "TOR" in note and "changed" in note and "EV" in note
    assert log.p_model.iloc[0] == play.p_model                                  # the logged play is not rewritten
    rc = (data / "cards" / f"recheck_{TODAY}.md").read_text()
    assert "TOR" in rc and "BOS" in rc and "confirmed" in rc
    # the morning goalie log stays as it was (it is scored against the real starters)
    pd.testing.assert_frame_equal(pd.read_parquet(data / "work" / "goalie_log.parquet"), morning)


def test_recheck_with_no_changes_says_so(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))
    _bet_early()
    assert C.run("morning", TODAY, now=MORNING) == 0
    same = pd.read_parquet(data / "work" / "goalie_log.parquet").drop(columns="date")
    monkeypatch.setattr(C, "project", _dfo(same))
    assert C.run("recheck", TODAY, now=pd.Timestamp("2026-12-08T22:45:00Z")) == 0
    rc = (data / "cards" / f"recheck_{TODAY}.md").read_text()
    assert "No projected starter changed" in rc
    assert pd.read_parquet(data / "work" / "bet_log.parquet").recheck_note.fillna("").eq("").all()


def _recheck_with(data, monkeypatch, team, p_home, now="2026-12-08T22:45:00Z"):
    """Morning card (one TOR play, game 9001), then a re-check where `team`'s starter changed and the model gives
    the home side p_home. Returns (bet log after, printed output)."""
    morning = pd.read_parquet(data / "work" / "goalie_log.parquet").drop(columns="date")
    new = morning.copy()
    new.loc[new.team == team, ["goalie_id", "source", "confirmed"]] = [99, "dailyfaceoff", True]
    monkeypatch.setattr(C, "project", _dfo(new))
    monkeypatch.setattr(C, "price_slate", lambda games, *a, **k: games[["game_id"]].assign(p_home=p_home))
    assert C.run("recheck", TODAY, now=pd.Timestamp(now)) == 0
    return pd.read_parquet(data / "work" / "bet_log.parquet"), (data / "cards" / f"recheck_{TODAY}.md").read_text()


@pytest.fixture
def one_play(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))
    _bet_early()
    assert C.run("morning", TODAY, now=MORNING) == 0
    play = pd.read_parquet(data / "work" / "bet_log.parquet").iloc[0]
    assert (play.team, play.side) == ("TOR", "home")
    return play


def test_alert_when_our_teams_starter_is_replaced_and_it_hurts(data, monkeypatch, one_play):
    log, rc = _recheck_with(data, monkeypatch, "TOR", one_play.p_model - 0.10)
    assert "ALERT:" in rc and "your TOR bet" in rc and "cashing out" in rc
    assert log.alert_sent.iloc[0] == "TOR=99/True"
    # the same goalie state never alerts twice
    _, rc2 = _recheck_with(data, monkeypatch, "TOR", one_play.p_model - 0.10)
    assert "ALERT:" not in rc2 and "changed" in rc2


def test_a_drop_under_one_point_does_not_alert(data, monkeypatch, one_play):
    # D63 (Ryne): small wobbles are not goalie news; the bet stays on the record until the drop reaches 1 point
    base = one_play.p_watch if pd.notna(one_play.get("p_watch")) else one_play.p_model
    log, rc = _recheck_with(data, monkeypatch, "TOR", base - 0.009)
    assert "ALERT:" not in rc and "TOR goalie changed" in log.recheck_note.iloc[0]
    assert not P.cashed_out(log).any()
    # the same goalie, but the drop has grown: now it alerts
    log, rc = _recheck_with(data, monkeypatch, "TOR", base - 0.011)
    assert "ALERT:" in rc and P.cashed_out(log).all()


def test_alerted_bet_is_left_out_of_the_record_but_stays_in_the_log(data, monkeypatch, one_play):
    # D52 (Ryne): an alert that suggests a cashout takes the bet off the record; the row stays for auditing
    _recheck_with(data, monkeypatch, "TOR", one_play.p_model - 0.10)
    monkeypatch.setattr(C, "fetch_results", lambda d: pd.DataFrame(dict(game_id=[9001], home_goals=[4], away_goals=[2])))
    gg = pd.read_parquet(data / "work" / "goalie_games.parquet")
    lines, log = C._yesterday(TODAY + timedelta(days=1), gg, [])
    assert log.result.iloc[0] == "win" and P.cashed_out(log).tolist() == [True]
    assert any("TOR" in x and "cashed out" in x for x in lines)
    assert not any("All settled plays" in x for x in lines)


def test_rerun_keeps_a_cashed_out_bet_and_does_not_bet_the_game_again(data, monkeypatch, one_play):
    log = pd.read_parquet(data / "work" / "bet_log.parquet").assign(alert_sent="TOR=99/True")
    log.to_parquet(data / "work" / "bet_log.parquet", index=False)
    assert C.run("morning", TODAY, now=MORNING) == 0
    after = pd.read_parquet(data / "work" / "bet_log.parquet")
    assert list(after.game_id) == [9001] and P.cashed_out(after).all()
    card = (data / "cards" / f"card_{TODAY}.md").read_text()
    assert "Cashed out after a goalie alert" in card


def test_cashed_out_with_an_older_log_is_all_false():
    assert P.cashed_out(pd.DataFrame(dict(units=[1.0, -1.0]))).tolist() == [False, False]


def test_no_alert_when_the_change_helps_our_bet(data, monkeypatch, one_play):
    # D50 (Ryne): the other team's starter sitting is fine; only a change that lowers our side's chance alerts
    log, rc = _recheck_with(data, monkeypatch, "MTL", one_play.p_model + 0.10)
    assert "ALERT:" not in rc and "MTL goalie changed" in log.recheck_note.iloc[0]
    assert pd.isna(log.alert_sent.iloc[0])


def test_recheck_logs_goalie_state_at_close_for_every_open_play(data, monkeypatch, one_play):
    log, _ = _recheck_with(data, monkeypatch, "BOS", 0.5)            # TOR game unchanged: no repricing needed
    r = log.iloc[0]
    am = pd.read_parquet(data / "work" / "goalie_log.parquet").set_index("team").goalie_id
    assert r.goalie_close == am["TOR"] and r.opp_goalie_close == am["MTL"] and r.goalie_close_confirmed == False  # noqa: E712
    assert r.goalie_checked_at.startswith("2026-12-08T22:45")
    # after puck drop the close state is frozen
    log2, _ = _recheck_with(data, monkeypatch, "TOR", 0.1, now="2026-12-09T00:30:00Z")
    assert log2.goalie_close.iloc[0] == am["TOR"] and "ALERT" not in (log2.alert_sent.fillna("").iloc[0])


def test_rerun_after_a_start_keeps_started_games(data, monkeypatch):
    monkeypatch.setattr(C, "slate", _tonight)
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 7))
    morning_utc = pd.Timestamp("2026-12-08T12:07:00Z")
    _bet_early()
    assert C.run("morning", TODAY, now=morning_utc) == 0
    before = pd.read_parquet(data / "work" / "bet_log.parquet")
    glog = pd.read_parquet(data / "work" / "goalie_log.parquet")
    assert list(before.game_id) == [9001] and len(glog) == 4
    # hand re-run after TOR-MTL (9001, 00:00 UTC) started, with odds that would no longer be a play
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(-400, 300), 7))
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
    monkeypatch.setattr(C, "slate", _tonight)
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
    monkeypatch.setattr(C, "slate", _tonight)
    assert C.run("morning", TODAY, now=MORNING) == 1
    assert not (data / "cards" / f"card_{TODAY}.md").exists()


def test_close_appends_snapshot_only(data, monkeypatch):
    monkeypatch.setenv("ODDS_API_KEY", "k")
    monkeypatch.setattr(C, "fetch_odds", lambda key, **k: (_events(), 5))
    assert C.run("close", TODAY) == 0
    assert C.run("close", TODAY) == 0
    log = pd.read_parquet(data / "work" / "odds_log.parquet")
    assert len(log) == 16 and not (data / "cards").exists()


# --- the cash-out record (D53) ---

def _cash(data):
    return pd.read_csv(data / "work" / "nhl_cashouts.csv")


def test_first_alert_is_kept_and_status_follows_the_goalie(data, monkeypatch, one_play):
    _recheck_with(data, monkeypatch, "TOR", one_play.p_model - 0.10)
    r = _cash(data).iloc[0]
    assert (r.team, r.result, r.confirmed_at_alert, r.goalie_status) == ("TOR", "open", True, "confirmed")
    assert "TOR goalie changed" in r.goalie_change and r.alert_at.startswith("2026-12-08T22:45")
    assert abs(r.p_after - (one_play.p_model - 0.10)) < 1e-3 and pd.isna(r.saved_units)
    # a later check: TOR's morning goalie is back (only BOS differs). The alert's numbers stay, the status changes
    _recheck_with(data, monkeypatch, "BOS", 0.5, now="2026-12-08T23:15:00Z")
    r2 = _cash(data).iloc[0]
    assert r2.goalie_status == "reversed" and r2.alert_at == r.alert_at and r2.p_after == r.p_after
    # after the start the last status before it stays
    _recheck_with(data, monkeypatch, "TOR", 0.1, now="2026-12-09T00:30:00Z")
    assert _cash(data).goalie_status.iloc[0] == "reversed"


def test_bets_without_an_alert_are_not_in_the_cashout_record(data, monkeypatch, one_play):
    assert _cash(data).empty
    _recheck_with(data, monkeypatch, "MTL", one_play.p_model + 0.10)
    assert _cash(data).empty


def test_goalie_status():
    am = {"DET": 1, "TOR": 5}
    f = lambda now, key="DET=2/False": K.goalie_status(key, now, am)  # noqa: E731
    assert f({"DET": (2, True)}) == "confirmed" and f({"DET": (2, False)}) == "not confirmed"
    assert f({"DET": (1, True)}) == "reversed" and f({"DET": (3, True)}) == "changed again"
    assert f({"DET": (2, True), "TOR": (5, True)}, "DET=2/True;TOR=6/True") == "changed again"


def test_settled_cashout_compares_holding_with_cashing_out(data, monkeypatch, one_play):
    _recheck_with(data, monkeypatch, "TOR", one_play.p_model - 0.10)
    monkeypatch.setattr(C, "fetch_results", lambda d: pd.DataFrame(dict(game_id=[9001], home_goals=[4], away_goals=[2])))
    gg = pd.read_parquet(data / "work" / "goalie_games.parquet")
    lines, _ = C._yesterday(TODAY + timedelta(days=1), gg, [])
    assert any("if held: win" in x for x in lines) and any("Goalie cash-outs so far" in x for x in lines)
    assert C.cashout(TODAY, "tor", 50, 46) == 0
    r = _cash(data).iloc[0]
    assert r.cash_source == "logged" and abs(r.cash_units + 0.08) < 1e-9
    assert abs(r.saved_units - (-0.08 - (one_play.decimal - 1))) < 1e-3
    assert C.cashout(TODAY, "BOS", 50, 46) == 1 and C.cashout(TODAY, "TOR", 0, 46) == 1        # nothing saved


def test_the_four_early_alerts_are_backfilled():
    # real results from the 12-23 bet log
    log = pd.DataFrame([dict(date="2026-12-22", game_id=g, home="H", away="A", team=t, american=100, book="b", p_model=.6,
                             ev=.12, result=res, units=u, clv=c, alert_sent="x")
                        for g, t, res, u, c in ((2026020587, "PHI", "loss", -1.0, -.0566), (2026020590, "STL", "win", 2.0, -.0635),
                                                (2026020595, "DET", "win", .6579, -.0276), (2026020592, "NJD", "loss", -1.0, -.0531))])
    t = K.table(K.with_cash_cols(log)).set_index("team")
    assert list(t.goalie_status) == ["confirmed", "confirmed", "reversed", "reversed"]
    assert list(t.confirmed_at_alert) == [True, False, False, False] and set(t.cash_source) == {"estimate"}
    assert abs(t.saved_units["NJD"] - (1 - .0531)) < 1e-9 and t.saved_units["STL"] < 0
    s = K.summary(t)
    assert "4 settled" in s and "2 won, 2 lost, +0.66 units" in s and "cost about 0.86 units" in s
    # a second pass changes nothing, and a missing closing value leaves the comparison blank instead of guessing
    pd.testing.assert_frame_equal(K.table(K.with_cash_cols(K.with_cash_cols(log))).set_index("team"), t)
    assert K.table(K.with_cash_cols(log.assign(clv=float("nan")))).saved_units.isna().all()


def test_a_day_without_games_still_writes_the_cashout_record(data):
    log = pd.DataFrame([dict(date="2026-12-07", game_id=1, home="H", away="A", team="H", american=100, book="b", p_model=.6,
                             ev=.12, result="loss", units=-1.0, clv=-.05, alert_sent="H=9/True")])
    (data / "work").mkdir(exist_ok=True)
    log.to_parquet(data / "work" / "bet_log.parquet", index=False)
    assert C.run("recheck", TODAY, now=MORNING) == 0
    assert list(_cash(data).saved_units) == [0.95]
