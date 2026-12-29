from datetime import date

import numpy as np
import pandas as pd
import pytest

from nhl.card import opening as O
from nhl.card import plays as P

NOW = pd.Timestamp("2026-12-29T14:00:00Z")


def test_total_value_counts_a_push_as_money_back():
    assert O.total_value(6.0, 6.0, "over", 2.0) == pytest.approx(O.total_value(6.0, 6.0, "over", 1.0) + float(O.et.over_under(6.0, 6.0)[0][0]))
    assert O.total_value(7.0, 5.5, "over", 1.9) > 0 > O.total_value(7.0, 5.5, "under", 1.9)


def test_total_plays_best_price_per_game_only_tonight():
    pr = pd.DataFrame(dict(game_id=[1, 2], game_date=[date(2026, 12, 29)] * 2, home=["TOR", "BOS"], away=["MTL", "NYR"], goals_close=[7.0, np.nan]))
    t = pd.DataFrame([("TOR", "MTL", "2026-12-30T00:00:00Z", "dk", "over", 5.5, -110), ("TOR", "MTL", "2026-12-30T00:00:00Z", "fd", "over", 5.5, 100),
                      ("TOR", "MTL", "2026-12-31T00:00:00Z", "fd", "over", 5.5, 200), ("BOS", "NYR", "2026-12-30T00:00:00Z", "fd", "over", 5.5, 100)],
                     columns=["home", "away", "commence_utc", "book", "side", "line", "american"])
    got = O.total_plays(pr, t, "x", NOW)
    assert got[["game_id", "book", "american"]].values.tolist() == [[1, "fd", 100]]
    assert O.total_plays(pr, t, "x", pd.Timestamp("2026-12-30T01:00:00Z")).empty


def test_settle_totals_win_push_void_and_late_close():
    log = pd.DataFrame([dict(date=date(2026, 12, 28), game_id=i, side=s, line=n, decimal=1.9, result="open", units=np.nan, clv=np.nan, american=-111)
                        for i, s, n in ((1, "over", 5.5), (2, "under", 6.0), (3, "over", 5.5))])
    res = pd.DataFrame(dict(game_id=[1, 2], home_goals=[4, 3], away_goals=[3, 3]))
    none = pd.DataFrame(columns=["game_id"])
    a = O.settle_totals(log, res, none, date(2026, 12, 29))
    assert a.result.tolist() == ["win", "push", "open"] and a.units.tolist()[:2] == pytest.approx([0.9, 0.0]) and a.clv.isna().all()
    close = pd.DataFrame(dict(game_id=[1], close_line=[6.5], close_over=[1.9], close_under=[1.9]))
    b = O.settle_totals(a, res.iloc[:0], close, date(2027, 1, 1))
    assert b.result.tolist() == ["win", "push", "void"] and b.clv[0] > 0.1 and b.units[0] == pytest.approx(0.9)


def test_history_stops_when_espn_sends_empty_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(O.settings, "WORK_DIR", tmp_path)
    monkeypatch.setattr(O, "_events", lambda d: [dict(id="9", game_date=pd.Timestamp(d), home="TOR", away="MTL")])
    monkeypatch.setattr(O, "_get", lambda u: {})
    monkeypatch.setattr(O.es, "ice_times", lambda g: [(g.game_id, "home", 1, 15.0)])
    tg = pd.DataFrame(dict(game_id=[1], season=2026, game_date=[date(2026, 12, 20)], team="TOR", opponent="MTL", is_home=True, playoff=False))
    with pytest.raises(ValueError, match="only 0 of this season's 1 past games have prices"):
        O.update_history(date(2026, 12, 29), tg, [])


def test_an_earlier_models_play_from_this_morning_stays_in_the_log():
    day = date(2026, 12, 29)
    old = pd.DataFrame(dict(date=[day, day], game_id=[1, 2], model=["score model", P.MODEL]))
    got = P.append_day(old, old.iloc[:0], day)
    assert got.model.tolist() == ["score model"]


def test_blank_prediction_is_never_a_play():
    pr = pd.DataFrame(dict(game_id=[1], game_date=[date(2026, 12, 29)], home=["TOR"], away=["MTL"], p_home=[np.nan], p_home_alt_home_goalie=[np.nan], p_home_alt_away_goalie=[np.nan]))
    fb = pd.DataFrame(dict(game=["g"], commence_utc=["x"], home=["TOR"], away=["MTL"], fair_home=[.5], best_home_price=[300], best_home_book=["d"], best_away_price=[300], best_away_book=["d"]))
    assert P.plays(pr, fb, pd.DataFrame(dict(game_id=[1], team=["TOR"], confirmed=[True])), O.BAR).empty


def test_current_prices_are_draftkings_with_its_total():
    from nhl.card.odds import odds_table
    t = odds_table([], "").reindex(range(4))
    t[["home", "away", "commence_utc"]] = ["TOR", "MTL", "c"]
    t["book"], t["side"], t["american"] = ["draftkings"] * 2 + ["fanduel"] * 2, ["home", "away"] * 2, [-120, 100, -200, 170]
    tot = pd.DataFrame([("TOR", "MTL", "c", "draftkings", "over", 6.5, 100), ("TOR", "MTL", "c", "draftkings", "under", 6.5, -120)], columns=O.PRICE_COLS)
    r = O.current_prices(t, tot).iloc[0]
    assert (r.now_home, r.now_away, r.line, r.over) == (-120, 100, 6.5, 2.0) and r.under == pytest.approx(1.8333, abs=1e-3)
    assert O.current_prices(odds_table([], ""), tot.iloc[:0]).empty
