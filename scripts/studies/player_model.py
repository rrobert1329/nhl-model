"""Study D47: does knowing the players help? Layer 1 = roster-based season start, Layer 2 = tonight's lineup.
Tunes on 2015-2022, checks 2023-2024, then grades once on 2025-26 and 2026-27 to date, by the rule committed before any run.
Usage: python -m scripts.studies.player_model --out <folder>   (needs data/raw/boxscores and data/raw/mp_skaters)
"""
import argparse
import glob
import json
import time
from dataclasses import replace

import numpy as np
import pandas as pd

from nhl import settings
from nhl.engine.calibrate import shrink_probs
from nhl.engine.games import build_games
from nhl.engine.ratings import RatingParams, expected_goals
from nhl.engine.winprob import home_win_prob
from nhl.grade import calibration_checks
from nhl.players import lineup_c, parse_box, player_ratings, roster_prior, skater_rows
from scripts.studies import results_dir
from scripts.studies.history_run import load_sim
from scripts.studies.tune_ratings import (CHECK_FIRST, CHECK_LAST, TUNE_FIRST, TUNE_LAST, keep_adjustment,
                                          restrict_seasons)

KS, LAMBDAS, BETAS = (300, 900, 2700), (0.0, 0.25, 0.5, 0.75, 1.0), (0.0, 0.5, 1.0, 2.0)   # fixed in D47
RESULTS_END = "2026-12-06"      # last day in results_history
GRADE_SEASONS = (2025, 2026)


def load_players():
    """Dressed skaters and starting goalies for every box score on disk, and 5-on-5 skater rows by season."""
    parts = [parse_box(json.load(open(f))) for f in sorted(glob.glob(str(settings.RAW_DIR / "boxscores" / "20*.json")))]
    lineups = pd.concat([p[0] for p in parts], ignore_index=True)
    starters = pd.concat([p[1] for p in parts], ignore_index=True).astype({"starter_id": "Int64"})
    by_season = {y: skater_rows(pd.read_csv(settings.RAW_DIR / "mp_skaters" / f"{y}.csv")) for y in range(2008, 2027)}
    return lineups, starters, by_season


def losses(out: pd.DataFrame) -> pd.Series:
    """Per game log loss from the quick analytic win chance (same as the tuner)."""
    p = np.clip(home_win_prob(out.home_xg.to_numpy(), out.away_xg.to_numpy()), 1e-6, 1 - 1e-6)
    y = out.home_win.astype(bool).to_numpy()
    return pd.Series(-np.log(np.where(y, p, 1 - p)), index=out.index)


def split(out: pd.DataFrame) -> tuple[float, float]:
    """(tuning log loss 2015-2022, check log loss 2023-2024)."""
    l = losses(out)
    return float(l[out.season.between(TUNE_FIRST, TUNE_LAST)].mean()), float(l[out.season.between(CHECK_FIRST, CHECK_LAST)].mean())


def firsts_of(lineups: pd.DataFrame, games: pd.DataFrame) -> dict:
    """{(team, season): game_id of that team's first game of the season}."""
    m = lineups[["game_id", "date", "team"]].drop_duplicates().merge(games[["game_id", "season"]], on="game_id")
    m = m.sort_values(["date", "game_id"]).drop_duplicates(["team", "season"])
    return {(t, s): g for t, s, g in zip(m.team, m.season, m.game_id)}


def add_lineup_c(games, lineups, ratings, mode):
    c = lineup_c(lineups[lineups.game_id.isin(games.game_id)], games[["game_id", "season"]], ratings, mode).set_index(["game_id", "team"]).c
    g = games.copy()
    for side in ("home", "away"):
        g[f"{side}_lineup_c"] = [c.get((i, t), 0.0) for i, t in zip(g.game_id, g[side])]
    missing = int((~games.game_id.isin(lineups.game_id)).sum())
    return g, missing


def table(df: pd.DataFrame) -> str:
    return "```\n" + df.round(5).to_string() + "\n```"


def breakdown(out: pd.DataFrame, probs: np.ndarray, label: str) -> dict:
    """Report-only: log loss by Oct-Nov vs Dec-Apr and the calibration slope."""
    y = out.home_win.astype(bool).to_numpy()
    ll = -np.log(np.where(y, probs, 1 - probs))
    early = pd.to_datetime(out.game_date).dt.month.isin([10, 11]).to_numpy()
    cal = calibration_checks(probs, y)
    return {"model": label, "n": len(out), "all": ll.mean(), "oct_nov": ll[early].mean(), "dec_apr": ll[~early].mean(),
            "slope": cal["slope"], "slope_low": cal["slope_low"], "slope_high": cal["slope_high"]}


def phase_a(games, tg, gg, lineups, by_season, base, lines):
    """Tuning and check seasons. Returns the chosen settings and the report lines."""
    firsts = firsts_of(lineups, games)
    seasons = sorted(games.season.unique())
    rate = {K: {s: player_ratings(by_season, s, K) for s in range(2015, 2027)} for K in KS}
    roster = {K: roster_prior(lineups, rate[K], firsts) for K in KS}
    rows, outs = [], {}
    for K in KS:
        for lam in LAMBDAS:
            if lam == 0 and K != KS[0]:
                continue
            out = expected_goals(games, tg, gg, replace(base, roster_lambda=lam), roster=roster[K])
            t, c = split(out)
            outs[(K, lam)] = out
            rows.append(dict(K=K, lam=lam, tuning=t, check=c))
            print(f"layer1 K={K} lam={lam}: tuning {t:.5f} check {c:.5f}", flush=True)
    g1 = pd.DataFrame(rows)
    b = g1[g1.lam == 0].iloc[0]
    cand = g1[g1.lam > 0].sort_values("tuning").iloc[0]
    kept1 = keep_adjustment(cand.tuning, b.tuning, cand.check, b.check)
    K1, lam1 = (int(cand.K), float(cand.lam)) if kept1 else (900, 0.0)
    lines += ["## Layer 1: roster-based season start (tuning 2015-2022, check 2023-2024)", "", table(g1.set_index(["K", "lam"])), "",
              f"- Baseline (lambda 0): tuning {b.tuning:.5f}, check {b.check:.5f}.",
              f"- Best on tuning: K {int(cand.K)}, lambda {cand.lam}: tuning {cand.tuning:.5f} (gain {b.tuning - cand.tuning:+.5f}), "
              f"check {cand.check:.5f} (change {cand.check - b.check:+.5f}).",
              f"- Keep rule (gain >= {0.0005}, check not worse by more than {0.0005}): **{'KEPT' if kept1 else 'DROPPED'}**.", ""]
    # layer 2
    res2, rows2, miss = {}, [], 0
    for mode in ("actual", "projected"):
        gm, miss = add_lineup_c(games, lineups, rate[K1], mode)
        for beta in BETAS:
            out = expected_goals(gm, tg, gg, replace(base, roster_lambda=lam1, lineup_beta=beta), roster=roster[K1])
            t, c = split(out)
            res2[(mode, beta)] = out
            rows2.append(dict(mode=mode, beta=beta, tuning=t, check=c))
            print(f"layer2 {mode} beta={beta}: tuning {t:.5f} check {c:.5f}", flush=True)
    g2 = pd.DataFrame(rows2)
    kept2, best2 = {}, {}
    lines += ["## Layer 2: tonight's lineup versus the usual one (on top of Layer 1 as decided)", "",
              f"Layer 1 used: K {K1}, lambda {lam1}. Games without a box score (lineup difference 0): {miss}.", ""]
    for mode in ("actual", "projected"):
        t = g2[g2["mode"] == mode]
        b0, cand2 = t[t.beta == 0].iloc[0], t[t.beta > 0].sort_values("tuning").iloc[0]
        kept2[mode] = bool(keep_adjustment(cand2.tuning, b0.tuning, cand2.check, b0.check))
        best2[mode] = float(cand2.beta) if kept2[mode] else 0.0
        lines += [f"### {mode} lineups", "", table(t.set_index("beta")[["tuning", "check"]]), "",
                  f"- Best beta {cand2.beta}: tuning gain {b0.tuning - cand2.tuning:+.5f}, check change {cand2.check - b0.check:+.5f}: "
                  f"**{'KEPT' if kept2[mode] else 'DROPPED'}**.", ""]
    # report-only splits on 2015-2024
    rows3 = []
    for label, out in (("today's model", outs[(KS[0], 0.0)]), ("+ layer 1", outs[(K1, lam1)] if kept1 else outs[(KS[0], 0.0)]),
                       ("+ layer 2 projected", res2[("projected", best2["projected"] or 0.5)]), ("+ layer 2 actual", res2[("actual", best2["actual"] or 0.5)])):
        p = home_win_prob(out.home_xg.to_numpy(), out.away_xg.to_numpy())
        rows3.append(breakdown(out, np.clip(p, 1e-6, 1 - 1e-6), label))
    lines += ["## Report only: where does the gain sit? (all of 2015-2024, no shrink)", "", table(pd.DataFrame(rows3).set_index("model")), ""]
    return dict(K=K1, lam=lam1, kept1=bool(kept1), kept2=kept2, best2=best2), rate


def phase_b(chosen, base, lines, lineups, starters, by_season, rate_unused):
    """The one grade on the locked seasons, both models with the D43 shrink."""
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    gg = pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    tg = tg[tg.game_date.astype(str) <= RESULTS_END]
    gg = gg[gg.game_date.astype(str) <= RESULTS_END]
    results = pd.read_parquet(settings.RAW_DIR / "results_history.parquet")
    games = build_games(tg, gg, results, starters, last_season=2026)
    games = games[(games.game_date.astype(str) <= RESULTS_END) & (games.season >= TUNE_FIRST)].reset_index(drop=True)
    sim = load_sim()
    rate = {s: player_ratings(by_season, s, chosen["K"]) for s in range(2015, 2027)}
    roster = roster_prior(lineups, rate, firsts_of(lineups, games))
    variants = {"today's model": replace(base), "+ layer 1": replace(base, roster_lambda=chosen["lam"])}
    outs = {k: expected_goals(games, tg, gg, p, unlock_locked=True, roster=roster) for k, p in variants.items()}
    for mode in ("projected", "actual"):
        gm, _ = add_lineup_c(games, lineups, rate, mode)
        outs[f"+ layer 1 + layer 2 {mode} (beta {chosen['best2'][mode] or 1.0})"] = expected_goals(
            gm, tg, gg, replace(base, roster_lambda=chosen["lam"], lineup_beta=chosen["best2"][mode] or 1.0), unlock_locked=True, roster=roster)
    rows = []
    for label, out in outs.items():
        o = out[out.season.isin(GRADE_SEASONS)]
        p = np.clip(home_win_prob(o.home_xg.to_numpy(), o.away_xg.to_numpy()), 1e-6, 1 - 1e-6)
        ps = shrink_probs(p, o.game_date, sim)
        for tag, q in (("no shrink", p), ("with D43 shrink", ps)):
            rows.append({"model": label, "probabilities": tag, **{k: v for k, v in breakdown(o, q, label).items() if k != "model"}})
    t = pd.DataFrame(rows)
    base_ll = t[(t.model == "today's model") & (t.probabilities == "with D43 shrink")]["all"].iloc[0]
    l1_ll = t[(t.model == "+ layer 1") & (t.probabilities == "with D43 shrink")]["all"].iloc[0]
    switch = chosen["kept1"] and (l1_ll - base_ll) <= 0.0005
    lines += ["## Final grade: 2025-26 and 2026-27 to date (locked seasons, graded once)", "", f"Games graded: {int(t.n.iloc[0])}.", "",
              table(t.set_index(["model", "probabilities"])), "",
              f"- Today's model {base_ll:.5f}; with layer 1 {l1_ll:.5f} (change {l1_ll - base_ll:+.5f}), both with the D43 shrink.",
              f"- Card switch rule (layer 1 kept AND graded loss not worse by more than 0.0005): **{'SWITCH' if switch else 'DO NOT SWITCH'}**.", ""]
    return switch


def run(out: str) -> int:
    folder, t0, lines = results_dir(out), time.time(), ["# Player-based model study (D47)", ""]
    lineups, starters, by_season = load_players()
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    gg = pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    results = pd.read_parquet(settings.RAW_DIR / "results_history.parquet")
    tg_a, gg_a = restrict_seasons(tg, gg)                     # D21: nothing from 2025 on is loaded for tuning
    games = build_games(tg_a, gg_a, results, starters)
    games = games[games.season >= TUNE_FIRST].reset_index(drop=True)   # 2008-2014 are warm-up only
    base = RatingParams.load()
    chosen, rate = phase_a(games, tg_a, gg_a, lineups[lineups.game_id.isin(games.game_id)], by_season, base, lines)
    del games, tg_a, gg_a
    switch = phase_b(chosen, base, lines, lineups, starters, by_season, rate)
    lines += [f"Whole study: {(time.time() - t0) / 60:.1f} minutes."]
    (folder / "report.md").write_text("\n".join(lines))
    (folder / "chosen.json").write_text(json.dumps({**chosen, "switch": bool(switch)}, indent=1))
    print("\n".join(lines))
    return 0


def main():
    p = argparse.ArgumentParser(description="Player-based model study (D47).")
    p.add_argument("--out", required=True)
    return run(p.parse_args().out)


if __name__ == "__main__":
    raise SystemExit(main())
