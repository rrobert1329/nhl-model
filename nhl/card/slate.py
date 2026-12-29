"""Tonight's games and the model's price for each (D44). Reads the NHL schedule for the day, builds rows shaped like
the engine's game table (rest, back-to-back, travel from each team's last game), and prices each game with the
score model (D54, live since D55: one table of 60-minute scores, then overtime) three ways: with the projected goalies, with the home team's other goalie, and with the away team's other goalie.
Ratings learn only from games before today, so tonight's games can never change them.
"""
import numpy as np
import pandas as pd
import requests

from nhl.card.goalies import _starters
from nhl.engine.arenas import NEUTRAL_VENUES
from nhl.engine.games import build_games
from nhl.engine.ratings import _norm_id, expected_goals
from nhl.engine.scoretable import adjusted_goals, home_win, overtime_home_chance, price_tables
from nhl.ingest.nhl_api import fetch_json
from nhl.settings import season_of
from nhl.teams import normalize_column

SLATE_COLS = ["game_id", "game_date", "start_utc", "home", "away", "season", "neutral", "venue", "venue_tz"]


def parse_day(js: dict, day) -> pd.DataFrame:
    """Regular-season games listed on `day` (the NHL's local day, not UTC); postponed or cancelled games left out."""
    day = pd.Timestamp(day).date()
    rows = [dict(game_id=g["id"], game_date=day, start_utc=pd.Timestamp(g["startTimeUTC"]),
                 home=g["homeTeam"]["abbrev"], away=g["awayTeam"]["abbrev"], season=season_of(day),
                 neutral=bool(g.get("neutralSite", False)), venue=(g.get("venue") or {}).get("default"),
                 venue_tz=g.get("venueTimezone"))
            for d in js.get("gameWeek", []) if pd.Timestamp(d["date"]).date() == day for g in d.get("games", [])
            if g["gameType"] == 2 and g["gameScheduleState"] not in ("PPD", "CNCL")]
    df = pd.DataFrame(rows, columns=SLATE_COLS)
    df["home"], df["away"] = normalize_column(df.home), normalize_column(df.away)
    return df


def split_unknown_venues(slate: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(games we can price, neutral-site games at a venue we have no location/time zone for)."""
    bad = slate.neutral.astype(bool) & (~slate.venue.isin(list(NEUTRAL_VENUES)) | slate.venue_tz.isna())
    return slate[~bad].reset_index(drop=True), slate[bad].reset_index(drop=True)


def slate(day, get=requests.get) -> pd.DataFrame:
    """Today's regular-season games from the NHL API schedule."""
    return parse_day(fetch_json(f"/schedule/{pd.Timestamp(day).date()}", get=get), day)


def today_rows(slate: pd.DataFrame, starters: pd.DataFrame, team_games: pd.DataFrame) -> pd.DataFrame:
    """Game-table rows for tonight, built by the same code as history (build_games), from each playing team's
    last game this season plus tonight's games with no result. starters = DataFrame(game_id, team, goalie_id)."""
    day, season = slate.game_date.iloc[0], int(slate.season.iloc[0])
    tg = team_games[~team_games.playoff.astype(bool) & (team_games.season == season)
                    & (pd.to_datetime(team_games.game_date) < pd.Timestamp(day))]
    teams = set(slate.home) | set(slate.away)
    last = tg[tg.team.isin(teams)].sort_values("game_date").drop_duplicates("team", keep="last").game_id
    prev = tg[tg.game_id.isin(last)][["game_id", "season", "game_date", "team", "goals_for", "is_home", "playoff"]]
    new = pd.concat([slate.assign(team=slate[s], is_home=s == "home") for s in ("home", "away")])
    new = new.assign(goals_for=np.nan, playoff=False)[prev.columns]
    tgx = pd.concat([prev, new], ignore_index=True)
    # results only need home/away/venue here: history goals come from team_games, tonight's are unknown
    h, a = tgx[tgx.is_home.astype(bool)], tgx[~tgx.is_home.astype(bool)]
    res = h[["game_id", "team", "goals_for"]].rename(columns={"team": "home", "goals_for": "home_goals"}).merge(
        a[["game_id", "team", "goals_for"]].rename(columns={"team": "away", "goals_for": "away_goals"}), on="game_id")
    res = res.merge(slate[["game_id", "neutral", "venue", "venue_tz"]], on="game_id", how="left").rename(
        columns={"neutral": "neutral_site"})
    res["last_period"] = pd.NA
    st = starters.rename(columns={"goalie_id": "starter_id"})[["game_id", "team", "starter_id"]]
    st = st.assign(starter_id=st.starter_id.map(_norm_id).astype("Int64"))
    g = build_games(tgx, None, res, st, last_season=season)
    return g[g.game_id.isin(slate.game_id)].reset_index(drop=True)


def other_goalie(team, starter, day, goalie_games):
    """The team's most-used goalie this season other than `starter` (None if it has used no other)."""
    s = _starters(goalie_games)
    s = s[(s.team == team) & (pd.to_datetime(s.game_date) < pd.Timestamp(day))
          & (s.goalie_id.map(_norm_id) != _norm_id(starter))]
    s = s[s.game_id.isin(goalie_games.game_id[goalie_games.season == season_of(pd.Timestamp(day).date())])]
    return None if s.empty else _norm_id(s.goalie_id.value_counts().index[0])


def _p_home(rows, team_games, goalie_games, params, sim, sp):
    """Home-win chance: ahead after 60 minutes + tied x wins after that. Its own pull toward average (gap_early,
    gap_late) replaces the D43 shrink, so nothing is shrunk afterwards."""
    if sp["sigma0"]:
        raise ValueError("score.json has rating uncertainty on (sigma0), but the card does not feed it games played")
    xg = expected_goals(rows, team_games, goalie_games, params, unlock_locked=True)
    if xg[["home_xg", "away_xg"]].isna().any().any():
        raise ValueError("no expected goals for some of tonight's games (no history?)")
    home, away = adjusted_goals(xg.home_xg, xg.away_xg, xg.league_goals, rows.neutral, rows.game_date, sim, sp,
                                params.home_ice)
    return home_win(price_tables(home, away, 0.0, sim, sp), overtime_home_chance(home, away, sim))


def price_slate(slate, starters, inputs, params, sim, sp, extra_games=None) -> pd.DataFrame:
    """Home-win chance per game: projected goalies, and with each side's other goalie. sp = score.json settings.
    inputs = (team_games, goalie_games); only rows dated before the slate day are used. extra_games = last night's
    games not in team_games yet (from the NHL feed, no xG): used for rest, travel and last game only, never ratings."""
    tg, gg = inputs
    day = pd.Timestamp(slate.game_date.iloc[0])
    tg, gg = tg[pd.to_datetime(tg.game_date) < day], gg[pd.to_datetime(gg.game_date) < day]
    rows = today_rows(slate, starters, tg if extra_games is None or extra_games.empty
                      else pd.concat([tg, extra_games[~extra_games.game_id.isin(tg.game_id)]], ignore_index=True))
    # a goalie the engine has never seen in a regular-season game counts as average (as in score_holdout)
    known = {_norm_id(x) for x in gg.goalie_id[~gg.game_id.isin(tg.game_id[tg.playoff.astype(bool)])].dropna()}
    for s in ("home", "away"):
        rows[f"{s}_starter_id"] = rows[f"{s}_starter_id"].where(rows[f"{s}_starter_id"].map(_norm_id).isin(known), pd.NA)
    out = rows[["game_id", "game_date", "home", "away"]].copy()
    out["p_home"] = _p_home(rows, tg, gg, params, sim, sp)
    for s in ("home", "away"):
        alt = [other_goalie(t, g, day, gg) for t, g in zip(rows[s], rows[f"{s}_starter_id"])]
        out[f"{s}_alt_goalie"] = alt
        alt_rows = rows.assign(**{f"{s}_starter_id": pd.array([a if a in known else pd.NA for a in alt], "Int64")})
        out[f"p_home_alt_{s}_goalie"] = _p_home(alt_rows, tg, gg, params, sim, sp)
    first = ["game_id", "p_home", "p_home_alt_home_goalie", "p_home_alt_away_goalie"]
    return out[first + [c for c in out.columns if c not in first]]
