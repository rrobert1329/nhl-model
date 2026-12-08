import pytest
from nhl.card.odds import fetch_odds, odds_table, devig_power, fair_and_best
from nhl.teams import UnknownTeam


def _book(key, h, a, home="Toronto Maple Leafs", away="Montréal Canadiens"):
    return {"key": key, "title": key, "markets": [{"key": "h2h", "outcomes": [
        {"name": home, "price": h}, {"name": away, "price": a}]}]}


def _ev(books, id="g1", home="Toronto Maple Leafs", away="Montréal Canadiens"):
    return {"id": id, "commence_time": "2026-12-09T00:00:00Z", "home_team": home, "away_team": away,
            "bookmakers": books}


def test_devig_power_sums_to_one_and_differs_from_multiplicative():
    p_h, p_a = 150 / 250, 100 / 230  # -150 / +130
    h, a = devig_power(p_h, p_a)
    assert h + a == pytest.approx(1)
    assert h != pytest.approx(p_h / (p_h + p_a), abs=1e-4)
    assert h > a


def test_pinnacle_preferred():
    t = odds_table([_ev([_book("pinnacle", -150, 130), _book("draftkings", -120, 100)])], "t")
    f = fair_and_best(t).iloc[0]
    assert f.fair_home == pytest.approx(devig_power(150 / 250, 100 / 230)[0])


def test_median_fallback_without_pinnacle():
    books = [_book("draftkings", -150, 130), _book("fanduel", -140, 120), _book("betmgm", -130, 110)]
    f = fair_and_best(odds_table([_ev(books)], "t")).iloc[0]
    assert f.fair_home == pytest.approx(devig_power(140 / 240, 100 / 220)[0])


def test_best_price_us_only_highest_payout():
    books = [_book("pinnacle", -150, 140), _book("draftkings", -155, 120), _book("fanduel", -145, 125)]
    f = fair_and_best(odds_table([_ev(books)], "t")).iloc[0]
    assert (f.best_home_price, f.best_home_book) == (-145, "fanduel")
    assert (f.best_away_price, f.best_away_book) == (125, "fanduel")  # pinnacle's +140 is not US


def test_names_mapped_and_unmapped_raises():
    t = odds_table([_ev([_book("pinnacle", -150, 130)])], "t")
    assert (t.home.iloc[0], t.away.iloc[0]) == ("TOR", "MTL")
    bad = _ev([_book("pinnacle", -150, 130, away="Quebec Nordiques")], away="Quebec Nordiques")
    with pytest.raises(UnknownTeam):
        odds_table([bad], "t")


def test_fetch_odds_returns_remaining_and_hides_key():
    class R:
        headers = {"x-requests-remaining": "480"}
        def raise_for_status(self): pass
        def json(self): return [1]
    js, rem = fetch_odds("SECRET", get=lambda url, params, timeout: R())
    assert (js, rem) == ([1], 480)
    def boom(url, params, timeout): raise RuntimeError(f"fail {params['apiKey']}")
    with pytest.raises(RuntimeError) as e:
        fetch_odds("SECRET", get=boom)
    assert "SECRET" not in str(e.value)


def test_us_books_are_regulated_only():
    from nhl.card.odds import US_BOOKS
    assert US_BOOKS == {"draftkings", "fanduel", "betmgm", "williamhill_us", "betrivers", "espnbet", "fanatics",
                        "hardrockbet", "ballybet"}
    books = [_book("pinnacle", -150, 130), _book("lowvig", -105, 200), _book("bovada", -100, 190),
             _book("betmgm", -160, 120)]
    f = fair_and_best(odds_table([_ev(books)], "t")).iloc[0]
    assert (f.best_home_price, f.best_home_book, f.best_away_book) == (-160, "betmgm", "betmgm")
