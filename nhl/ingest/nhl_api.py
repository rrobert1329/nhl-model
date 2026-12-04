"""NHL API ingest: fetches the league schedule and final scores from api-web.nhle.com (no key needed).
Turns the raw JSON into small clean tables with NHL team codes.
"""
import time

import pandas as pd
import requests

from nhl.settings import NHL_API_BASE
from nhl.teams import normalize_column

SCHEDULE_COLS = ["game_id", "game_date", "start_utc", "home", "away", "game_type", "schedule_state"]
SCORE_COLS = ["game_id", "game_date", "home", "away", "home_goals", "away_goals", "last_period"]


def fetch_json(path: str, get=requests.get, sleep=time.sleep) -> dict:
    """GET NHL_API_BASE + path as JSON. Tries 3 times, then raises the last error."""
    for attempt in range(3):
        try:
            r = get(NHL_API_BASE + path, timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception:
            if attempt == 2:
                raise
            sleep(2 * (attempt + 1))


def parse_schedule(js: dict) -> pd.DataFrame:
    """One row per scheduled game for every day in the response. Keeps regular season and playoffs only,
    and drops postponed or cancelled games. game_date is the API's listed (local) day, not the UTC day."""
    rows = [
        {"game_id": g["id"], "game_date": pd.Timestamp(day["date"]).date(),
         "start_utc": pd.Timestamp(g["startTimeUTC"]), "home": g["homeTeam"]["abbrev"],
         "away": g["awayTeam"]["abbrev"], "game_type": g["gameType"], "schedule_state": g["gameScheduleState"]}
        for day in js.get("gameWeek", []) for g in day.get("games", [])
        if g["gameType"] in (2, 3) and g["gameScheduleState"] not in ("PPD", "CNCL")
    ]
    df = pd.DataFrame(rows, columns=SCHEDULE_COLS)
    df["home"], df["away"] = normalize_column(df.home), normalize_column(df.away)
    return df


def _score_row(g: dict, js: dict) -> dict:
    """Read one finished game. A missing score or outcome stops the run, so no game is silently lost."""
    try:
        return {"game_id": g["id"], "game_date": pd.Timestamp(g.get("gameDate") or js["currentDate"]).date(),
                "home": g["homeTeam"]["abbrev"], "away": g["awayTeam"]["abbrev"],
                "home_goals": g["homeTeam"]["score"], "away_goals": g["awayTeam"]["score"],
                "last_period": g["gameOutcome"]["lastPeriodType"]}
    except KeyError as e:
        raise ValueError(f"Game {g.get('id')} is {g['gameState']} but is missing field {e}") from e


def parse_scores(js: dict) -> pd.DataFrame:
    """One row per finished regular-season or playoff game (FINAL or OFF). last_period is REG, OT or SO.
    Preseason and all-star games are dropped: their team codes are not NHL teams."""
    rows = [_score_row(g, js) for g in js.get("games", [])
            if g["gameState"] in ("FINAL", "OFF") and g["gameType"] in (2, 3)]
    df = pd.DataFrame(rows, columns=SCORE_COLS)
    df["home"], df["away"] = normalize_column(df.home), normalize_column(df.away)
    return df
