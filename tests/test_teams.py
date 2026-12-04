import pandas as pd
import pytest
from nhl.teams import to_nhl_code, normalize_column, UnknownTeam, TEAM_CODES
@pytest.mark.parametrize("src,want", [("T.B","TBL"),("N.J","NJD"),("L.A","LAK"),("S.J","SJS"),
    ("TBL","TBL"),("ARI","UTA"),("PHX","UTA"),("ATL","WPG"),("UTA","UTA")])
def test_maps(src, want): assert to_nhl_code(src) == want
def test_unknown_raises():
    with pytest.raises(UnknownTeam): to_nhl_code("XYZ")
def test_32_teams(): assert len(TEAM_CODES) == 32
def test_normalize_column_maps_every_value():
    s = pd.Series(["T.B", "ARI", "TOR"])
    assert list(normalize_column(s)) == ["TBL", "UTA", "TOR"]
def test_normalize_column_raises_naming_unknown_codes():
    s = pd.Series(["TOR", "XYZ", "QQQ"])
    with pytest.raises(UnknownTeam, match="XYZ"):
        normalize_column(s)
