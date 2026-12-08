"""Team codes: turns every team name used by our data sources into the NHL API's 3-letter code.
MoneyPuck writes some codes with dots (T.B) and uses old city codes for moved teams (ARI, ATL).
Anything we do not recognise raises an error, so a bad team code can never disappear silently.
"""
import pandas as pd

# The 32 current NHL API team codes.
TEAM_CODES: frozenset[str] = frozenset(
    "ANA BOS BUF CAR CBJ CGY CHI COL DAL DET EDM FLA LAK MIN MTL NJD NSH NYI NYR OTT PHI PIT SEA SJS STL TBL TOR UTA VAN VGK WPG WSH".split()
)

# Source spellings that are not the NHL API code. Old franchises point to the current franchise,
# because ratings follow the franchise.
_ALIASES: dict[str, str] = {
    "T.B": "TBL", "N.J": "NJD", "L.A": "LAK", "S.J": "SJS",  # MoneyPuck dotted codes
    "ARI": "UTA", "PHX": "UTA",                              # Arizona Coyotes -> Utah
    "ATL": "WPG",                                            # Atlanta Thrashers -> Winnipeg
}


class UnknownTeam(ValueError):
    """Raised when a team code is not one we know how to map."""


def to_nhl_code(code: str) -> str:
    """Return the NHL API code for one source code, or raise UnknownTeam."""
    if code in TEAM_CODES:
        return code
    if code in _ALIASES:
        return _ALIASES[code]
    raise UnknownTeam(f"Unknown team code: {code!r}")


def normalize_column(s: pd.Series) -> pd.Series:
    """Map every value in a column to an NHL code. Lists all unknown codes if any are found."""
    unknown = sorted({v for v in s.unique() if v not in TEAM_CODES and v not in _ALIASES})
    if unknown:
        raise UnknownTeam(f"Unknown team code(s): {', '.join(map(repr, unknown))}")
    return s.map(to_nhl_code)


# Full team names as The Odds API writes them -> NHL code.
FULL_NAMES: dict[str, str] = {
    "Anaheim Ducks": "ANA", "Boston Bruins": "BOS", "Buffalo Sabres": "BUF", "Carolina Hurricanes": "CAR",
    "Columbus Blue Jackets": "CBJ", "Calgary Flames": "CGY", "Chicago Blackhawks": "CHI",
    "Colorado Avalanche": "COL", "Dallas Stars": "DAL", "Detroit Red Wings": "DET", "Edmonton Oilers": "EDM",
    "Florida Panthers": "FLA", "Los Angeles Kings": "LAK", "Minnesota Wild": "MIN",
    "Montréal Canadiens": "MTL", "Montreal Canadiens": "MTL", "New Jersey Devils": "NJD",
    "Nashville Predators": "NSH", "New York Islanders": "NYI", "New York Rangers": "NYR",
    "Ottawa Senators": "OTT", "Philadelphia Flyers": "PHI", "Pittsburgh Penguins": "PIT",
    "Seattle Kraken": "SEA", "San Jose Sharks": "SJS", "St. Louis Blues": "STL", "St Louis Blues": "STL",
    "Tampa Bay Lightning": "TBL", "Toronto Maple Leafs": "TOR", "Utah Mammoth": "UTA",
    "Utah Hockey Club": "UTA", "Vancouver Canucks": "VAN", "Vegas Golden Knights": "VGK",
    "Winnipeg Jets": "WPG", "Washington Capitals": "WSH",
}


def full_name_to_code(name: str) -> str:
    """Return the NHL code for a full team name, or raise UnknownTeam."""
    if name in FULL_NAMES:
        return FULL_NAMES[name]
    raise UnknownTeam(f"Unknown team name: {name!r}")
