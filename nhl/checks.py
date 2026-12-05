"""Data checks: every data pull must pass these before we trust it.
A BLOCK stops the run and keeps the old files; a WARN is written to the report and the run continues.
"""
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd

from nhl.settings import season_label
from nhl.teams import TEAM_CODES

# Known stretches with no games at all (start, end); gaps that overlap these are not errors.
KNOWN_PAUSES = [
    (date(2012, 6, 12), date(2013, 1, 19)),  # 2012-13 lockout
    (date(2020, 3, 12), date(2020, 8, 1)),   # COVID pause
    (date(2020, 9, 28), date(2021, 1, 13)),  # delayed 2020-21 start
]


@dataclass
class Check:
    name: str
    level: Literal["BLOCK", "WARN", "PASS"]
    detail: str


def min_rows(df: pd.DataFrame, n: int, name: str) -> Check:
    if len(df) < n:
        return Check(name, "BLOCK", f"Only {len(df)} rows, but at least {n} are needed, so the data looks cut short.")
    return Check(name, "PASS", f"{len(df)} rows, at least {n} needed.")


def _gap_is_normal(d1: date, d2: date) -> bool:
    """True if a long gap from d1 to d2 is an expected break, not missing data."""
    if date(d1.year, 4, 15) <= d1 <= date(d1.year, 10, 15) and d2 <= date(d1.year, 10, 20):  # normal summer
        return True
    if d1 >= date(d1.year, 2, 1) and d2 <= date(d1.year, 3, 1) and (d2 - d1).days <= 21:  # Olympic / 4 Nations break
        return True
    return any(d1 < end and d2 > start for start, end in KNOWN_PAUSES)


def no_date_gaps(dates: pd.Series, name: str, max_gap_days: int = 10, season_breaks: bool = True) -> Check:
    days = sorted({d.date() for d in pd.to_datetime(dates)})
    for d1, d2 in zip(days, days[1:]):
        if (d2 - d1).days > max_gap_days and not (season_breaks and _gap_is_normal(d1, d2)):
            return Check(name, "BLOCK", f"No games between {d1} and {d2} ({(d2 - d1).days} days), so some games are probably missing.")
    return Check(name, "PASS", "No unexpected gaps between game dates.")


def teams_present(codes: pd.Series, name: str, season: int) -> Check:
    if season < 2021:
        return Check(name, "PASS", "The all-32-teams check only applies from the 2021 season on.")
    missing = sorted(TEAM_CODES - set(codes))
    if missing:
        return Check(name, "BLOCK", f"These teams are missing: {', '.join(missing)}.")
    return Check(name, "PASS", "All 32 teams are present.")


def not_shrunk(path: Path, last_good_bytes: int | None, name: str, tolerance: float = 0.98) -> Check:
    path = Path(path)
    if not path.exists():
        return Check(name, "BLOCK", f"The file {path} is missing.")
    size = path.stat().st_size
    if last_good_bytes is None:
        return Check(name, "WARN", f"The file is {size} bytes and there is no earlier size to compare against (first run?).")
    if size < last_good_bytes * tolerance:
        return Check(name, "BLOCK", f"The file is {size} bytes, smaller than the last good copy ({last_good_bytes} bytes), so the download may be cut short.")
    return Check(name, "PASS", f"The file is {size} bytes, not smaller than the last good copy.")


def two_rows_per_game(df: pd.DataFrame, name: str) -> Check:
    if df["game_id"].isna().any():
        return Check(name, "BLOCK", f"{int(df['game_id'].isna().sum())} rows have no game id, so we cannot tell which game they belong to.")
    counts = df["game_id"].value_counts()
    bad = sorted(counts[counts != 2].index)
    if bad:
        return Check(name, "BLOCK", f"{len(bad)} games do not have exactly two rows (one per team), for example game ids {', '.join(map(str, bad[:5]))}.")
    return Check(name, "PASS", "Every game has exactly two rows, one per team.")


def one_home_row(df: pd.DataFrame, name: str) -> Check:
    """Each game must have exactly one home row; catches MoneyPuck changing its HOME/AWAY labels."""
    homes = df.groupby("game_id")["is_home"].sum()
    bad = sorted(homes[homes != 1].index)
    if bad:
        detail = (f"{len(bad)} games do not have exactly one home row "
                  f"(both teams marked home: {(homes == 2).sum()}, neither team marked home: {(homes == 0).sum()}).")
        rows = df[df.game_id.isin(bad)]
        if "season" in df:
            per_season = rows.drop_duplicates("game_id").season.value_counts().sort_index()
            detail += " By season: " + ", ".join(f"{season_label(s)}: {n}" for s, n in per_season.items()) + "."
        if "team" in df:
            pairs = rows.groupby("game_id").team.apply("/".join)
            detail += " Examples: " + ", ".join(f"{g} {pairs[g]}" for g in bad[:5]) + "."
        else:
            detail += f" Example game ids: {', '.join(map(str, bad[:5]))}."
        return Check(name, "BLOCK", detail)
    return Check(name, "PASS", "Every game has exactly one home row.")


def goalie_coverage(team_games: pd.DataFrame, goalie_games: pd.DataFrame, name: str) -> Check:
    """WARN (never BLOCK) listing regular-season team-games that have no goalie row. Playoffs are not counted."""
    reg = team_games[~team_games.playoff]
    have = set(zip(goalie_games.game_id, goalie_games.team))
    missing = reg[[(g, t) not in have for g, t in zip(reg.game_id, reg.team)]]
    if missing.empty:
        return Check(name, "PASS", "Every regular-season team-game has a goalie row.")
    per_season = missing.season.value_counts().sort_index()
    detail = (f"{len(missing)} regular-season team-games have no goalie row. By season: "
              + ", ".join(f"{season_label(s)}: {n}" for s, n in per_season.items())
              + ". Examples (game id, team): " + ", ".join(f"{g} {t}" for g, t in zip(missing.game_id[:5], missing.team[:5])) + ".")
    return Check(name, "WARN", detail)


def summarize(checks: list[Check]) -> tuple[bool, str]:
    """Return (any_block, markdown table) for the report."""
    rows = ["| Check | Result | Detail |", "|---|---|---|"]
    rows += [f"| {c.name} | {c.level} | {c.detail} |" for c in checks]
    return any(c.level == "BLOCK" for c in checks), "\n".join(rows)
