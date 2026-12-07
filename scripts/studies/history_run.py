"""Study: predicts every regular-season game 2015-2024 (each using only earlier games), simulates it minute by
minute, and writes history_predictions.parquet plus a plain-English realism report.md. Phase 3 grades the file.
Usage: python -m scripts.studies.history_run --out <folder> [--sims 10000] [--seed 20261204]
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

from nhl import settings
from nhl.grade import log_loss
from nhl.engine.games import build_games, starters_from_shots
from nhl.engine.ratings import DEFAULT_PARAMS_PATH, RatingParams, expected_goals
from nhl.engine.simulate import MAX_GOALS, remove_en, simulate
from scripts.studies import results_dir
from scripts.studies.fit_latergame import real_en_games
from scripts.studies.tune_ratings import CHECK_FIRST, CHECK_LAST, TUNE_FIRST, TUNE_LAST, refuse_locked, restrict_seasons

N = MAX_GOALS + 1  # score grid is 11 x 11, index 10 = "10 or more"
SCORE_COLS = [f"p_h{h}_a{a}" for h in range(N) for a in range(N)]


def load_sim() -> dict:
    """The simulator's late-game numbers, from the committed sim.json next to ratings.json."""
    return json.loads((DEFAULT_PARAMS_PATH.parent / "sim.json").read_text())


def model_version() -> str:
    """Which code made the predictions: short git id in GitHub jobs, else 'local'."""
    return os.environ.get("GITHUB_SHA", "")[:7] or "local"


def restrict_inputs(games, tg, gg):
    """Drop every 2025+ row right after loading, then prove none is left (D21)."""
    tg, gg = restrict_seasons(tg, gg)
    games = games[games.season <= CHECK_LAST]
    refuse_locked(games)
    return games, tg, gg


def load_inputs():
    """Read the saved tables and shots; return (games, team_games, goalie_games, slim shots), seasons <= 2024."""
    paths = [settings.WORK_DIR / "team_games.parquet", settings.WORK_DIR / "goalie_games.parquet",
             settings.RAW_DIR / "results_history.parquet"] + \
        [settings.RAW_DIR / "shots" / f"shots_slim_{s}.parquet" for s in range(TUNE_FIRST, CHECK_LAST + 1)]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise FileNotFoundError("missing input files: " + ", ".join(missing))
    tg, gg = restrict_seasons(pd.read_parquet(paths[0]), pd.read_parquet(paths[1]))
    shots = pd.concat([pd.read_parquet(p) for p in paths[3:]], ignore_index=True)
    games = build_games(tg, gg, pd.read_parquet(paths[2]), starters_from_shots(shots))
    games, tg, gg = restrict_inputs(games, tg, gg)
    return games, tg, gg, shots


def predict(games, tg, gg, params, sim, n_sims, seed, chunk=1000, seasons=None, unlock=False) -> pd.DataFrame:
    """One row per game of seasons 2015-2024 (or of `seasons`): expected goals, then simulated chances.
    unlock=True (Phase 3 scoring only, D42) lets 2025+ games through; tg/gg still feed the ratings from 2008 on.
    home_xg / away_xg = the ratings' expected goals per 60, empty-net goals INCLUDED.
    (Totals come from the simulated score grid, not from these.)
    home_xg_sim / away_xg_sim = those minus the empty-net offset (floor 0.5): what the simulator was actually fed,
    because it adds its own empty-net goals (D38)."""
    if unlock and seasons is None:
        raise ValueError("unlock=True needs the seasons to predict")
    if not unlock:
        refuse_locked(games)
    g = games[games.season.isin(seasons) if seasons is not None else games.season.between(TUNE_FIRST, CHECK_LAST)]
    xg = expected_goals(g, tg, gg, params, unlock_locked=unlock).reset_index(drop=True)
    cols = ["game_id", "season", "game_date", "home", "away", "home_xg", "away_xg"]
    out = xg[cols].copy()
    bad = out[out.home_xg.isna() | out.away_xg.isna()]
    if len(bad):
        raise ValueError(f"{len(bad)} games have no expected goals (examples: {list(bad.game_id[:5])})")
    out["home_xg_sim"], out["away_xg_sim"] = remove_en(out.home_xg, sim), remove_en(out.away_xg, sim)
    parts = []
    for i, start in enumerate(range(0, len(out), chunk)):
        s = slice(start, start + chunk)
        r = simulate(out.home_xg_sim[s], out.away_xg_sim[s], sim, n_sims, seed + i)
        parts.append(pd.DataFrame({
            "p_home_win": r.p_home_win, "p_ot": r.p_ot, "p_home_cover_minus_1_5": r.p_home_cover_minus_1_5,
            "p_away_cover_plus_1_5": r.p_away_cover_plus_1_5, "p_en_goal": r.p_en_goal}, index=out.index[s]
        ).join(pd.DataFrame(r.score_probs.reshape(len(r.p_ot), -1).astype(np.float32), columns=SCORE_COLS,
                            index=out.index[s])))
    out = out.join(pd.concat(parts))
    out["model_version"] = model_version()
    return out


def calibration_table(p, y) -> pd.DataFrame:
    """10 equal-sized buckets of games, lowest to highest predicted home-win chance."""
    d = pd.DataFrame({"p": np.asarray(p, float), "y": np.asarray(y, bool).astype(float)}).sort_values("p")
    rows = [dict(low=b.p.min(), high=b.p.max(), games=len(b), avg_predicted=b.p.mean(), actual=b.y.mean())
            for b in (d.iloc[i] for i in np.array_split(np.arange(len(d)), 10))]
    return pd.DataFrame(rows)


def total_goals_table(d: pd.DataFrame):
    """Share of games by final total goals 0..10+: (real, simulated). d needs home_goals, away_goals, score columns."""
    n_nan = int((d.home_goals.isna() | d.away_goals.isna()).sum())
    if n_nan:
        raise ValueError(f"{n_nan} games have no final score (NaN goals); cannot build the total-goals table")
    real = np.bincount(np.minimum(d.home_goals + d.away_goals, MAX_GOALS).astype(int), minlength=N) / len(d)
    grid = d[SCORE_COLS].to_numpy(float).reshape(len(d), N, N).mean(axis=0)
    total = np.minimum(np.add.outer(np.arange(N), np.arange(N)), MAX_GOALS)
    return real, np.bincount(total.ravel(), weights=grid.ravel(), minlength=N)


def _section(title, d, base_rate, sim, en_same, en_any=frozenset()):
    """Report text for one group of seasons. d = predictions merged with real results."""
    y = d.home_win.astype(bool)
    ot_real = d.went_ot.astype(float).mean()
    so_real = (d.last_period == "SO").mean()
    # shootout chance = reaches OT x no goal in the 5 OT minutes (same rule the simulator uses)
    hx, ax = d.home_xg_sim / 60, d.away_xg_sim / 60
    so_sim = float((d.p_ot * np.exp(-5 * (hx + ax) * sim["ot_goal_rate"])).mean())
    real, simt = total_goals_table(d)
    cal = calibration_table(d.p_home_win, y)
    en_real, en_any_real = d.game_id.isin(en_same).mean(), d.game_id.isin(en_any).mean()
    real_total = np.minimum(d.home_goals + d.away_goals, MAX_GOALS).mean()
    L = [f"## {title}", "", f"{len(d):,} games.", "",
         "### Win chance (log loss: lower is better; 0.693 = coin flip)",
         f"- Model: **{log_loss(d.p_home_win, y):.4f}**. Baseline (always the tuning seasons' home-win rate "
         f"{base_rate:.1%}): {log_loss(np.full(len(d), base_rate), y):.4f}.", "",
         "### Calibration (games sorted by predicted home-win chance, 10 equal groups)",
         "| Predicted range | Games | Average predicted | Actual home-win share |", "|---|---|---|---|",
         *[f"| {r.low:.3f} - {r.high:.3f} | {r.games} | {r.avg_predicted:.3f} | {r.actual:.3f} |"
           for r in cal.itertuples()], "",
         "### Total goals in a game (final score, shootout goal included)",
         "| Total goals | Real share | Simulated share |", "|---|---|---|",
         *[f"| {'10+' if k == MAX_GOALS else k} | {real[k]:.1%} | {simt[k]:.1%} |" for k in range(N)], "",
         f"- Average total goals: real {real_total:.3f}, "
         f"simulated {(simt * np.arange(N)).sum():.3f} (10+ counted as 10 on both sides).", "",
         "### Overtime",
         f"- Games reaching overtime: real {ot_real:.1%}, simulated {d.p_ot.mean():.1%}.",
         f"- Games ending in a shootout: real {so_real:.1%}, simulated {so_sim:.1%} (worked out from the overtime "
         "rule: reach OT, then no goal in 5 minutes).", "",
         "### Empty-net goals",
         f"- Games with an empty-net goal, same definition as the simulator (leader up 1-3 scores into an empty net "
         f"in the last 5 minutes of regulation): real {en_real:.1%}, simulated {d.p_en_goal.mean():.1%}.",
         f"- For reference, real games with any empty-net goal (any score, any time): {en_any_real:.1%}.", ""]
    return L


def build_report(pred, games, shots, sim, sims) -> str:
    d = pred.merge(games[["game_id", "home_goals", "away_goals", "home_win", "went_ot", "last_period"]], on="game_id")
    tune = d[d.season <= TUNE_LAST]
    base = float(tune.home_win.astype(bool).mean())
    en_any = set(shots.game_id[shots.is_goal.astype(bool) & shots.shot_on_empty_net.astype(bool)])
    en_same = real_en_games(shots)
    head = ["# History run: predictions 2015-2024", "",
            f"Every regular-season game 2015-16 to 2024-25 was predicted using only earlier games, then simulated "
            f"{sims:,} times minute by minute. No 2025-26 game is in this file. Empty-net offset used: "
            f"{sim['en_offset']:.3f} goals per team per 60 (taken off each side's expected goals first, D38). "
            f"In the file, home_xg / away_xg are the ratings' expected goals (empty-net goals included); "
            f"home_xg_sim / away_xg_sim are what the simulator was fed (minus the offset, floor 0.5 per 60). "
            f"Model version: {model_version()}.", ""]
    return "\n".join(head + _section("Tuning seasons (2015-2022)", tune, base, sim, en_same, en_any)
                     + _section("Check seasons (2023-2024)", d[d.season >= CHECK_FIRST], base, sim, en_same, en_any))


def run(out: str, sims: int = 10_000, seed: int = 20261204) -> int:
    folder = results_dir(out)
    try:
        games, tg, gg, shots = load_inputs()
    except FileNotFoundError as e:
        (folder / "report.md").write_text(f"# History run\n\nFAILED: {e}\n")
        return 1
    sim = load_sim()
    pred = predict(games, tg, gg, RatingParams.load(), sim, sims, seed)
    refuse_locked(pred)
    pred.to_parquet(folder / "history_predictions.parquet", index=False)
    settings.WORK_DIR.mkdir(parents=True, exist_ok=True)
    pred.to_parquet(settings.WORK_DIR / "history_predictions.parquet", index=False)
    (folder / "report.md").write_text(build_report(pred, games, shots, sim, sims))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("--sims", type=int, default=10_000)
    p.add_argument("--seed", type=int, default=20261204)
    p.add_argument("args", nargs="*")
    a = p.parse_args()
    sys.exit(run(a.out, a.sims, a.seed))
