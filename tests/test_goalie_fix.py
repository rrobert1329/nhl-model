from dataclasses import replace

import numpy as np

from nhl.engine.ratings import expected_goals, goalie_sums
from scripts.studies.goalie_fix import with_goalies
from tests.test_ratings import NO_ADJ, synthetic_league


def test_swapping_goalie_factors_equals_a_full_rerun():
    games, tg, gg = synthetic_league()
    new = replace(NO_ADJ, goalie_carry=0.3, goalie_prior_xga=140.0, goalie_new=-0.04, goalie_half_life=130.0)
    base = expected_goals(games, tg, gg, NO_ADJ)
    got = with_goalies(base, (goalie_sums(games, gg, new), goalie_sums(games, gg, NO_ADJ)), new, NO_ADJ)
    want = expected_goals(games, tg, gg, new)
    assert np.allclose(got[["home_xg", "away_xg"]], want[["home_xg", "away_xg"]], equal_nan=True)
    assert not np.allclose(base.home_xg, want.home_xg, equal_nan=True)
