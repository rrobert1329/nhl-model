"""The starting-goalie model (D58): facts use earlier dates only, chances add to 1, and it learns an obvious pattern."""
import numpy as np
import pandas as pd

from nhl.engine import starter as sm


def _league(n=200, back_to_back=False):
    """One team; goalie 1 starts except on the second night of a back-to-back, when goalie 2 does."""
    rows, day = [], pd.Timestamp("2020-10-01")
    for i in range(n):
        second = i % 3 == 2
        day += pd.Timedelta(days=1 if second else 3)
        rows.append((i, 2020, day, "AAA", 2 if second else 1))
    s = pd.DataFrame(rows, columns=["game_id", "season", "game_date", "team", "starter_id"])
    gg = s.rename(columns={"starter_id": "goalie_id"}).assign(xg_against=3.0, goals_against=3.0)
    return s, gg


def test_learns_back_to_back_and_chances_add_to_one():
    c = sm.candidates(*_league(), 90, 30)
    p = sm.chances(c, sm.fit(c))
    np.testing.assert_allclose(c.assign(p=p).groupby("game_id").p.sum(), 1)
    late = c[c.game_id > 50].assign(p=p[c.game_id > 50])
    top = late.loc[late.groupby("game_id").p.idxmax()]
    assert (top.y == 1).all()


def test_facts_ignore_the_same_day_and_the_future():
    s, gg = _league(40)
    full = sm.candidates(s, gg, 90, 30)
    s2, cut = s.copy(), 30
    s2["starter_id"] = s2.starter_id.astype(object)
    s2.loc[s2.game_id >= cut, "starter_id"] = pd.NA      # not played yet
    changed = sm.candidates(s2, gg[gg.game_id < cut], 90, 30)
    a, b = (x[x.game_id <= cut][["game_id", "goalie_id", *sm.FEATURES]].reset_index(drop=True) for x in (full, changed))
    pd.testing.assert_frame_equal(a, b)


def test_a_traded_goalie_leaves_the_list_and_an_unlisted_starter_is_other():
    s, gg = _league(12)
    s.loc[11, "starter_id"] = 9
    moved = pd.DataFrame([(99, 2020, s.game_date[10], "BBB", 2, 3.0, 3.0)], columns=gg.columns)
    last = sm.candidates(s, pd.concat([gg, moved]), 90, 30).query("game_id == 11")
    assert set(last.goalie_id) == {1, sm.OTHER}
    assert last.set_index("goalie_id").y.to_dict() == {1: 0.0, sm.OTHER: 1.0}


def test_hiding_yesterday_changes_only_games_after_a_back_to_back():
    s, gg = _league(12)
    full, hid = (sm.candidates(s, gg, 90, 30, h).query("game_id == 11 and goalie_id == 1").iloc[0] for h in (0, 1))
    assert full.yesterday == 1 and hid.yesterday == 0
