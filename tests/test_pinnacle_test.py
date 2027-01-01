"""Checks the D64 study's bins and verdict on tiny made-up games."""
import pandas as pd

from scripts.studies.pinnacle_test import bins_table, verdict


def test_verdict():
    assert verdict(-0.3, 0.8) == "blending toward the market is warranted"
    assert verdict(0.2, 1.4) == "not shown"
    assert verdict(1.1, 1.9) == "the model beats Pinnacle; no blend"


def test_bins_flip_to_model_side():
    d = pd.DataFrame(dict(p_late=[0.60, 0.40, 0.55], open=[0.50, 0.47, 0.54], home_win=[0.0, 0.0, 1.0]))
    t = bins_table(d, "open")
    # game 1: home +10 pts, lost; game 2: away +7 pts, away won; game 3: home +1 pt, won
    assert list(t.index) == ["0-2", "6+"] and list(t.games) == [1, 2]
    assert t.loc["6+", "real"] == 0.5 and t.loc["6+", "closer"] == "Pinnacle"
