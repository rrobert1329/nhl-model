import pandas as pd
import pytest

from scripts.studies.slow_books import bets, snapshots


def test_a_slow_us_price_is_bet_once_and_judged_at_the_last_snapshot():
    def snap(t, pin, dk):
        return [dict(game="g", commence_utc="2026-12-10T00:00:00Z", home="TOR", away="MTL", book=b, side=s, american=a, taken_at=t)
                for b, (h, w) in (("pinnacle", pin), ("draftkings", dk)) for s, a in (("home", h), ("away", w))]
    o = pd.DataFrame(snap("2026-12-09T12:00:00Z", (-150, 150), (-120, 100)) + snap("2026-12-09T20:00:00Z", (-150, 150), (-125, 105))
                     + snap("2026-12-09T23:00:00Z", (-200, 200), (-200, 170)))
    b = bets(snapshots(o), 0.0)
    assert len(b) == 1 and b.side.iloc[0] == "home"                       # one bet, at the first good price
    assert b.ev.iloc[0] == pytest.approx(0.6 * (1 + 100 / 120) - 1)
    assert b.clv.iloc[0] == pytest.approx(2 / 3 * (1 + 100 / 120) - 1)    # the last snapshot is never bet at
