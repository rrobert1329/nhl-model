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


def check_goal_counts(slim: pd.DataFrame, team_games: pd.DataFrame, season: int, max_bad: float = 0.03) -> str:
    """Compare each team's goals per game with team_games. MoneyPuck may or may not count the shootout-deciding
    goal (a period-5 shot), so a game agrees if the shot goals match with periods 1-4 or with all periods.
    Raises ValueError naming the season and up to 5 example games if more than max_bad of games disagree."""
    tg = team_games[(team_games.season == season) & ~team_games.playoff][["game_id", "team", "goals_for"]]
    goals = slim[slim.is_goal]

    def per_team(g):
        return g.groupby(["game_id", "team"]).size()

    # A game agrees if every team matches with periods 1-4, or every team matches with all periods.
    m = tg.copy()
    m["reg"] = per_team(goals[goals.period <= 4]).reindex(pd.MultiIndex.from_frame(m[["game_id", "team"]])).fillna(0).to_numpy()
    m["all"] = per_team(goals).reindex(pd.MultiIndex.from_frame(m[["game_id", "team"]])).fillna(0).to_numpy()
    m["reg_ok"], m["all_ok"] = m.reg == m.goals_for, m["all"] == m.goals_for
    g = m.groupby("game_id")[["reg_ok", "all_ok"]].all()
    bad_games = g.index[~(g.reg_ok | g.all_ok)]
    bad = m[m.game_id.isin(bad_games)].copy()
    bad["off_by"] = bad[["reg", "all"]].sub(bad.goals_for, axis=0).abs().min(axis=1)
    worst = bad.sort_values("off_by", ascending=False).head(5)  # a single badly wrong game stays visible
    ex = "; ".join(f"game {r.game_id} {r.team}: shots {int(r.reg)} (all periods {int(r.all)}) vs team_games {int(r.goals_for)}"
                   for r in worst.itertuples())
    share = len(bad_games) / max(m.game_id.nunique(), 1)
    msg = f"{len(bad_games)} of {m.game_id.nunique()} games disagree ({share:.2%}). Largest differences: {ex or 'none'}"
    if share > max_bad:
        raise ValueError(f"Season {season}: {msg}")
    return msg
