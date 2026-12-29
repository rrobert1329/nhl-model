import numpy as np
import pandas as pd
import pytest

from nhl.engine.calibrate import _logit
from scripts.studies import edge_forward as F


def test_only_openers_we_saw_appear_count():
    nan = float("nan")
    log = pd.DataFrame([("a", nan, nan, "2026-12-29T10:00Z"), ("a", -120.0, -125.0, "2026-12-29T11:00Z"), ("a", -120.0, -140.0, "2026-12-29T12:00Z"),
                        ("b", -110.0, -110.0, "2026-12-29T10:00Z")], columns=["id", "open_home", "now_home", "seen_at"]).assign(now_away=100.0)
    s = F.first_seen(log)
    assert s.id.tolist() == ["a"] and s.now_home.iloc[0] == -125           # the price on offer then, not the later one


def test_gaps_follow_the_price_we_could_take():
    m = pd.DataFrame(dict(id=["a"], open=[0.5], open_home=[-105.0], open_away=[-105.0], mkt_gap_g=[0.2], gap=[0.1]))
    got = F.at_seen_price(m, pd.DataFrame(dict(id=["a"], now_home=[-130.0], now_away=[110.0])), "moneyline")
    assert got.open_home[0] == -130 and got.mkt_gap_g[0] + _logit(got.open[0]) == pytest.approx(0.2 + _logit(0.5))


def test_verdict_reads_only_at_the_planned_looks():
    b = pd.DataFrame(dict(day=np.repeat(pd.date_range("2027-01-01", periods=30), 2), clv=np.tile([0.02, 0.04], 30)))
    v = F.verdict(b, 60)
    assert "look at 50: 50 bets, CLV +3.00%" in v and "PASS" in v and "look at 100: not yet" in v
    assert "no pass" in F.verdict(b.assign(clv=0.005), 60) and "not yet" in F.verdict(b.iloc[:0], 0)
