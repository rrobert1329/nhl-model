from datetime import date
from nhl.settings import season_label, season_of, MP_GOALIE_GAMES_URL
def test_season_label(): assert season_label(2026) == "2026-27"
def test_season_of():
    assert season_of(date(2026, 12, 4)) == 2026
    assert season_of(date(2027, 3, 1)) == 2026
def test_goalie_url():
    assert MP_GOALIE_GAMES_URL("2008_to_2024").endswith("seasonPlayersSummary/goalies/2008_to_2024.zip")


def test_bubble_playoffs_belong_to_2019_20():
    # The 2019-20 playoffs ran into late Sep 2020 (COVID bubble); MoneyPuck labels them season 2019.
    assert season_of(date(2020, 9, 28)) == 2019
    assert season_of(date(2020, 8, 15)) == 2019
    assert season_of(date(2021, 1, 13)) == 2020
    assert season_of(date(2021, 9, 30)) == 2021
