"""The daily data run. Step 1: download MoneyPuck and NHL API data into a holding folder (RAW/incoming).
Step 2: run every check on the held files. Step 3: only if nothing BLOCKs, move them into place and write
the clean tables; either way, write a plain-English report so a cut-short download can never go unnoticed.
Usage: python scripts/update_data.py [--date YYYY-MM-DD] [--backfill]
"""
import argparse
import json
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nhl import settings  # noqa: E402  (paths are read from here at call time so tests can point them elsewhere)
from nhl.checks import Check, min_rows, no_date_gaps, not_shrunk, summarize, teams_present, two_rows_per_game  # noqa: E402
from nhl.ingest.moneypuck import download, load_goalie_games, load_team_games  # noqa: E402
from nhl.ingest.nhl_api import fetch_json, parse_schedule, parse_scores  # noqa: E402

TEAM_FILE = "all_teams.csv"
MIN_ROWS_PER_SEASON = 1400  # 700 games x 2 rows; the shortest completed season (2012-13) had 720 games


def goalie_file(season) -> str:
    return f"goalies_{season}.zip"


def wanted_downloads(current: int, backfill: bool) -> dict[str, str]:
    """File name -> url for everything this run downloads."""
    wanted = {TEAM_FILE: settings.MP_TEAM_GAMES_URL}
    seasons = ["2008_to_2024", *range(2025, current + 1)] if backfill else [current]
    wanted.update({goalie_file(s): settings.MP_GOALIE_GAMES_URL(s) for s in seasons})
    return wanted


def read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def season_checks(team_games: pd.DataFrame, current: int) -> list[Check]:
    checks = [min_rows(team_games[team_games.season == s], MIN_ROWS_PER_SEASON, f"Enough rows in {settings.season_label(s)}")
              for s in sorted(team_games.season.unique()) if s < current]
    this_season = team_games[team_games.season == current]
    if this_season.empty:
        checks.append(Check("All 32 teams present", "WARN", "No games played yet this season, so this check was skipped."))
    else:
        checks.append(teams_present(this_season.team, "All 32 teams present", current))
    checks.append(two_rows_per_game(team_games, "Two rows per game"))
    checks.append(no_date_gaps(team_games.game_date, "No missing stretches of game dates"))
    return checks


def api_checks(team_games: pd.DataFrame, scores: pd.DataFrame, schedule: pd.DataFrame, current: int) -> list[Check]:
    missing = scores[~scores.game_id.isin(team_games.game_id)]
    stale = (Check("MoneyPuck up to date", "WARN", f"{len(missing)} game(s) final yesterday are not in MoneyPuck yet, for example {missing.game_id.iloc[0]}.")
             if len(missing) else Check("MoneyPuck up to date", "PASS", "Every game final yesterday is in MoneyPuck."))
    seen = set(team_games[team_games.season == current].team)
    absent = sorted((set(schedule.home) | set(schedule.away)) - seen)
    # On opening day nobody has played yet, so an empty season is expected and only a warning.
    level = "WARN" if team_games[team_games.season == current].empty else "BLOCK"
    if absent:
        return [stale, Check("Today's teams have games", level, f"These teams play today but have no games this season: {', '.join(absent)}.")]
    return [stale, Check("Today's teams have games", "PASS", "Every team playing today has games this season.")]


def check_and_load(day: date, backfill: bool, get, checks: list[Check]) -> dict:
    """Download into RAW/incoming, check, and return everything needed to promote. Changes nothing outside incoming."""
    current = settings.season_of(day)
    incoming = settings.RAW_DIR / "incoming"
    shutil.rmtree(incoming, ignore_errors=True)
    sizes = read_json(settings.RAW_DIR / "sizes.json")
    staged = {name: download(url, incoming / name, get=get) for name, url in wanted_downloads(current, backfill).items()}
    checks += [not_shrunk(p, sizes.get(name), f"{name} not shrunk") for name, p in staged.items()]

    team_games = load_team_games(staged[TEAM_FILE])
    # Goalie history = every goalie zip we already have, with today's fresh downloads replacing same-named ones.
    zips = {p.name: p for p in settings.RAW_DIR.glob("goalies_*.zip")} | {n: p for n, p in staged.items() if n != TEAM_FILE}
    goalie_games = pd.concat([load_goalie_games(p) for _, p in sorted(zips.items())], ignore_index=True)
    checks += season_checks(team_games, current)

    yesterday = day - timedelta(days=1)
    api_json = {f"score_{yesterday}.json": fetch_json(f"/score/{yesterday}", get=get), f"schedule_{day}.json": fetch_json(f"/schedule/{day}", get=get)}
    scores = parse_scores(api_json[f"score_{yesterday}.json"])
    schedule = parse_schedule(api_json[f"schedule_{day}.json"])
    schedule = schedule[schedule.game_date == day].reset_index(drop=True)
    checks += api_checks(team_games, scores, schedule, current)

    return dict(staged=staged, sizes=sizes, api_json=api_json, team_games=team_games, goalie_games=goalie_games, scores=scores, schedule=schedule)


def promote(loaded: dict) -> pd.DataFrame:
    """Move held files into RAW, write the clean tables, remember the good file sizes. Returns the full results table."""
    for name, path in loaded["staged"].items():
        path.replace(settings.RAW_DIR / name)
        loaded["sizes"][name] = (settings.RAW_DIR / name).stat().st_size
    (settings.RAW_DIR / "sizes.json").write_text(json.dumps(loaded["sizes"], indent=1))
    (settings.RAW_DIR / "nhl_api").mkdir(exist_ok=True)
    for name, js in loaded["api_json"].items():
        (settings.RAW_DIR / "nhl_api" / name).write_text(json.dumps(js))
    settings.WORK_DIR.mkdir(parents=True, exist_ok=True)
    results_path = settings.WORK_DIR / "results.parquet"
    old = [pd.read_parquet(results_path)] if results_path.exists() else []
    results = pd.concat([*old, loaded["scores"]], ignore_index=True).drop_duplicates("game_id", keep="last")
    results.to_parquet(results_path)
    for key, filename in (("team_games", "team_games"), ("goalie_games", "goalie_games"), ("schedule", "schedule_today")):
        loaded[key].to_parquet(settings.WORK_DIR / f"{filename}.parquet")
    return results


def newest(df: pd.DataFrame) -> str:
    return str(df.game_date.max()) if len(df) else "none"


def write_report(day: date, table: str, verdict: str, tables: dict[str, pd.DataFrame]) -> None:
    lines = [f"# NHL data run for {day}", "", f"**{verdict}**", "", table, "", "## Row counts and newest game date", "",
             "| Table | Rows | Newest game date |", "|---|---|---|"]
    lines += [f"| {name} | {len(df)} | {newest(df)} |" for name, df in tables.items()]
    settings.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (settings.REPORT_DIR / f"data_{day}.md").write_text("\n".join(lines) + "\n")


def run(day: date, backfill: bool = False, get=requests.get) -> int:
    """Do the whole daily run. Returns 0 for PASS or WARN, 1 for BLOCK. Always writes the report."""
    checks, loaded, tables = [], None, {}
    try:
        loaded = check_and_load(day, backfill, get, checks)
        if not any(c.level == "BLOCK" for c in checks):
            tables = {"results": promote(loaded)}
    except Exception as e:  # any failure is reported as a BLOCK; nothing is promoted
        checks.append(Check("Run completed", "BLOCK", f"The run stopped with an error: {e}"))
    finally:
        shutil.rmtree(settings.RAW_DIR / "incoming", ignore_errors=True)
    blocked, table = summarize(checks)
    if loaded and not blocked:
        tables = {"team_games": loaded["team_games"], "goalie_games": loaded["goalie_games"], **tables}
    verdict = ("BLOCKED: nothing was updated" if blocked
               else "Data OK with warnings" if any(c.level == "WARN" for c in checks) else "Data OK")
    write_report(day, table, verdict, tables)
    return 1 if blocked else 0


def main() -> None:
    p = argparse.ArgumentParser(description="Download, check and save the day's NHL data.")
    p.add_argument("--date", type=date.fromisoformat, default=datetime.now(ZoneInfo("America/Chicago")).date())
    p.add_argument("--backfill", action="store_true", help="also download all past goalie seasons")
    args = p.parse_args()
    sys.exit(run(args.date, args.backfill))


if __name__ == "__main__":
    main()
