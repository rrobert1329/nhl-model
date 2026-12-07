"""Builds the game table: one row per regular-season game with rest, back-to-backs, travel, time-zone jumps,
neutral-site flag, final result and starting goalies. The ratings engine reads exactly this table.
Seasons 2015+ get results and starters from the NHL feed and shots; 2008-2014 are warm-up only.
"""
import math
from functools import lru_cache
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from nhl.engine.arenas import NEUTRAL_VENUES, arena_for

FIRST_SEASON, LAST_SEASON, RESULTS_FROM = 2008, 2024, 2015  # 2025+ is locked (D21)
TZ_JUMP_HOURS = 2


def starters_from_shots(shots: pd.DataFrame) -> pd.DataFrame:
    """Each team's starting goalie = the goalie who faced the opponent's first shot (empty-net shots skipped)."""
    s = shots[shots.goalie_id.notna()].sort_values(["game_id", "period", "game_seconds"], kind="stable")
    s = s.assign(team=np.where(s.is_home.astype(bool), s.away, s.home))  # the goalie's team is the non-shooter
    first = s.drop_duplicates(["game_id", "team"])
    return first[["game_id", "team", "goalie_id"]].rename(columns={"goalie_id": "starter_id"}).astype(
        {"starter_id": "Int64"}).reset_index(drop=True)


def _miles(lat1, lon1, lat2, lon2) -> float:
    """Great-circle (haversine) distance in miles."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(a))


@lru_cache(maxsize=None)
def _utc_offset_hours(tz: str, day) -> float:
    return ZoneInfo(tz).utcoffset(datetime(day.year, day.month, day.day, 12)).total_seconds() / 3600


def build_games(team_games, goalie_games, results, starters, last_season=LAST_SEASON) -> pd.DataFrame:
    """One row per regular-season game, seasons 2008 to `last_season` (default 2024).
    `goalie_games` is accepted for the agreed interface (starters come from `starters`);
    `results` is the NHL score-feed history."""
    tg = team_games[~team_games.playoff.astype(bool) & team_games.season.between(FIRST_SEASON, last_season)]
    side = ["game_id", "season", "game_date", "team", "goals_for"]
    g = tg[tg.is_home.astype(bool)][side].rename(columns={"team": "home", "goals_for": "home_goals"}).merge(
        tg[~tg.is_home.astype(bool)][["game_id", "team", "goals_for"]].rename(
            columns={"team": "away", "goals_for": "away_goals"}), on="game_id")
    g["game_date"] = pd.to_datetime(g.game_date).dt.date
    g["neutral"], g["went_ot"], g["last_period"] = False, pd.NA, pd.NA
    g["venue"], g["venue_tz"] = pd.NA, pd.NA

    scored = g.season >= RESULTS_FROM
    r = results.drop_duplicates("game_id").set_index("game_id")
    missing = g.game_id[scored & ~g.game_id.isin(r.index)]
    if len(missing):
        raise ValueError(f"{len(missing)} games of {RESULTS_FROM}+ missing from results_history, e.g. {list(missing[:5])}")
    rr = r.reindex(g.game_id[scored])
    idx = g.index[scored]
    swapped = (rr.home.to_numpy() != g.home[scored].to_numpy()) | (rr.away.to_numpy() != g.away[scored].to_numpy())
    if swapped.any():  # goals are taken from the NHL feed by game id: its teams must be MoneyPuck's teams
        raise ValueError(f"{int(swapped.sum())} games: home/away differ between team_games and results_history, "
                         f"e.g. {list(g.game_id[scored][swapped][:5])}")
    g.loc[idx, "home_goals"], g.loc[idx, "away_goals"] = rr.home_goals.to_numpy(), rr.away_goals.to_numpy()
    g.loc[idx, "neutral"] = rr.neutral_site.fillna(False).astype(bool).to_numpy()
    g.loc[idx, "last_period"] = rr.last_period.to_numpy()
    g.loc[idx, "went_ot"] = rr.last_period.isin(["OT", "SO"]).where(rr.last_period.notna(), pd.NA).to_numpy()
    g.loc[idx, "venue"], g.loc[idx, "venue_tz"] = rr.venue.to_numpy(), rr.venue_tz.to_numpy()
    g["neutral"] = g.neutral.astype(bool)
    g["went_ot"] = g.went_ot.astype("boolean")
    g["home_win"] = g.home_goals > g.away_goals

    # where each game is played
    unknown = g[g.neutral & ~g.venue.isin(NEUTRAL_VENUES)].drop_duplicates("venue")
    if len(unknown):
        raise ValueError("unknown neutral venues, add them to NEUTRAL_VENUES: "
                         + "; ".join(f"{v!r} (game {i})" for v, i in zip(unknown.venue, unknown.game_id)))
    lat, lon, tz = [], [], []
    for row in g.itertuples():
        if row.neutral:
            (la, lo), z = NEUTRAL_VENUES[row.venue], row.venue_tz
        else:
            la, lo, z = arena_for(row.home, row.season)
        lat.append(la), lon.append(lo), tz.append(z)
    g["lat"], g["lon"], g["tz"] = lat, lon, tz

    # per-team history: previous game's date, season, venue
    long = pd.concat([g.assign(team=g[s], side=s) for s in ("home", "away")]).sort_values(
        ["team", "game_date", "game_id"], kind="stable")
    prev = long.groupby("team")[["game_date", "season", "lat", "lon", "tz"]].shift()
    first = prev.season.ne(long.season)  # no previous game, or it was last season
    rest = pd.Series([(d - p).days if isinstance(p, type(d)) else 7 for d, p in zip(long.game_date, prev.game_date)],
                     index=long.index).where(~first, 7)
    miles, jump = [], []
    for f, row, p in zip(first, long.itertuples(), prev.itertuples()):
        if f:
            miles.append(0.0), jump.append(False)
            continue
        miles.append(_miles(p.lat, p.lon, row.lat, row.lon))
        # offset of each venue on its own game date
        jump.append(abs(_utc_offset_hours(row.tz, row.game_date) - _utc_offset_hours(p.tz, p.game_date)) >= TZ_JUMP_HOURS)
    long = long.assign(rest=rest.astype(int), miles=miles, jump=jump)

    for s in ("home", "away"):
        part = long[long.side == s].set_index("game_id")
        g[f"{s}_rest_days"] = g.game_id.map(part.rest).astype(int)
        g[f"{s}_b2b"] = g[f"{s}_rest_days"] == 1
        g[f"{s}_travel_miles"] = g.game_id.map(part.miles).astype(float)
        g[f"{s}_tz_jump"] = g.game_id.map(part.jump).astype(bool)
        st = starters.rename(columns={"team": s, "starter_id": f"{s}_starter_id"})
        g = g.merge(st[["game_id", s, f"{s}_starter_id"]].drop_duplicates(["game_id", s]), on=["game_id", s], how="left")
        g[f"{s}_starter_id"] = g[f"{s}_starter_id"].astype("Int64").where(g.season >= RESULTS_FROM, pd.NA)

    cols = ["game_id", "season", "game_date", "home", "away", "neutral", "home_goals", "away_goals", "home_win",
            "went_ot", "last_period", "home_rest_days", "away_rest_days", "home_b2b", "away_b2b",
            "home_travel_miles", "away_travel_miles", "home_tz_jump", "away_tz_jump",
            "home_starter_id", "away_starter_id"]
    return g.sort_values(["game_date", "game_id"]).reset_index(drop=True)[cols]
