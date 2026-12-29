"""Odds for the daily card: download moneylines from The Odds API, turn them into a table, remove the
bookmaker's margin (power method) and find the best US price per side. Odds are for comparison only;
nothing here feeds the model. The API key is never logged or returned.
"""
import pandas as pd
import requests
from scipy.optimize import brentq

from nhl.teams import full_name_to_code

URL = "https://api.the-odds-api.com/v4/sports/icehockey_nhl/odds"
US_BOOKS = frozenset("draftkings fanduel betmgm williamhill_us betrivers espnbet fanatics hardrockbet "
                     "ballybet".split())  # regulated US books only (D44 amendment)


def fetch_odds(key: str, get=requests.get, regions="us,eu", markets="h2h") -> tuple[list, int | None]:
    """Download today's NHL prices (moneylines unless `markets` says more; each region x market costs one credit). Returns (events, requests remaining). Errors never show the key."""
    params = {"apiKey": key, "regions": regions, "markets": markets, "oddsFormat": "american"}
    try:
        r = get(URL, params=params, timeout=30)
        r.raise_for_status()
        rem = r.headers.get("x-requests-remaining")
        return r.json(), int(rem) if rem is not None else None
    except Exception as e:
        raise RuntimeError(f"Odds API call failed ({type(e).__name__})") from None


def _prob(american: float) -> float:
    """Raw implied chance of an American price (1 / decimal odds)."""
    return 100 / (american + 100) if american > 0 else -american / (-american + 100)


def odds_table(js: list, taken_at) -> pd.DataFrame:
    """One row per game x book x side. Raises UnknownTeam for a team name we cannot map."""
    rows = []
    for ev in js:
        home, away = full_name_to_code(ev["home_team"]), full_name_to_code(ev["away_team"])
        for b in ev["bookmakers"]:
            for m in b["markets"]:
                if m["key"] != "h2h":
                    continue
                for o in m["outcomes"]:
                    if o["name"] not in (ev["home_team"], ev["away_team"]):
                        continue  # e.g. a draw
                    rows.append(dict(game=ev["id"], commence_utc=ev["commence_time"], home=home, away=away,
                                     book=b["key"], side="home" if o["name"] == ev["home_team"] else "away",
                                     american=o["price"], taken_at=taken_at))
    return pd.DataFrame(rows, columns=["game", "commence_utc", "home", "away", "book", "side", "american",
                                       "taken_at"])


def devig_power(p_home_raw: float, p_away_raw: float) -> tuple[float, float]:
    """Power method: find k with p_h^k + p_a^k = 1 and return the two fair chances."""
    k = brentq(lambda k: p_home_raw ** k + p_away_raw ** k - 1, 0.01, 10)
    return p_home_raw ** k, p_away_raw ** k


def fair_and_best(table: pd.DataFrame) -> pd.DataFrame:
    """Per game: fair_home (Pinnacle no-vig, else median no-vig across books; fair_source says which), the snapshot
    time (taken_at) and the best US price per side."""
    out = []
    for game, g in table.groupby("game", sort=False):
        piv = g.pivot_table(index="book", columns="side", values="american", aggfunc="first").dropna()
        fair = {b: devig_power(_prob(r["home"]), _prob(r["away"]))[0] for b, r in piv.iterrows()}
        row = dict(game=game, commence_utc=g.commence_utc.iloc[0], home=g.home.iloc[0], away=g.away.iloc[0],
                   fair_home=fair.get("pinnacle", pd.Series(fair).median() if fair else float("nan")),
                   fair_source="pinnacle" if "pinnacle" in fair else "median", taken_at=g.taken_at.max())
        us = g[g.book.isin(US_BOOKS)]
        for side in ("home", "away"):
            s = us[us.side == side]
            # higher American number = bigger payout, for favourites and underdogs alike
            best = s.loc[s.american.idxmax()] if len(s) else None
            row[f"best_{side}_price"] = None if best is None else best.american
            row[f"best_{side}_book"] = None if best is None else best.book
        out.append(row)
    return pd.DataFrame(out)
