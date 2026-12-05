"""Source probe: looks at the MoneyPuck shot file, the NHL API's neutral-site and result fields, and goalie gaps.
Writes probe.md. A section that fails is written as "FAILED: <error>" and the next one still runs.
Usage: python -m scripts.studies.probe_sources --out <folder>
"""
import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path

import pandas as pd
import requests

from nhl import settings
from nhl.ingest.moneypuck import download
from nhl.ingest.nhl_api import fetch_json
from scripts.studies import results_dir

SHOTS_URL = "https://peter-tanner.com/moneypuck/downloads/shots_2023.zip"
DICT_URL = "https://peter-tanner.com/moneypuck/downloads/MoneyPuck_Shot_Data_Dictionary.csv"
DICT_WORDS = ("goal", "empty", "time", "period", "home", "team", "goalie")
DAY = "2019-11-08"  # Prague games (Chicago-Philadelphia, Buffalo-Tampa Bay)
NORTH_AMERICA = {"USA", "CAN", "US", "CA"}


def table(df: pd.DataFrame) -> str:
    """Plain-text table in a code fence (avoids needing the tabulate package)."""
    return "```\n" + df.to_string() + "\n```"


def js(obj) -> str:
    return "```json\n" + json.dumps(obj, indent=1, default=str) + "\n```"


def shots_section(get, tmp: Path) -> str:
    path = download(SHOTS_URL, tmp / "shots_2023.zip", get=get)
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        df = pd.read_csv(z.open(name), nrows=3)
    return f"File `{name}`. Columns ({len(df.columns)}): {', '.join(df.columns)}\n\n" + table(df)


def dictionary_section(get, tmp: Path) -> str:
    d = pd.read_csv(download(DICT_URL, tmp / "dictionary.csv", get=get))
    first = d.columns[0]
    keep = d[d[first].astype(str).str.lower().str.contains("|".join(DICT_WORDS))]
    return f"{len(keep)} of {len(d)} rows match.\n\n" + table(keep)


def schedule_section(get, sleep) -> str:
    games = [g for w in fetch_json(f"/schedule/{DAY}", get=get, sleep=sleep).get("gameWeek", []) if w.get("date") == DAY for g in w.get("games", [])]
    venues = lambda g: (g.get("venue") or {}).get("default", "")  # noqa: E731
    abroad = [g for g in games if g.get("neutralSite") or g.get("venueTimezone", "").startswith("Europe")
              or g.get("country") not in (None, *NORTH_AMERICA)]
    ordinary = [g for g in games if g not in abroad][:1]
    out = [f"{len(games)} games on {DAY}; venues: {', '.join(venues(g) for g in games)}", "", "Games outside North America (or flagged neutral-site):"]
    out += [js(g) for g in abroad] or ["None found by field; read the venue list above."]
    return "\n".join(out + ["", "One ordinary game:", *map(js, ordinary)])


def score_section(get, sleep) -> tuple[str, dict]:
    score = fetch_json(f"/score/{DAY}", get=get, sleep=sleep)
    games = score.get("games", [])
    shootout = [g for g in games if (g.get("gameOutcome") or {}).get("lastPeriodType") == "SO"]
    text = "One game object (the result fields that historical games carry):\n\n" + js(games[0] if games else {})
    return text + f"\n\nShootout games that day: {len(shootout)}", (shootout[0] if shootout else {})


def shootout_goals_section(game: dict) -> str:
    if not game:
        return "No shootout game in the score response."
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    rows = tg[tg.game_id == game["id"]][["game_id", "team", "is_home", "goals_for", "goals_against"]]
    scores = {t: (game.get(k) or {}).get("score") for k, t in (("homeTeam", "home"), ("awayTeam", "away"))}
    return (f"NHL API final score (includes the shootout winner's extra goal): {scores}\n\nMoneyPuck rows for game {game['id']}:\n\n"
            + table(rows)
            + "\n\nIf MoneyPuck goals equal the NHL scores, MoneyPuck counts the shootout-deciding goal; if the winner is one lower, it does not.")


def goalie_section() -> str:
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    gg = pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    reg = tg[~tg.playoff]
    have = set(zip(gg.game_id, gg.team))
    miss = reg[[(g, t) not in have for g, t in zip(reg.game_id, reg.team)]]
    if miss.empty:
        return "Every regular-season team-game has a goalie row."
    cols = ["season", "game_id", "team", "game_date"]
    return (f"{len(miss)} regular-season team-games have no goalie row.\n\nBy season:\n\n" + table(miss.groupby("season").size().to_frame("games"))
            + "\n\nBy team:\n\n" + table(miss.groupby("team").size().sort_values(ascending=False).to_frame("games"))
            + "\n\nUp to 20 examples:\n\n" + table(miss[cols].head(20)))


def run(out: str, get=requests.get, sleep=None) -> int:
    folder, parts = results_dir(out), []
    sleep = sleep or __import__("time").sleep
    shootout = {}

    def section(title, fn):
        try:
            text = fn()
        except Exception as e:  # one broken source must not hide the others
            text = f"FAILED: {e}"
        parts.append(f"## {title}\n\n{text}\n")
        return text

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        section("MoneyPuck shots_2023.zip: header and 3 rows", lambda: shots_section(get, tmp))
        section("Shot data dictionary rows", lambda: dictionary_section(get, tmp))
        section(f"NHL API /schedule/{DAY}", lambda: schedule_section(get, sleep))

        def score():
            text, shootout["game"] = score_section(get, sleep)
            return text
        section(f"NHL API /score/{DAY}", score)
        section("Shootout game: MoneyPuck goals", lambda: shootout_goals_section(shootout.get("game", {})))
        section("Team-games with no goalie row", goalie_section)
    (folder / "probe.md").write_text("# Source probe\n\n" + "\n".join(parts))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("args", nargs="*")
    sys.exit(run(p.parse_args().out))
