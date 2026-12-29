import pandas as pd

from scripts import opener_log as O


def row(open_home, now_home, seen):
    return pd.DataFrame([dict(id="1", home="TOR", away="MTL", open_home=open_home, open_away=100.0, now_home=now_home, **dict.fromkeys(O.TOTAL, 6.5), now_away=100.0, seen_at=seen)])


def test_only_changes_are_saved():
    nan = float("nan")
    log = O.add_new(None, row(nan, nan, "t0"))                       # no price yet
    assert len(O.add_new(log, row(nan, nan, "t1"))) == 1
    log = O.add_new(log, row(-120.0, -120.0, "t2"))                  # the opener appears
    assert len(O.add_new(log, row(-120.0, -120.0, "t3"))) == 2
    assert O.add_new(log, row(-120.0, -130.0, "t4")).seen_at.tolist() == ["t0", "t2", "t4"]


def test_prices_reads_draftkings_only(monkeypatch):
    side = lambda a: dict(open=dict(moneyLine=dict(american=a)), current=dict(moneyLine=dict(american="EVEN")))
    book = lambda n, h, a: dict(provider=dict(name=n), homeTeamOdds=side(h), awayTeamOdds=side(a))
    total = dict(total=dict(american="6.5"), over=dict(decimal=1.9), under=dict(decimal=1.95))
    monkeypatch.setattr(O, "_get", lambda url: dict(items=[book("Other", "-300", "+250"),
                                                           {**book("DraftKings", "-120", "+100"), "open": total, "current": total}]))
    p = O.prices("1")
    assert [p[k] for k in O.ML] == [-120, 100, 100, 100] and [p[k] for k in O.TOTAL] == [6.5, 1.9, 1.95] * 2
    monkeypatch.setattr(O, "_get", lambda url: {})
    assert O.prices("1") is None


def test_a_log_from_before_totals_gets_them_added():
    old = row(-120.0, -120.0, "t0").drop(columns=O.TOTAL)
    log = O.add_new(old, row(-120.0, -120.0, "t1"))
    assert len(log) == 2 and log.open_line.iloc[1] == 6.5 and len(O.add_new(log, row(-120.0, -120.0, "t2"))) == 2


def test_unpriced_counts_later_games_without_a_look():
    day = lambda n: pd.Timestamp("2026-12-29") + pd.Timedelta(days=n)  # noqa: E731
    ev = [dict(game_date=day(n), home=h, away="MTL") for n, h in ((0, "TOR"), (1, "BOS"), (1, "NYR"), (2, "UTA"))]
    assert O.unpriced(ev, [{}, {}, None, None], None, day(0)) == (1, 2)          # tonight's TOR game never counts
    looks = pd.DataFrame(dict(date=[day(1).date()], home=["BOS"], away=["MTL"]))
    assert O.unpriced(ev, [{}, {}, None, None], looks, day(0)) == (0, 1)
    assert O.unpriced(ev[:2], [{}, {}], looks, day(0)) == (0, 0) and O.unpriced([], [], None, day(0)) == (0, 0)
