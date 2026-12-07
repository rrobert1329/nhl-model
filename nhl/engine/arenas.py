"""Where each team plays (city-level coordinates and time zone) and where the neutral-site games are held.
Plain data plus one lookup function. Moves inside one metro area are ignored: one point per city.
"""
E, C, M, P = "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles"
LAST = 9999  # "still there today"

# team -> [(first_season, last_season, lat, lon, IANA time zone)]; seasons are start years (2015 = 2015-16).
ARENAS: dict[str, list[tuple[int, int, float, float, str]]] = {
    "ANA": [(1993, LAST, 33.808, -117.877, P)], "BOS": [(1924, LAST, 42.366, -71.062, E)],
    "BUF": [(1970, LAST, 42.875, -78.876, E)], "CAR": [(1999, LAST, 35.803, -78.722, E)],
    "CBJ": [(2000, LAST, 39.969, -83.006, E)], "CGY": [(1980, LAST, 51.037, -114.052, M)],
    "CHI": [(1994, LAST, 41.881, -87.674, C)], "COL": [(1999, LAST, 39.749, -105.008, M)],
    "DAL": [(1993, LAST, 32.790, -96.810, C)], "DET": [(2017, LAST, 42.341, -83.055, E),
                                                      (1979, 2016, 42.325, -83.055, E)],
    "EDM": [(1974, LAST, 53.547, -113.498, M)], "FLA": [(1998, LAST, 26.158, -80.326, E)],
    "LAK": [(1999, LAST, 34.043, -118.267, P)], "MIN": [(2000, LAST, 44.945, -93.101, C)],
    "MTL": [(1996, LAST, 45.496, -73.569, E)], "NJD": [(2007, LAST, 40.734, -74.171, E)],
    "NSH": [(1998, LAST, 36.159, -86.779, C)], "NYI": [(1972, LAST, 40.700, -73.900, E)],
    "NYR": [(1968, LAST, 40.751, -73.994, E)], "OTT": [(1996, LAST, 45.297, -75.927, E)],
    "PHI": [(1996, LAST, 39.901, -75.172, E)], "PIT": [(1967, LAST, 40.439, -79.989, E)],
    "SEA": [(2021, LAST, 47.622, -122.354, P)], "SJS": [(1993, LAST, 37.333, -121.901, P)],
    "STL": [(1994, LAST, 38.627, -90.203, C)], "TBL": [(1996, LAST, 27.943, -82.452, E)],
    "TOR": [(1999, LAST, 43.643, -79.379, E)],
    "UTA": [(1996, 2023, 33.532, -112.261, "America/Phoenix"),   # Phoenix/Arizona Coyotes
            (2024, LAST, 40.768, -111.901, M)],                   # Utah, from 2024-25
    "VAN": [(1995, LAST, 49.278, -123.109, P)], "VGK": [(2017, LAST, 36.102, -115.178, P)],
    "WSH": [(1997, LAST, 38.898, -77.021, E)],
    "WPG": [(1999, 2010, 33.757, -84.396, E),                     # Atlanta Thrashers
            (2011, LAST, 49.893, -97.144, C)],                    # Winnipeg Jets
}

# NHL venue name -> (lat, lon) for neutral-site regular-season games. The study run names any we missed.
NEUTRAL_VENUES: dict[str, tuple[float, float]] = {
    "Ericsson Globe": (59.293, 18.083), "Avicii Arena": (59.293, 18.083),          # Stockholm
    "Veikkaus Arena": (60.2052, 24.9257),  # Helsinki
    "Hartwall Arena": (60.205, 24.927), "Helsinki Ice Hall": (60.205, 24.927),     # Helsinki
    "O2 Arena": (50.105, 14.492), "O2 arena": (50.105, 14.492),                    # Prague
    "Nokia Arena": (61.495, 23.775), "Scandinavium": (57.700, 11.986),             # Tampere, Gothenburg
    "Falcon Stadium": (38.998, -104.843),                                          # Colorado Springs, 2020
    "Edgewood Tahoe Resort": (38.965, -119.942),                                   # Lake Tahoe, 2021
    "Gillette Stadium": (42.091, -71.264), "Busch Stadium": (38.623, -90.193),
    "Citi Field": (40.757, -73.846), "Notre Dame Stadium": (41.698, -86.234),
    "Cotton Bowl": (32.779, -96.760), "Target Field": (44.982, -93.278),
    "Fenway Park": (42.347, -71.097), "TCF Bank Stadium": (44.976, -93.224),
    "Coors Field": (39.756, -104.994), "Heinz Field": (40.447, -80.016),
    "Navy-Marine Corps Memorial Stadium": (38.985, -76.510),
    "Lincoln Financial Field": (39.901, -75.168), "Mosaic Stadium": (50.453, -104.625),
    "Tim Hortons Field": (43.253, -79.828), "Commonwealth Stadium": (53.559, -113.474),
    "Raymond James Stadium": (27.976, -82.503), "Carter-Finley Stadium": (35.800, -78.719),
    "Commonwealth Stadium, Edmonton": (53.5598, -113.4769), "Cotton Bowl Stadium": (32.7797, -96.7597),
    "Exhibition Stadium": (43.6332, -79.4186), "Investors Group Field": (49.8075, -97.1426),
    "Lansdowne Park": (45.3982, -75.6838), "O2 Czech Republic": (50.1047, 14.4932),
    "Ohio Stadium": (40.0017, -83.0197), "T-Mobile Park": (47.5914, -122.3325),
    "Wrigley Field": (41.9484, -87.6553),
    "Nissan Stadium": (36.166, -86.771), "MetLife Stadium": (40.814, -74.074),
    "loanDepot park": (25.7781, -80.2197),  # Miami
    "Princess Auto Stadium": (49.8075, -97.1426),  # Winnipeg; formerly Investors Group Field
}


def arena_for(team: str, season: int) -> tuple[float, float, str]:
    """(lat, lon, time zone) of a team's home arena that season; ValueError if we have none."""
    for first, last, lat, lon, tz in ARENAS.get(team, []):
        if first <= season <= last:
            return lat, lon, tz
    raise ValueError(f"no arena known for team {team!r} in season {season}")
