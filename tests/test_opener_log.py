import pandas as pd

from scripts import opener_log as O


def row(open_home, now_home, seen):
    return pd.DataFrame([dict(id="1", home="TOR", away="MTL", open_home=open_home, open_away=100.0, now_home=now_home, now_away=100.0, seen_at=seen)])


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
    monkeypatch.setattr(O, "_get", lambda url: dict(items=[book("Other", "-300", "+250"), book("DraftKings", "-120", "+100")]))
    assert O.prices("1") == dict(open_home=-120, open_away=100, now_home=100, now_away=100)
    monkeypatch.setattr(O, "_get", lambda url: {})
    assert O.prices("1") is None
