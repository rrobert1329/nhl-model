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


def test_sportsbook_prices_are_saved_within_the_daily_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(O.settings, "WORK_DIR", tmp_path)
    monkeypatch.setenv("ODDS_API_KEY", "secret")
    calls = []

    def fetch(key, regions, markets):
        calls.append((regions, markets))
        return [dict(id="g", commence_time="2026-12-30T00:00:00Z", home_team="A", away_team="B", bookmakers=[dict(key="fanduel", markets=[
            dict(key="totals", outcomes=[dict(name="Over", price=-110, point=6.5)])])])], 300 if len(calls) < 3 else 50
    t = pd.Timestamp("2026-12-29T02:00:00Z")
    for h in (0, 1, 2):
        msg = O.save_books(t + pd.Timedelta(hours=h), fetch)
    assert calls == [("us", "h2h,totals")] * 2 and "limit" in msg
    O.save_books(t + pd.Timedelta(hours=30), fetch)
    assert len(calls) == 3 and "credits left this month" in O.save_books(t + pd.Timedelta(hours=60), fetch)
    d = pd.read_parquet(tmp_path / "opener_books.parquet")
    assert len(d) == 3 and d.point.iloc[0] == 6.5 and "secret" not in d.to_string()

    def broken(*a, **k):
        raise RuntimeError("Odds API call failed")
    assert "WARN" in O.save_books(t + pd.Timedelta(days=40), broken)


def test_new_openers_counts_games_priced_for_the_first_time():
    nan = float("nan")
    log = row(nan, nan, "t0")
    assert O.new_openers(log, row(-120.0, -120.0, "t1")) == 1
    assert O.new_openers(O.add_new(log, row(-120.0, -120.0, "t1")), row(-120.0, -130.0, "t2")) == 0
