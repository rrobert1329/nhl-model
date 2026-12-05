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
from nhl.checks import Check, goalie_coverage, min_rows, no_date_gaps, not_shrunk, one_home_row, summarize, teams_present, two_rows_per_game  # noqa: E402
from nhl.ingest.moneypuck import download, load_goalie_games, load_team_games  # noqa: E402
from nhl.ingest.nhl_api import fetch_json, parse_schedule, parse_scores  # noqa: E402

TEAM_FILE = "all_teams.csv"
FIRST_SEASON = 2008  # the first season in MoneyPuck's files
MIN_ROWS_PER_SEASON = 1400  # 700 games x 2 rows; the shortest completed season (2012-13) had 720 games
HOME_FIXES = "home_fixes.json"  # game id -> home team, looked up once from the NHL schedule (D19)
MAX_HOME_REPAIRS = 300  # 115 were needed (Phoenix home games 2011-14); far more means MoneyPuck changed its format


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


def opening_window(day: date) -> bool:
    """True before Oct 20 of the day's season, when having no games yet this season is normal."""
    return day < date(settings.season_of(day), 10, 20)


def repair_home_flags(team_games: pd.DataFrame, fixes: dict, get) -> tuple[pd.DataFrame, dict, int, int]:
    """Where MoneyPuck does not mark exactly one home team, take the home team from the NHL schedule (D19).
    Lookups are saved in `fixes` so each game is asked about once.
    Returns (team games, fixes, newly repaired games, games repaired from earlier lookups)."""
    homes = team_games.groupby("game_id").is_home.sum()
    bad = homes.index[homes != 1]
    if len(bad) == 0 or len(bad) > MAX_HOME_REPAIRS:
        return team_games, fixes, 0, 0  # nothing to do, or too many: leave it for the one-home-row check to BLOCK
    known_before = set(fixes)
    todo = team_games[team_games.game_id.isin(bad) & ~team_games.game_id.isin(list(fixes))]
    for d in sorted(todo.game_date.unique()):
        scores = parse_scores(fetch_json(f"/score/{d}", get=get))
        fixes |= {int(g): h for g, h in zip(scores.game_id, scores.home) if g in set(todo.game_id)}
    known = team_games.game_id.isin(bad) & team_games.game_id.isin(list(fixes))
    team_games = team_games.copy()
    team_games.loc[known, "is_home"] = team_games.loc[known, "team"] == team_games.loc[known, "game_id"].map(fixes)
    now = team_games[known].groupby("game_id").is_home.sum()
    fixed = now.index[now == 1]  # count only games that now have exactly one home row
    old = sum(g in known_before for g in fixed)
    return team_games, fixes, len(fixed) - old, old


def season_label_check(team_games: pd.DataFrame) -> Check:
    """BLOCK if any row's season does not match the season its game date falls in."""
    bad = team_games[team_games.season != team_games.game_date.map(settings.season_of)]
    if len(bad):
        return Check("Season labels match game dates", "BLOCK", f"{len(bad)} rows have a season that does not match their date, for example game {bad.game_id.iloc[0]}.")
    return Check("Season labels match game dates", "PASS", "Every row's season matches its game date.")


def past_seasons_check(team_games: pd.DataFrame, current: int) -> Check:
    """BLOCK if any season from 2008 up to last season has no rows at all."""
    missing = [settings.season_label(s) for s in range(FIRST_SEASON, current) if s not in set(team_games.season)]
    if missing:
        return Check("Every past season present", "BLOCK", f"No games at all for: {', '.join(missing)}.")
    return Check("Every past season present", "PASS", f"Every season from {settings.season_label(FIRST_SEASON)} to last season has games.")


def goalie_seasons_check(team_games: pd.DataFrame, goalie_games: pd.DataFrame) -> Check:
    """BLOCK if the goalie history lacks a season that the team games have."""
    missing = [settings.season_label(s) for s in sorted(set(team_games.season) - set(goalie_games.season))]
    if missing:
        return Check("Goalie history covers every season", "BLOCK", f"No goalie games for: {', '.join(missing)}.")
    return Check("Goalie history covers every season", "PASS", "Goalie games exist for every season in the team games.")


def this_season_teams_check(this_season: pd.DataFrame, current: int, day: date) -> Check:
    """All 32 teams must have played; only a WARN before Oct 20 (empty season) or in the first 14 days of games."""
    name = "All 32 teams present"
    if this_season.empty:
        level = "WARN" if opening_window(day) else "BLOCK"
        return Check(name, level, "No games this season in the data yet." + (" That is normal before Oct 20." if level == "WARN" else " The season should have started."))
    check = teams_present(this_season.team, name, current)
    if check.level == "BLOCK" and day <= this_season.game_date.min() + timedelta(days=14):
        return Check(name, "WARN", check.detail + " This is only a warning in the first 14 days of the season.")
    return check


def season_checks(team_games: pd.DataFrame, current: int, day: date) -> list[Check]:
    checks = [season_label_check(team_games), past_seasons_check(team_games, current)]
    checks += [min_rows(team_games[team_games.season == s], MIN_ROWS_PER_SEASON, f"Enough rows in {settings.season_label(s)}")
               for s in sorted(team_games.season.unique()) if s < current]
    checks.append(this_season_teams_check(team_games[team_games.season == current], current, day))
    checks.append(two_rows_per_game(team_games, "Two rows per game"))
    checks.append(one_home_row(team_games, "Each game has exactly one home row"))
    checks.append(no_date_gaps(team_games.game_date, "No missing stretches of game dates"))
    return checks


def api_checks(team_games: pd.DataFrame, scores: pd.DataFrame) -> list[Check]:
    missing = scores[~scores.game_id.isin(team_games.game_id)]
    if len(missing):
        return [Check("MoneyPuck up to date", "WARN", f"{len(missing)} game(s) final yesterday are not in MoneyPuck yet, for example {missing.game_id.iloc[0]}.")]
    return [Check("MoneyPuck up to date", "PASS", "Every game final yesterday is in MoneyPuck.")]


def stage_downloads(incoming: Path, day: date, backfill: bool, get, checks: list[Check]) -> dict[str, Path]:
    """Download everything into incoming. Before Oct 20, a 404 on the new season's goalie zip is only a WARN (not published yet)."""
    current, staged = settings.season_of(day), {}
    for name, url in wanted_downloads(current, backfill).items():
        try:
            staged[name] = download(url, incoming / name, get=get)
        except requests.HTTPError as e:
            if not (name == goalie_file(current) and opening_window(day) and e.response is not None and e.response.status_code == 404):
                raise
            checks.append(Check(f"{name} downloaded", "WARN", "MoneyPuck has not published this file yet, so it was skipped."))
    return staged


def check_and_load(day: date, backfill: bool, get, checks: list[Check]) -> dict:
    """Download into RAW/incoming, check, and return everything needed to promote. Changes nothing outside incoming."""
    current = settings.season_of(day)
    incoming = settings.RAW_DIR / "incoming"
    shutil.rmtree(incoming, ignore_errors=True)
    sizes = read_json(settings.RAW_DIR / "sizes.json")
    staged = stage_downloads(incoming, day, backfill, get, checks)
    checks += [not_shrunk(p, sizes.get(name), f"{name} not shrunk") for name, p in staged.items()]

    team_games = load_team_games(staged[TEAM_FILE])
    fixes = {int(g): h for g, h in read_json(settings.RAW_DIR / HOME_FIXES).items()}
    team_games, fixes, new, old = repair_home_flags(team_games, fixes, get)
    if new:
        checks.append(Check("Home/away repaired", "WARN", f"Home/away was repaired from the NHL schedule for {new} new games where MoneyPuck did not mark exactly one home team (D19); {old} known games were repaired from earlier lookups."))
    elif old:
        checks.append(Check("Home/away repaired", "PASS", f"{old} known games were repaired from earlier NHL schedule lookups (D19); no new ones."))
    # Goalie history = every goalie zip we already have, with today's fresh downloads replacing same-named ones.
    zips = {p.name: p for p in settings.RAW_DIR.glob("goalies_*.zip")} | {n: p for n, p in staged.items() if n != TEAM_FILE}
    goalie_games = pd.concat([load_goalie_games(p) for _, p in sorted(zips.items())], ignore_index=True)
    checks += season_checks(team_games, current, day)
    checks.append(goalie_seasons_check(team_games, goalie_games))
    checks.append(goalie_coverage(team_games, goalie_games, "Goalie row for every team-game"))

    yesterday = day - timedelta(days=1)
    api_json = {f"score_{yesterday}.json": fetch_json(f"/score/{yesterday}", get=get), f"schedule_{day}.json": fetch_json(f"/schedule/{day}", get=get)}
    scores = parse_scores(api_json[f"score_{yesterday}.json"])
    schedule = parse_schedule(api_json[f"schedule_{day}.json"])
    schedule = schedule[schedule.game_date == day].reset_index(drop=True)
    checks += api_checks(team_games, scores)

    return dict(staged=staged, sizes=sizes, fixes=fixes, api_json=api_json, team_games=team_games, goalie_games=goalie_games, scores=scores, schedule=schedule)


def promote(loaded: dict) -> pd.DataFrame:
    """Write the clean tables, move held files into RAW, and record the good file sizes last. Returns the full results table."""
    settings.WORK_DIR.mkdir(parents=True, exist_ok=True)
    results_path = settings.WORK_DIR / "results.parquet"
    old = [pd.read_parquet(results_path)] if results_path.exists() else []
    results = pd.concat([*old, loaded["scores"]], ignore_index=True).drop_duplicates("game_id", keep="last")
    results.to_parquet(results_path)
    for key, filename in (("team_games", "team_games"), ("goalie_games", "goalie_games"), ("schedule", "schedule_today")):
        loaded[key].to_parquet(settings.WORK_DIR / f"{filename}.parquet")
    (settings.RAW_DIR / "nhl_api").mkdir(exist_ok=True)
    for name, js in loaded["api_json"].items():
        (settings.RAW_DIR / "nhl_api" / name).write_text(json.dumps(js))
    (settings.RAW_DIR / HOME_FIXES).write_text(json.dumps({str(g): h for g, h in loaded["fixes"].items()}, indent=1))
    for name, path in loaded["staged"].items():
        path.replace(settings.RAW_DIR / name)
        loaded["sizes"][name] = (settings.RAW_DIR / name).stat().st_size
    (settings.RAW_DIR / "sizes.json").write_text(json.dumps(loaded["sizes"], indent=1))  # last: sizes only advance after everything else is saved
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
    checks, loaded, tables, saving = [], None, {}, False
    try:
        loaded = check_and_load(day, backfill, get, checks)
        if not any(c.level == "BLOCK" for c in checks):
            saving = True
            tables = {"results": promote(loaded)}
    except Exception as e:  # any failure is reported as a BLOCK; nothing is promoted
        checks.append(Check("Run completed", "BLOCK", f"The run stopped with an error: {e}"))
    finally:
        shutil.rmtree(settings.RAW_DIR / "incoming", ignore_errors=True)
    blocked, table = summarize(checks)
    if loaded and not blocked:
        tables = {"team_games": loaded["team_games"], "goalie_games": loaded["goalie_games"], **tables}
    verdict = ("BLOCKED while saving: some files may be partly updated" if blocked and saving
               else "BLOCKED: nothing was updated" if blocked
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
