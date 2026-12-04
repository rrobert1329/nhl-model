from datetime import date
from nhl.settings import season_label, season_of, MP_GOALIE_GAMES_URL
def test_season_label(): assert season_label(2026) == "2026-27"
def test_season_of():
    assert season_of(date(2026, 12, 4)) == 2026
    assert season_of(date(2027, 3, 1)) == 2026
def test_goalie_url():
    assert MP_GOALIE_GAMES_URL("2008_to_2024").endswith("seasonPlayersSummary/goalies/2008_to_2024.zip")
