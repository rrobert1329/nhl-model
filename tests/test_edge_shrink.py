"""Tests for the edge-shrink study (D56): the slopes find a planted share, the rule picks w, limits hold."""
import numpy as np
import pandas as pd
import pytest

from nhl.card.goalies import fallback_starter
from scripts.studies import edge_shrink as es


def _games(w, n=6000, seed=1):
    """Fake games where the close, and the truth, sit the share w of the way from the opener to the model."""
    r = np.random.default_rng(seed)
    inv = lambda x: 1 / (1 + np.exp(-x))
    o = r.normal(0.15, 0.4, n)
    m = o + r.normal(0, 0.2, n)
    c = o + w * (m - o) + r.normal(0, 0.05, n)
    d = pd.DataFrame(dict(game_date=pd.Timestamp("2024-01-01") + pd.to_timedelta(np.arange(n) // 8, "D"), season=2024,
                          open=inv(o), p=inv(m), close=inv(c)))
    d["home_win"] = r.random(n) < d.close
    fair = lambda p: np.where(p >= .5, -100 * p / (1 - p), 100 * (1 - p) / p)
    d["open_home"], d["open_away"] = fair(d.open * 1.01), fair((1 - d.open) * 1.01)   # a 2% bookmaker margin
    return d


def test_slopes_find_the_planted_share():
    s = es.slopes(_games(0.3), boot=100)
    assert s["move"][0] == pytest.approx(0.3, abs=0.02)
    assert s["result"][1] < 0.3 < s["result"][2]


def test_choose_follows_the_rule():
    c = lambda move, result: es.choose(dict(move=move, result=result))
    assert c((0.10, -0.01, 0.2), (0.5, 0.2, 0.8)) == 0           # no evidence
    assert c((0.10, 0.05, 0.2), (0.3, -0.1, 0.8)) == 0.10        # the two agree
    assert c((0.40, 0.35, 0.45), (0.1, -0.1, 0.3)) == 0.1        # results say less
    assert c((0.10, 0.05, 0.2), (0.6, 0.3, 0.9)) == 0.10         # results say more: stay with the smaller


def test_believe_moves_part_of_the_way():
    assert es.believe(0.6, 0.5, 0) == pytest.approx(0.5)
    assert es.believe(0.6, 0.5, 1) == pytest.approx(0.6)
    assert 0.5 < es.believe(0.6, 0.5, 0.5) < 0.6


def test_bets_respect_limit_bar_and_daily_cap():
    b = es.bets(_games(0.3), 1.0, (0.03, 0.05))
    assert len(b) and b.gap.abs().max() <= es.LIMIT and b.ev.min() >= 0.03 and b.groupby("day").size().max() <= 3
    assert es.bets(_games(0.3), 0.0, (0.0, 0.0)).empty           # believing nothing means betting nothing


def test_fast_fallback_goalie_matches_the_card_rule():
    r = np.random.default_rng(3)
    days = pd.Timestamp("2025-01-01") + pd.to_timedelta(np.cumsum(r.integers(1, 3, 40)), "D")
    gg = pd.DataFrame(dict(game_id=range(40), team="BOS", game_date=days, goalie_id=r.choice([1, 2], 40, p=[.65, .35]), ice_time_s=3600))
    games = pd.DataFrame(dict(home="BOS", away="BOS", game_date=days[5:]))
    fast = es.fallback_starters(games, gg).home_starter_id.tolist()
    assert fast == [fallback_starter("BOS", d, gg, gg) for d in games.game_date]
