"""MoneyPuck ingest: downloads the team and goalie game-by-game files safely, and loads them as clean tables.
A download is only kept if every byte arrived; a cut-short file never replaces the good one.
"""
import zipfile
from pathlib import Path

import pandas as pd
import requests

from nhl.teams import normalize_column

# Columns the team file must have. If MoneyPuck renames one, loading stops and names it.
TEAM_REQUIRED: tuple[str, ...] = (
    "gameId", "season", "gameDate", "playerTeam", "opposingTeam", "home_or_away", "situation",
    "goalsFor", "goalsAgainst", "xGoalsFor", "xGoalsAgainst",
    "scoreVenueAdjustedxGoalsFor", "scoreVenueAdjustedxGoalsAgainst", "iceTime", "playoffGame",
)
GOALIE_REQUIRED: tuple[str, ...] = (
    "playerId", "name", "gameId", "season", "gameDate", "playerTeam", "situation", "icetime", "xGoals", "goals",
)


def download(url: str, dest: Path, timeout=300, get=requests.get) -> Path:
    """Download url to dest. Writes to a .part file first and renames only if all bytes arrived."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        # Ask for uncompressed bytes so the size check below is simple.
        with get(url, stream=True, timeout=timeout, headers={"Accept-Encoding": "identity"}) as r:
            r.raise_for_status()
            written = 0
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    written += len(chunk)
            expected = r.headers.get("Content-Length")
            # If the server compressed anyway, written bytes are decoded; count bytes read off the wire instead.
            got = r.raw.tell() if r.headers.get("Content-Encoding") else written
            if expected is not None and int(expected) != got:
                raise IOError(f"Short download from {url}: got {got} bytes, expected {expected}")
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return dest


def _require(df: pd.DataFrame, required: tuple[str, ...], path) -> None:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"{path}: missing required column(s): {', '.join(missing)}")


def _dates(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.astype(str), format="%Y%m%d").dt.date


def load_team_games(path: Path) -> pd.DataFrame:
    """One row per team per game (situation 'all' only), with plain column names and NHL team codes."""
    df = pd.read_csv(path)
    _require(df, TEAM_REQUIRED, path)
    df = df[df.situation == "all"]
    return pd.DataFrame({
        "game_id": df.gameId, "season": df.season, "game_date": _dates(df.gameDate),
        "team": normalize_column(df.playerTeam), "opponent": normalize_column(df.opposingTeam),
        "is_home": df.home_or_away == "HOME",
        "goals_for": df.goalsFor, "goals_against": df.goalsAgainst,
        "xg_for": df.xGoalsFor, "xg_against": df.xGoalsAgainst,
        "sva_xg_for": df.scoreVenueAdjustedxGoalsFor, "sva_xg_against": df.scoreVenueAdjustedxGoalsAgainst,
        "ice_time_s": df.iceTime, "playoff": df.playoffGame == 1,
    }).reset_index(drop=True)


def load_goalie_games(path: Path) -> pd.DataFrame:
    """One row per goalie per game (situation 'all' only). Accepts a .csv or a .zip of CSVs."""
    path = Path(path)
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            parts = [pd.read_csv(z.open(n)) for n in z.namelist() if n.endswith(".csv")]
        df = pd.concat(parts, ignore_index=True)
    else:
        df = pd.read_csv(path)
    _require(df, GOALIE_REQUIRED, path)
    df = df[df.situation == "all"]
    return pd.DataFrame({
        "game_id": df.gameId, "season": df.season, "game_date": _dates(df.gameDate),
        "team": normalize_column(df.playerTeam), "goalie_id": df.playerId, "goalie_name": df["name"],
        "ice_time_s": df.icetime, "xg_against": df.xGoals, "goals_against": df.goals,
    }).reset_index(drop=True)
