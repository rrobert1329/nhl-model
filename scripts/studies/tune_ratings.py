"""Study: picks the rating settings (fade speed, carry-over, ...) on seasons 2015-2022, then decides which
adjustments (home ice, back-to-back, travel, time zone) stay, by a rule written before any results (D25).
Usage: python -m scripts.studies.tune_ratings --out <folder> [--maxiter 400]
"""
import argparse
import json
import sys
import time
from dataclasses import replace

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from nhl import settings
from nhl.engine.games import build_games, starters_from_shots
from nhl.engine.ratings import DEFAULT_PARAMS_PATH, RatingParams, expected_goals
from nhl.engine.winprob import home_win_prob
from scripts.studies import results_dir

TUNE_FIRST, TUNE_LAST = 2015, 2022      # D21
CHECK_FIRST, CHECK_LAST = 2023, 2024
LOCKED_FROM = 2025
BAR = 0.0005                            # D25 keep rule: both the gain on tuning and the loss on check use this bar
ADJ = ["home", "b2b", "travel", "tz"]
# (setting, how it is kept in range while searching): log = always above 0, logit = between 0 and 1, none = free
SETTINGS = [("half_life_games", "log"), ("carryover", "logit"), ("prior_games", "log"), ("xg_weight", "logit"),
            ("goalie_prior_xga", "log"), ("home_ice", "none"), ("b2b", "none"), ("travel_per_1000mi", "none"),
            ("tz_jump", "none")]


def keep_adjustment(tune_with, tune_without, check_with, check_without, bar=BAR) -> bool:
    """The keep rule: it must lower tuning log loss by at least `bar` AND not raise check log loss by more than `bar`."""
    return round(tune_without - tune_with, 12) >= bar and round(check_with - check_without, 12) <= bar


def refuse_locked(table: pd.DataFrame) -> None:
    """Raise if any row is from the locked season (2025-26) or later. Not an assert: asserts can be switched off."""
    if (table.season >= LOCKED_FROM).any():
        raise ValueError(f"rows from season {LOCKED_FROM} or later are locked (D21) and must never be loaded")


def restrict_seasons(team_games: pd.DataFrame, goalie_games: pd.DataFrame):
    """Drop every row from 2025 on right after loading, then prove none is left."""
    tg, gg = team_games[team_games.season <= CHECK_LAST], goalie_games[goalie_games.season <= CHECK_LAST]
    refuse_locked(tg), refuse_locked(gg)
    return tg, gg


def log_loss(games: pd.DataFrame) -> float:
    """Average miss of the home-win chance: 0 is perfect, 0.693 is a coin flip. Needs home_xg, away_xg, home_win."""
    if games.home_xg.isna().any() or games.away_xg.isna().any() or games.home_win.isna().any():
        raise ValueError("NaN in expected goals or home_win; refusing to drop rows silently")
    y = games.home_win.astype(bool).to_numpy().astype(float)
    p = np.clip(home_win_prob(games.home_xg.to_numpy(), games.away_xg.to_numpy()), 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def score(games, team_games, goalie_games, params, first, last) -> float:
    """Log loss over seasons first..last. Only team/goalie games up to `last` are handed to the engine."""
    g = games[games.season.between(first, last)]
    out = expected_goals(g, team_games[team_games.season <= last], goalie_games[goalie_games.season <= last], params)
    return log_loss(out)


def _to_x(p: RatingParams, names=SETTINGS) -> np.ndarray:
    f = {"log": np.log, "logit": lambda v: np.log(v / (1 - v)), "none": lambda v: v}
    return np.array([f[kind](getattr(p, name)) for name, kind in names], dtype=float)


def _from_x(x, base: RatingParams, names=SETTINGS) -> RatingParams:
    f = {"log": np.exp, "logit": lambda v: 1 / (1 + np.exp(-v)), "none": lambda v: v}
    return replace(base, **{name: float(f[kind](v)) for (name, kind), v in zip(names, x)})


PENALTY = 10.0   # what the search is told when a trial setting gives a broken (NaN/inf) log loss
STEP = {"log": 0.3, "logit": 0.3, "none": 0.02}   # first step per setting in search space, so small ones still move


class _OutOfTime(Exception):
    """Raised from inside the objective when the time budget is used up."""


def _simplex(x0: np.ndarray, names=SETTINGS) -> np.ndarray:
    """Starting shape for Nelder-Mead: the start point plus one point per setting, moved by a sensible step."""
    pts = [x0] + [x0 + np.eye(len(x0))[i] * STEP[kind] for i, (_, kind) in enumerate(names)]
    return np.array(pts)


def optimise(games, team_games, goalie_games, start: RatingParams, maxiter=400, deadline=None, log_path=None,
             progress_every=25, only=None, last=TUNE_LAST):
    """Nelder-Mead on tuning log loss. The objective only ever holds tuning games and history up to `last`
    (default 2022): check seasons are not reachable from inside it. `only` = names of the settings to search
    (default all of SETTINGS); the others stay at `start`. A broken trial scores PENALTY (recorded as such). Stops when
    time.time() passes `deadline`; every trial is appended to `log_path` as it happens.
    Returns (best params, list of every setting tried, stopped_on_budget)."""
    names = SETTINGS if only is None else [s for s in SETTINGS if s[0] in only]
    if only is not None and len(names) != len(set(only)):
        raise ValueError(f"unknown settings in only: {sorted(set(only) - {n for n, _ in SETTINGS})}")
    tune = games[games.season.between(TUNE_FIRST, last)]
    tg, gg = team_games[team_games.season <= last], goalie_games[goalie_games.season <= last]
    search, best = [], {"x": _to_x(start, names), "ll": np.inf}

    def objective(x):
        if search and deadline is not None and time.time() > deadline:  # always try the start point once
            raise _OutOfTime
        p = _from_x(x, start, names)
        try:
            ll = log_loss(expected_goals(tune, tg, gg, p))
        except ValueError:
            ll = np.nan
        if not np.isfinite(ll):
            ll = PENALTY
        row = {**{n: getattr(p, n) for n, _ in SETTINGS}, "tuning_log_loss": ll}
        search.append(row)
        if log_path is not None:
            pd.DataFrame([row]).to_csv(log_path, mode="a", header=len(search) == 1, index=False)
        if len(search) % progress_every == 0:
            print(f"tune_ratings: {len(search)} settings tried, best tuning log loss {min(best['ll'], ll):.5f}",
                  flush=True)
        if ll < best["ll"]:
            best["x"], best["ll"] = np.array(x, dtype=float), ll
        return ll

    x0 = _to_x(start, names)
    try:
        res = minimize(objective, x0, method="Nelder-Mead",
                       options={"maxiter": maxiter, "initial_simplex": _simplex(x0, names)})
        return _from_x(res.x, start, names), search, False
    except _OutOfTime:
        return _from_x(best["x"], start, names), search, True


def load_inputs():
    """Read the saved tables (seasons up to 2024 only) and build the game table."""
    paths = [settings.WORK_DIR / "team_games.parquet", settings.WORK_DIR / "goalie_games.parquet",
             settings.RAW_DIR / "results_history.parquet"] + \
        [settings.RAW_DIR / "shots" / f"shots_slim_{s}.parquet" for s in range(TUNE_FIRST, CHECK_LAST + 1)]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise FileNotFoundError("missing input files: " + ", ".join(missing))
    tg, gg = restrict_seasons(pd.read_parquet(paths[0]), pd.read_parquet(paths[1]))
    shots = pd.concat([pd.read_parquet(p) for p in paths[3:]], ignore_index=True)
    games = build_games(tg, gg, pd.read_parquet(paths[2]), starters_from_shots(shots))
    refuse_locked(games)
    return games, tg, gg


def _words(b: RatingParams, a: RatingParams) -> list:
    """Each setting before -> after, in plain words."""
    return [
        f"- Older games fade by half every {b.half_life_games:.0f} games -> {a.half_life_games:.0f} games.",
        f"- A new season keeps {b.carryover:.0%} of last season's rating (the rest is league average) -> "
        f"{a.carryover:.0%}.",
        f"- A new season's starting rating counts like {b.prior_games:.0f} games -> {a.prior_games:.0f} games.",
        f"- Team strength is {b.xg_weight:.0%} shot quality and {1 - b.xg_weight:.0%} real goals -> "
        f"{a.xg_weight:.0%} and {1 - a.xg_weight:.0%}.",
        f"- A goalie's record is trusted like {b.goalie_prior_xga:.0f} expected goals of doubt -> "
        f"{a.goalie_prior_xga:.0f}.",
        f"- Home ice: home team's scoring x{np.exp(b.home_ice):.3f} -> x{np.exp(a.home_ice):.3f} "
        f"(away x{np.exp(-b.home_ice):.3f} -> x{np.exp(-a.home_ice):.3f}).",
        f"- Back-to-back: own scoring x{np.exp(b.b2b):.3f} -> x{np.exp(a.b2b):.3f}.",
        f"- Travel: own scoring x{np.exp(b.travel_per_1000mi):.3f} -> x{np.exp(a.travel_per_1000mi):.3f} "
        "per 1,000 miles.",
        f"- Crossing 2+ time zones: own scoring x{np.exp(b.tz_jump):.3f} -> x{np.exp(a.tz_jump):.3f}."]


def run(out: str, maxiter: int = 400, budget_min: float = 90.0) -> int:
    folder = results_dir(out)
    t0 = time.time()
    games, tg, gg = load_inputs()
    t_pass = time.time()
    tune_g = games[games.season.between(TUNE_FIRST, TUNE_LAST)]
    start = RatingParams.load(DEFAULT_PARAMS_PATH)
    ll_start = score(games, tg, gg, start, TUNE_FIRST, TUNE_LAST)
    t1 = time.time()
    one_pass = t1 - t_pass
    # stop the search early enough to leave time for the keep/drop and check scoring (about 10 passes)
    deadline = t0 + budget_min * 60 - 10 * one_pass
    log_path = folder / "search.csv"
    log_path.unlink(missing_ok=True)
    best, search, out_of_time = optimise(games, tg, gg, start, maxiter, deadline, log_path)
    search_secs = time.time() - t1
    ll_best = score(games, tg, gg, best, TUNE_FIRST, TUNE_LAST)

    # Check seasons are scored here for the first time, after the settings are fixed.
    check_with = score(games, tg, gg, best, CHECK_FIRST, CHECK_LAST)
    rows = []
    for adj in ADJ:
        off = replace(best, use=best.use - {adj})
        tw = score(games, tg, gg, off, TUNE_FIRST, TUNE_LAST)
        cw = score(games, tg, gg, off, CHECK_FIRST, CHECK_LAST)
        rows.append(dict(adjustment=adj, tune_with=ll_best, tune_without=tw, check_with=check_with, check_without=cw,
                         keep=keep_adjustment(ll_best, tw, check_with, cw)))
    kd = pd.DataFrame(rows)
    final = replace(best, use=frozenset(kd.adjustment[kd.keep]))
    check_final = score(games, tg, gg, final, CHECK_FIRST, CHECK_LAST)

    rate = float(tune_g.home_win.astype(bool).mean())
    base_ll = float(-(rate * np.log(rate) + (1 - rate) * np.log(1 - rate)))
    kd.to_csv(folder / "keep_drop.csv", index=False)
    (folder / "best_params.json").write_text(json.dumps(final.to_dict(), indent=2) + "\n")
    lines = [
        "# Rating tuning (tuning seasons 2015-2022, check seasons 2023-2024)", "",
        "Log loss measures how well win chances match results: 0 is perfect, lower is better.", "",
        f"- Baseline for scale: always predicting the tuning home-win rate ({rate:.1%}) gives {base_ll:.4f}.",
        f"- Tuning log loss: {ll_start:.4f} at the starting settings -> {ll_best:.4f} at the best settings "
        f"({len(search)} settings tried, up to {maxiter} search steps).",
        (f"- The search stopped on the time budget of {budget_min:g} minutes; the best setting found so far is used." if out_of_time
         else "- The search finished by itself, inside the time budget."),
        f"- Check seasons (scored once, after the settings were chosen): {check_with:.4f} with all four "
        f"adjustments; {check_final:.4f} with the adjustments that were kept.", "",
        "## Settings, before -> after", *_words(start, best), "",
        "## Keep or drop each adjustment",
        f"Rule, written before any results (D25): keep an adjustment if switching it off makes tuning log loss "
        f"worse by at least {BAR} AND switching it off does not make check log loss better by more than {BAR}. "
        "Each adjustment is switched off alone, other settings unchanged.", "",
        "| Adjustment | Tuning with | Tuning without | Check with | Check without | Verdict |", "|---|---|---|---|---|---|",
        *[f"| {r.adjustment} | {r.tune_with:.5f} | {r.tune_without:.5f} | {r.check_with:.5f} | "
          f"{r.check_without:.5f} | {'KEEP' if r.keep else 'DROP'} |" for r in kd.itertuples()], "",
        f"Kept: {', '.join(sorted(final.use)) or 'none'}.", "",
        "## Timing",
        f"- One pass of the rating engine over the tuning seasons took {one_pass:.1f} seconds.",
        f"- The whole search took {search_secs:.0f} seconds; the whole study {time.time() - t0:.0f} seconds.", ""]
    (folder / "report.md").write_text("\n".join(lines))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("--maxiter", type=int, default=400)
    p.add_argument("--budget-min", type=float, default=90.0, help="minutes of wall clock before the search stops")
    a = p.parse_args()
    sys.exit(run(a.out, a.maxiter, a.budget_min))
