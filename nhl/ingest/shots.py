"""MoneyPuck shot-by-shot files: shrinks each season's big zip to a slim table (regular season only).
Also checks that the shot goals add up to the goals in team_games, so a bad file is caught early.
"""
import zipfile
from pathlib import Path

import pandas as pd

from nhl.teams import normalize_column

SHOT_COLS = ["game_id", "season", "isPlayoffGame", "period", "time", "homeTeamCode", "awayTeamCode", "teamCode",
             "isHomeTeam", "goal", "shotOnEmptyNet", "homeEmptyNet", "awayEmptyNet", "homeTeamGoals",
             "awayTeamGoals", "goalieIdForShot", "homeTeamWon"]
SLIM_COLS = ["game_id", "season", "period", "game_seconds", "team", "is_home", "is_goal", "shot_on_empty_net",
             "home_empty_net", "away_empty_net", "home_goals_before", "away_goals_before", "goalie_id",
             "home", "away", "home_won"]


def slim_shots(zip_path: Path) -> pd.DataFrame:
    """Read the needed columns of one season's shot zip; keep regular-season rows; use plain names.
    game_id becomes the same 10-digit id as team_games (season x 1,000,000 + MoneyPuck's 5-digit id)."""
    with zipfile.ZipFile(zip_path) as z:
        name = next(n for n in z.namelist() if n.endswith(".csv"))
        df = pd.read_csv(z.open(name), usecols=SHOT_COLS)
    df = df[df.isPlayoffGame != 1]
    return pd.DataFrame({
        "game_id": df.season * 1_000_000 + df.game_id, "season": df.season, "period": df.period,
        "game_seconds": df.time, "team": normalize_column(df.teamCode), "is_home": df.isHomeTeam == 1,
        "is_goal": df.goal == 1, "shot_on_empty_net": df.shotOnEmptyNet == 1,
        "home_empty_net": df.homeEmptyNet == 1, "away_empty_net": df.awayEmptyNet == 1,
        "home_goals_before": df.homeTeamGoals, "away_goals_before": df.awayTeamGoals,
        "goalie_id": df.goalieIdForShot.astype("Int64"),
        "home": normalize_column(df.homeTeamCode), "away": normalize_column(df.awayTeamCode),
        "home_won": df.homeTeamWon == 1,
    }).reset_index(drop=True)[SLIM_COLS]


def check_goal_counts(slim: pd.DataFrame, team_games: pd.DataFrame, season: int, max_bad: float = 0.01) -> str:
    """Compare each team's goals per game (periods 1-4, so no shootout) with team_games.
    Raises ValueError naming the season and up to 5 example games if more than max_bad of games disagree."""
    tg = team_games[(team_games.season == season) & ~team_games.playoff][["game_id", "team", "goals_for"]]
    shots = (slim[slim.is_goal & (slim.period <= 4)].groupby(["game_id", "team"]).size().rename("shot_goals").reset_index())
    m = tg.merge(shots, on=["game_id", "team"], how="left").fillna({"shot_goals": 0})
    bad = m[m.shot_goals != m.goals_for]
    bad_games = bad.game_id.unique()
    share = len(bad_games) / max(m.game_id.nunique(), 1)
    msg = f"{len(bad_games)} of {m.game_id.nunique()} games disagree ({share:.2%})"
    if share > max_bad:
        ex = "; ".join(f"game {r.game_id} {r.team}: shots {int(r.shot_goals)} vs team_games {int(r.goals_for)}"
                       for r in bad.drop_duplicates("game_id").head(5).itertuples())
        raise ValueError(f"Season {season}: {msg}. Examples: {ex}")
    return msg
