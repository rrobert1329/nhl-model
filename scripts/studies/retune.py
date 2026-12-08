"""Study: the one retune (D43 and its amendment). Tries three pieces in order, each kept or dropped by the D25 rule:
(a) overtime edge k, (b) carryover + prior games, (c) early/late final shrink fitted on nested predictions.
Writes ratings_proposed.json, sim_proposed.json and report.md to --out. Never writes nhl/params/. Seasons <= 2024 only.
Usage: python -m scripts.studies.retune --out <folder> [--budget-min 300] [--nested-min 20] [--grid-start 0.9,50]
"""
import argparse
import json
import sys
import time
import traceback
from dataclasses import replace

import numpy as np
import pandas as pd

from nhl.engine.calibrate import fit_shrink, shrink
from nhl.engine.ratings import RatingParams
from nhl.grade import log_loss
from scripts.studies import history_run as hr
from scripts.studies import results_dir
from scripts.studies.retune_diagnostics import month_group
from scripts.studies.tune_ratings import (CHECK_FIRST, CHECK_LAST, TUNE_FIRST, TUNE_LAST, keep_adjustment, load_inputs,
                                          optimise, refuse_locked, score)

KS = [0.0, 0.25, 0.5, 0.75, 1.0]            # D43 piece (a); 1.0 = today's model
B_SETTINGS = ("carryover", "prior_games")    # D43 piece (b)
B_FIRST_START = (0.7, 50.0)
NESTED = range(2018, TUNE_LAST + 1)          # D43: each of 2018-19..2022-23 predicted with settings tuned before it
TUNE, CHECK = range(TUNE_FIRST, TUNE_LAST + 1), range(CHECK_FIRST, CHECK_LAST + 1)


def sim_frame(games, tg, gg, params, sim, seasons, n_sims, seed) -> pd.DataFrame:
    """Simulated home-win chance for every game of `seasons` (history_run's code path, walk-forward), plus the result."""
    pred = hr.predict(games, tg, gg, params, sim, n_sims, seed, seasons=list(seasons))
    d = pred[["game_id", "season", "game_date", "p_home_win"]].merge(games[["game_id", "home_win"]], on="game_id")
    if len(d) != len(pred):
        raise ValueError(f"{len(pred) - len(d)} predicted games have no result")
    return d


def sim_ll(games, tg, gg, params, sim, seasons, n_sims, seed) -> float:
    d = sim_frame(games, tg, gg, params, sim, seasons, n_sims, seed)
    return log_loss(d.p_home_win, d.home_win)


def piece_a(games, tg, gg, params, sim, n_sims, seed) -> dict:
    """Overtime edge: simulated log loss for each k (same seed every time, so the k's are compared on the same
    random draws). Best k is picked on tuning alone, then kept only if it beats k = 1 by the D25 rule."""
    rows = [dict(k=k, tune=sim_ll(games, tg, gg, params, {**sim, "ot_edge": k}, TUNE, n_sims, seed),
                 check=sim_ll(games, tg, gg, params, {**sim, "ot_edge": k}, CHECK, n_sims, seed)) for k in KS]
    t = pd.DataFrame(rows)
    best, base = t.loc[t.tune.idxmin()], t[t.k == 1.0].iloc[0]
    kept = bool(keep_adjustment(best.tune, base.tune, best.check, base.check))
    return dict(table=t, best_k=float(best.k), kept=kept, k=float(best.k) if kept else 1.0)


def piece_b(games, tg, gg, params, grid_start, maxiter, deadline, folder) -> dict:
    """Carryover and prior games re-picked together (other settings fixed) from two starts by the D40 search on
    analytic tuning log loss; the better result is kept only if it beats today's pair by the D25 rule."""
    starts, runs = [B_FIRST_START, tuple(grid_start)], []
    for i, (c, p) in enumerate(starts):
        dl = None if deadline is None else time.time() + (deadline - time.time()) / (len(starts) - i)
        log = folder / f"search_b_start{i + 1}.csv"
        log.unlink(missing_ok=True)
        best, search, out_of_time = optimise(games, tg, gg, replace(params, carryover=c, prior_games=p),
                                             maxiter=maxiter, deadline=dl, log_path=log, only=B_SETTINGS)
        runs.append(dict(start=(c, p), params=best, tune=score(games, tg, gg, best, TUNE_FIRST, TUNE_LAST),
                         tried=len(search), out_of_time=out_of_time))
    win = min(runs, key=lambda r: r["tune"])
    # check seasons are scored only now, after the winner is fixed
    tune_now = score(games, tg, gg, params, TUNE_FIRST, TUNE_LAST)
    check_now = score(games, tg, gg, params, CHECK_FIRST, CHECK_LAST)
    check_new = score(games, tg, gg, win["params"], CHECK_FIRST, CHECK_LAST)
    kept = bool(keep_adjustment(win["tune"], tune_now, check_new, check_now))
    return dict(runs=runs, win=win, tune_now=tune_now, check_now=check_now, check_new=check_new, kept=kept,
                params=win["params"] if kept else params)


def nested_predictions(games, tg, gg, params, sim, n_sims, seed, maxiter, nested_min, deadline, folder):
    """For each S in 2018..2022: tune all D40 settings on 2015..S-1 (only rows of seasons <= S-1 are handed in),
    then predict S walk-forward with those settings (history up to S; ratings use only earlier dates)."""
    parts, info = [], []
    for S in NESTED:
        dl = time.time() + nested_min * 60
        dl = dl if deadline is None else min(dl, deadline)
        log = folder / f"search_nested_{S}.csv"
        log.unlink(missing_ok=True)
        before = [x[x.season <= S - 1] for x in (games, tg, gg)]
        best, search, out_of_time = optimise(*before, params, maxiter=maxiter, deadline=dl, log_path=log, last=S - 1)
        parts.append(sim_frame(games, tg[tg.season <= S], gg[gg.season <= S], best, sim, [S], n_sims, seed))
        info.append(dict(season=S, tried=len(search), out_of_time=out_of_time))
    return pd.concat(parts, ignore_index=True), info


def _s_per_game(d, s_early, s_late):
    return np.where((month_group(d.game_date) == "Oct-Nov").to_numpy(), s_early, s_late)


def piece_c(nested, check, home_rate) -> dict:
    """Two shrink values (Oct-Nov, Dec-Apr) fitted on the nested predictions; kept (both together) by the D25 rule:
    nested tuning log loss with vs without, check seasons with vs without."""
    early = (month_group(nested.game_date) == "Oct-Nov").to_numpy()
    p, y = nested.p_home_win.to_numpy(float), nested.home_win.to_numpy(bool)
    s_early, s_late = fit_shrink(p[early], y[early], home_rate), fit_shrink(p[~early], y[~early], home_rate)
    tw = log_loss(shrink(p, _s_per_game(nested, s_early, s_late), home_rate), y)
    two = log_loss(p, y)
    cw = log_loss(shrink(check.p_home_win.to_numpy(float), _s_per_game(check, s_early, s_late), home_rate),
                  check.home_win)
    cwo = log_loss(check.p_home_win, check.home_win)
    return dict(s_early=s_early, s_late=s_late, home_rate=home_rate, tune_with=tw, tune_without=two, check_with=cw,
                check_without=cwo, kept=bool(keep_adjustment(tw, two, cw, cwo)), n_early=int(early.sum()),
                n_late=int((~early).sum()))


def _v(kept):
    return "**KEPT**" if kept else "**DROPPED**"


def build_report(a, b, nest_info, c, start, final, n_sims, seed, minutes) -> str:
    bw = b["win"]
    return "\n".join([
        "# The one retune (D43)", "",
        "Log loss measures how well win chances match results: 0 is perfect, 0.693 is a coin flip, lower is better.",
        f"Tuning seasons are 2015-16 to 2022-23, check seasons 2023-24 and 2024-25. No 2025-26 or later game was "
        f"loaded. Each piece is kept only if it lowers tuning log loss by at least 0.0005 AND does not make the check "
        f"seasons worse by more than 0.0005 (the D25 rule, written before any number was run).", "",
        "## Piece (a): overtime edge", "",
        "In overtime, each team's scoring rate is pulled toward the pair's average by k (k = 1 is today's model, "
        f"k = 0 makes overtime a coin flip). Simulated log loss, {n_sims:,} simulations per game, the same random "
        f"seed ({seed}) for every k so they are compared on the same draws. The best k is picked on tuning only.", "",
        "| k | Tuning | Check |", "|---|---|---|",
        *[f"| {r.k:g} | {r.tune:.5f} | {r.check:.5f} |" for r in a["table"].itertuples()], "",
        f"Best k on tuning: {a['best_k']:g}. Verdict against k = 1: {_v(a['kept'])}. Overtime edge used: {a['k']:g}.",
        "",
        "## Piece (b): carryover and prior games", "",
        "Carryover = share of last season's rating a team keeps at the start of a new season. Prior games = how many "
        "games that starting rating counts as. Both re-picked together by the same search as D40, other settings "
        "unchanged, from two starting points. Analytic log loss (no simulation).", "",
        "| Start (carryover, prior) | Found (carryover, prior) | Tuning | Settings tried | Stopped on time |",
        "|---|---|---|---|---|",
        *[f"| {r['start'][0]:g}, {r['start'][1]:g} | {r['params'].carryover:.4f}, {r['params'].prior_games:.1f} | "
          f"{r['tune']:.5f} | {r['tried']} | {'yes' if r['out_of_time'] else 'no'} |" for r in b["runs"]], "",
        f"- Today ({start.carryover:.4f}, {start.prior_games:.1f}): tuning {b['tune_now']:.5f}, check "
        f"{b['check_now']:.5f}.",
        f"- Best found ({bw['params'].carryover:.4f}, {bw['params'].prior_games:.1f}): tuning {bw['tune']:.5f}, "
        f"check {b['check_new']:.5f}.",
        f"- Verdict: {_v(b['kept'])}. Used: carryover {final.carryover:.4f}, prior games {final.prior_games:.1f}.", "",
        "## Piece (c): early/late final shrink", "",
        "The shrink pulls each final win chance toward the home-win rate of the tuning seasons "
        f"({c['home_rate']:.1%}): s below 1 = less confident, above 1 = more. Two values: one for October-November "
        "games, one for December-April. They are fitted on **nested** predictions: each season 2018-19 to 2022-23 "
        "predicted with all settings re-tuned only on the seasons before it (starting from the values kept above), "
        f"then simulated with the kept overtime edge ({n_sims:,} simulations).", "",
        "| Nested season | Settings tried | Stopped on time |", "|---|---|---|",
        *[f"| {r['season']} | {r['tried']} | {'yes' if r['out_of_time'] else 'no'} |" for r in nest_info], "",
        f"- Fitted: s_early {c['s_early']:.3f} ({c['n_early']:,} games), s_late {c['s_late']:.3f} "
        f"({c['n_late']:,} games).",
        f"- Nested tuning log loss: {c['tune_without']:.5f} without shrink, {c['tune_with']:.5f} with.",
        f"- Check seasons (kept pieces a and b, simulated): {c['check_without']:.5f} without, {c['check_with']:.5f} "
        "with.",
        f"- Verdict: {_v(c['kept'])}.", "",
        "## Result", "",
        f"- Overtime edge: {a['k']:g} ({'kept' if a['kept'] else 'dropped, today'}).",
        f"- Carryover {final.carryover:.4f}, prior games {final.prior_games:.1f} "
        f"({'kept' if b['kept'] else 'dropped, today'}).",
        f"- Shrink: {'s_early %.3f, s_late %.3f' % (c['s_early'], c['s_late']) if c['kept'] else 'none (dropped)'}.",
        "- Proposals written to ratings_proposed.json and sim_proposed.json in this folder. The repo's own settings "
        "were not changed.", "", f"Whole study: {minutes:.0f} minutes.", ""])


def run(out, budget_min=300.0, nested_min=20.0, b_min=60.0, grid_start=(0.9, 50.0), maxiter=400, sims=2000,
        seed=20261204) -> int:
    folder = results_dir(out)
    t0 = time.time()
    deadline = t0 + budget_min * 60
    try:
        games, tg, gg = load_inputs()
        for table in (games, tg, gg):
            refuse_locked(table)
        start, sim = RatingParams.load(), hr.load_sim()
        a = piece_a(games, tg, gg, start, sim, sims, seed)
        sim_k = {**sim, "ot_edge": a["k"]}
        # leave the nested runs their full time; piece (b) gets at most b_min
        b_deadline = min(time.time() + b_min * 60, deadline - len(NESTED) * nested_min * 60)
        b = piece_b(games, tg, gg, start, grid_start, maxiter, b_deadline, folder)
        final = b["params"]
        nested, nest_info = nested_predictions(games, tg, gg, final, sim_k, sims, seed, maxiter, nested_min,
                                               deadline, folder)
        check = sim_frame(games, tg, gg, final, sim_k, CHECK, sims, seed)
        home_rate = float(games[games.season.between(TUNE_FIRST, TUNE_LAST)].home_win.astype(bool).mean())
        c = piece_c(nested, check, home_rate)
        sim_out = dict(sim_k)
        if c["kept"]:
            sim_out["shrink"] = {"s_early": c["s_early"], "s_late": c["s_late"], "home_rate": home_rate}
        report = build_report(a, b, nest_info, c, start, final, sims, seed, (time.time() - t0) / 60)
    except Exception as e:  # say so in the report, exit 1, write no proposals
        traceback.print_exc()
        (folder / "report.md").write_text(f"# The one retune (D43)\n\nFAILED: {type(e).__name__}: {e}\n")
        return 1
    a["table"].to_csv(folder / "piece_a.csv", index=False)
    nested.to_parquet(folder / "nested_predictions.parquet", index=False)
    (folder / "ratings_proposed.json").write_text(json.dumps(final.to_dict(), indent=2) + "\n")
    (folder / "sim_proposed.json").write_text(json.dumps(sim_out, indent=2) + "\n")
    (folder / "report.md").write_text(report)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("--budget-min", type=float, default=300.0, help="total minutes of wall clock")
    p.add_argument("--nested-min", type=float, default=20.0, help="minutes of search per nested season")
    p.add_argument("--b-min", type=float, default=60.0, help="minutes of search for piece (b), both starts")
    p.add_argument("--grid-start", default="0.9,50", help="second start for piece (b): carryover,prior_games")
    p.add_argument("--maxiter", type=int, default=400)
    p.add_argument("--sims", type=int, default=2000)
    p.add_argument("--seed", type=int, default=20261204)
    x = p.parse_args()
    sys.exit(run(x.out, x.budget_min, x.nested_min, x.b_min, tuple(float(v) for v in x.grid_start.split(",")),
                 x.maxiter, x.sims, x.seed))
