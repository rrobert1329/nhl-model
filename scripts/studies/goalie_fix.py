"""Study D57: does a better idea of how good each goalie is improve the live score model? Tries every setting of the
goalie switches on 2015-2022, refits the four score.json numbers that sit after the ratings, and judges the whole piece once
on the written rule with 2023-2024 as the check. It never loads 2025-26.
Usage: python -m scripts.studies.goalie_fix --out <folder>
"""
import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from functools import partial
from itertools import product

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from nhl.engine.ratings import RatingParams, goalie_factor, goalie_sums
from scripts.studies import history_run as hr
from scripts.studies import results_dir
from scripts.studies.score_model import keep, lattice, load_model, measure, prepare, score_loss, tables
from scripts.studies.tune_ratings import CHECK_LAST, TUNE_FIRST, TUNE_LAST

CARRY = (1.0, 0.75, 0.5, 0.3, 0.15, 0.0)      # every grid is fixed in D57; None = today's value
PRIOR = (60.0, None, 140.0, 200.0, 300.0)
NEW = (0.0, -0.02, -0.04, -0.06, -0.08)
MEMORY = (None, 65.0, 130.0, 260.0)
AFTER = ("total_level", "total_keep", "gap_early", "gap_late")   # score.json numbers refitted after the goalies
SETTINGS = ("goalie_carry", "goalie_prior_xga", "goalie_new", "goalie_half_life")


def with_goalies(d, sums, new, old):
    """The same games with another idea of the goalies: swap the old goalie factors in the expected goals for new ones."""
    s_new, s_old = sums
    f = lambda s: goalie_factor(s_new[s], new) / goalie_factor(s_old[s], old)
    return d.assign(home_xg=d.home_xg * f("away"), away_xg=d.away_xg * f("home"))


def grid_part(d, regular, base, s_old, sim, sp, carry_memory) -> list:
    """Tuning score log loss for every prior and newcomer level at one summer pull and memory."""
    c, h = carry_memory
    p = replace(base, goalie_carry=c, goalie_half_life=h or 0.0)
    s_new, table, rows = goalie_sums(d, regular, p), lattice(sim), []
    for k, m in product(PRIOR, NEW):
        q = replace(p, goalie_prior_xga=k or base.goalie_prior_xga, goalie_new=m)
        x = with_goalies(d, (s_new, s_old), q, base)
        rows.append({**{n: getattr(q, n) for n in SETTINGS}, "loss": score_loss(tables(x, sim, sp, table)[0], x).mean()})
    return rows


def refit(d, sim, sp, table) -> dict:
    """The four numbers after the ratings, fitted by score log loss on the tuning games in d."""
    f = lambda v: score_loss(tables(d, sim, {**sp, **dict(zip(AFTER, v))}, table)[0], d).mean()
    v = minimize(f, [sp[n] for n in AFTER], method="Nelder-Mead", options=dict(xatol=1e-3, fatol=1e-7, maxfev=600)).x
    return {**sp, **dict(zip(AFTER, map(float, v)))}


def run(out) -> int:
    folder = results_dir(out)
    games, tg, gg, _ = hr.load_inputs()
    base, (sim, sp) = RatingParams.load(), load_model()
    if any(getattr(base, n) != getattr(RatingParams, n) for n in ("goalie_carry", "goalie_new", "goalie_half_life")):
        raise ValueError("ratings.json already has a goalie switch on: this study compares with them off")
    d = prepare(games, tg, gg, base, range(TUNE_FIRST, CHECK_LAST + 1))
    regular = gg[~gg.game_id.isin(tg.game_id[tg.playoff.astype(bool)]) & gg.goalie_id.notna()]
    s_old, tune = goalie_sums(d, regular, base), (d.season <= TUNE_LAST).to_numpy()
    dt = d[tune].reset_index(drop=True)
    part = partial(grid_part, dt, regular, base, {s: v[tune] for s, v in s_old.items()}, sim, sp)
    with ProcessPoolExecutor() as ex:
        g = pd.DataFrame([r for rows in ex.map(part, product(CARRY, MEMORY)) for r in rows])
    g.to_csv(folder / "grid.csv", index=False)

    table = lattice(sim)
    versions = {"today": base}
    today = {n: getattr(base, n) for n in SETTINGS}
    for n in SETTINGS:                                      # report only: the best value of each setting on its own
        alone = g[np.logical_and.reduce([g[o] == today[o] for o in SETTINGS if o != n])]
        versions[f"only {n}"] = replace(base, **{n: float(alone.loc[alone.loss.idxmin(), n])})
    best = g.loc[g.loss.idxmin()]
    versions["the fix"] = replace(base, **{n: float(best[n]) for n in SETTINGS})

    res, frames, fits = {}, {}, {}
    for name, p in versions.items():
        x = with_goalies(d, (goalie_sums(d, regular, p), s_old), p, base)
        fits[name] = refit(x[tune], sim, sp, table)
        t = tables(x, sim, fits[name], table)[0]
        res[name], frames[name] = measure(t, x), score_loss(t, x)
    ok = keep(res["the fix"], res["today"])
    gain = frames["today"] - frames["the fix"]
    first = regular.groupby("goalie_id").season.min()
    rookie = np.logical_or.reduce([(d.season == d[f"{s}_starter_id"].map(first)).to_numpy(bool) for s in ("home", "away")])
    early = (np.minimum(d.home_n, d.away_n) < 20).to_numpy()

    L = ["# Goalie rating fix (D57)", "", f"**{'PASS' if ok else 'FAIL'}** by the rule written beforehand. Lower log loss is better. "
         "2025-26 was not loaded.", "", "| Version | Summer pull | Prior | New-goalie level | Memory | Score log loss, tuning | Check | Three-way, tuning | Check |",
         "|---|---|---|---|---|---|---|---|---|"]
    for name, p in versions.items():
        r = res[name]
        L.append(f"| {name} | {p.goalie_carry:g} | {p.goalie_prior_xga:.0f} | {p.goalie_new:g} | {p.goalie_half_life or p.half_life_games:.0f} | "
                 f"{r['score_tune']:.5f} | {r['score_check']:.5f} | {r['res_tune']:.5f} | {r['res_check']:.5f} |")
    L += ["", "Gain of the fix over today (score log loss per game, +/- one standard error):", ""]
    for name, m in (("Tuning", tune), ("Check", ~tune), ("Tuning, a team's first 20 games", tune & early), ("Check, first 20 games", ~tune & early),
                    ("Tuning, a first-season goalie starts", tune & rookie), ("Check, a first-season goalie starts", ~tune & rookie),
                    *[(f"Season {s}", (d.season == s).to_numpy()) for s in sorted(d.season.unique())]):
        L.append(f"- {name}: {gain[m].mean():+.5f} (+/- {gain[m].std() / np.sqrt(m.sum()):.5f}), {m.sum():,} games")
    L += ["", "Ten best grid points (score.json as it is, tuning):", ""]
    L += [f"- pull {r.goalie_carry:g}, prior {r.goalie_prior_xga:.0f}, new {r.goalie_new:g}, memory {r.goalie_half_life or base.half_life_games:.0f}: {r.loss:.5f}"
          for r in g.sort_values("loss").head(10).itertuples()]
    L += ["", "Refitted score.json numbers: " + "; ".join(f"{n}: " + ", ".join(f"{fits[n][a]:.3f}" for a in AFTER) for n in ("today", "the fix")), ""]
    (folder / "report.md").write_text("\n".join(L))
    (folder / "chosen.json").write_text(json.dumps({"pass": ok, "ratings": {n: asdict(versions["the fix"])[n] for n in SETTINGS},
                                                    "score": {n: {a: fits[n][a] for a in AFTER} for n in ("today", "the fix")}}, indent=1))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out", required=True)
    sys.exit(run(a.parse_args().out))
