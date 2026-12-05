"""Study: one-time history of NHL final results (regular season, 2015-10-01 to 2025-06-30) from the NHL API.
Saves raw/results_history.parquet; a re-run only fetches dates not saved yet. Exits 1 if any team_games game is missing.
Usage: python -m scripts.studies.fetch_results --out <folder>
"""
import argparse
import sys
import time

import pandas as pd

from nhl import settings
from nhl.ingest.nhl_api import fetch_json, parse_scores
from scripts.studies import results_dir

FIRST, LAST = pd.Timestamp("2015-10-01").date(), pd.Timestamp("2025-06-30").date()
COLS = ["game_id", "game_date", "home", "away", "home_goals", "away_goals", "last_period", "neutral_site", "venue", "venue_tz"]


def run(out: str, get=None, sleep=time.sleep, pause: float = 0.2) -> int:
    folder = results_dir(out)
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    tg = tg[~tg.playoff]
    dates = sorted(d for d in tg.game_date.unique() if FIRST <= d <= LAST)
    path = settings.RAW_DIR / "results_history.parquet"
    have = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=COLS)
    if not set(COLS) <= set(have.columns):  # saved before the venue columns existed: fetch everything again
        have = pd.DataFrame(columns=COLS)
    done = set(have.game_date)
    todo = [d for d in dates if d not in done]
    kw = {"get": get} if get else {}
    parts = [have]

    def save():
        path.parent.mkdir(parents=True, exist_ok=True)
        pd.concat(parts, ignore_index=True).to_parquet(path)

    for i, d in enumerate(todo, 1):
        js = fetch_json(f"/score/{d}", sleep=sleep, **kw)
        df = parse_scores(js)
        extra = pd.DataFrame([{"game_id": g["id"], "neutral_site": bool(g.get("neutralSite", False)),
                               "venue": (g.get("venue") or {}).get("default", ""), "venue_tz": g.get("venueTimezone", "")}
                              for g in js.get("games", [])], columns=["game_id", "neutral_site", "venue", "venue_tz"])
        df = df.merge(extra, on="game_id", how="left")
        # regular season = digits 5-6 of the 10-digit id are "02"
        parts.append(df[df.game_id.astype(str).str[4:6] == "02"][COLS])
        if i % 100 == 0:
            save()
        sleep(pause)
    save()
    res = pd.concat(parts, ignore_index=True).drop_duplicates("game_id")
    res["season"] = res.game_id // 1_000_000
    missing = sorted(set(tg[tg.game_date.between(FIRST, LAST)].game_id) - set(res.game_id))  # only dates we fetched
    text = ["# NHL results history", "", f"Fetched {len(todo)} new dates ({len(done)} already saved). {len(res)} games in total.",
            "", "Games per season:", "", "```", res.groupby("season").size().to_string(), "```", "",
            "Games by how they ended (REG = regulation, OT, SO = shootout):", "", "```", res.last_period.value_counts().to_string(), "```", ""]
    text.append(f"FAILED: {len(missing)} team_games games are missing from the results: {missing[:50]}" if missing
                else "Every regular-season game in team_games is in the results.")
    (folder / "report.md").write_text("\n".join(text) + "\n")
    return 1 if missing else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("args", nargs="*")
    sys.exit(run(p.parse_args().out))
