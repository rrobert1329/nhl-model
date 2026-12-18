"""Study D48 (exploratory): does the share of a team's usual top-10 skaters who are missing improve the win chances?
Same data, split and keep rule as D47; no player ratings. Usage: python -m scripts.studies.lineup_absence --out <folder>
"""
import argparse
import time
from dataclasses import replace

import numpy as np
import pandas as pd

from nhl import settings
from nhl.engine.calibrate import shrink_probs
from nhl.engine.games import build_games
from nhl.engine.ratings import RatingParams, expected_goals
from nhl.engine.winprob import home_win_prob
from nhl.players import absence_c
from scripts.studies import results_dir
from scripts.studies.history_run import load_sim
from scripts.studies.player_model import GRADE_SEASONS, RESULTS_END, breakdown, load_players, split, table
from scripts.studies.tune_ratings import TUNE_FIRST, keep_adjustment, restrict_seasons

BETAS = (0.0, 0.1, 0.2, 0.4, 0.8)   # fixed in D48


def with_c(games, lineups, mode):
    c = absence_c(lineups[lineups.game_id.isin(games.game_id)], games[["game_id", "season"]], mode).set_index(["game_id", "team"]).c
    g = games.copy()
    for side in ("home", "away"):
        g[f"{side}_lineup_c"] = [c.get((i, t), 0.0) for i, t in zip(g.game_id, g[side])]
    return g


def run(out: str) -> int:
    folder, lines = results_dir(out), ["# Absence-load study (D48, exploratory)", ""]
    lineups, starters, _ = load_players()
    tg, gg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet"), pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    results, base = pd.read_parquet(settings.RAW_DIR / "results_history.parquet"), RatingParams.load()
    tg_a, gg_a = restrict_seasons(tg, gg)
    games = build_games(tg_a, gg_a, results, starters)
    games = games[games.season >= TUNE_FIRST].reset_index(drop=True)
    best = {}
    for mode in ("actual", "projected"):
        gm, rows = with_c(games, lineups, mode), []
        for beta in BETAS:
            t, c = split(expected_goals(gm, tg_a, gg_a, replace(base, lineup_beta=beta)))
            rows.append(dict(beta=beta, tuning=t, check=c))
            print(mode, beta, round(t, 5), round(c, 5), flush=True)
        r = pd.DataFrame(rows).set_index("beta")
        b0, cand = r.loc[0.0], r.drop(0.0).sort_values("tuning").iloc[0]
        kept = bool(keep_adjustment(cand.tuning, b0.tuning, cand.check, b0.check))
        best[mode] = cand.name if kept else None
        lines += [f"## {mode} lineups", "", table(r), "", f"- Best beta {cand.name}: tuning gain {b0.tuning - cand.tuning:+.5f}, "
                  f"check change {cand.check - b0.check:+.5f}: **{'KEPT' if kept else 'DROPPED'}**.", ""]
    # grade on the locked seasons (graded for both modes whatever was kept; report only if dropped)
    tg = tg[tg.game_date.astype(str) <= RESULTS_END]
    gg = gg[gg.game_date.astype(str) <= RESULTS_END]
    g2 = build_games(tg, gg, results, starters, last_season=2026)
    g2 = g2[(g2.game_date.astype(str) <= RESULTS_END) & (g2.season >= TUNE_FIRST)].reset_index(drop=True)
    sim, rows = load_sim(), []
    runs = [("today's model", g2, 0.0)] + [(f"absence {m} (beta {best[m] or 0.2}{'' if best[m] else ', NOT kept: shown for information'})",
                                           with_c(g2, lineups, m), best[m] or 0.2) for m in ("projected", "actual")]
    for label, gm, beta in runs:
        o = expected_goals(gm, tg, gg, replace(base, lineup_beta=beta), unlock_locked=True)
        o = o[o.season.isin(GRADE_SEASONS)]
        p = np.clip(home_win_prob(o.home_xg.to_numpy(), o.away_xg.to_numpy()), 1e-6, 1 - 1e-6)
        for tag, q in (("no shrink", p), ("with D43 shrink", shrink_probs(p, o.game_date, sim))):
            rows.append({"model": label, "probabilities": tag, **{k: v for k, v in breakdown(o, q, label).items() if k != "model"}})
    lines += ["## Grade: 2025-26 and 2026-27 to date", "", table(pd.DataFrame(rows).set_index(["model", "probabilities"])), ""]
    (folder / "report.md").write_text("\n".join(lines))
    print("\n".join(lines))
    return 0


def main():
    p = argparse.ArgumentParser(description="Absence-load study (D48).")
    p.add_argument("--out", required=True)
    return run(p.parse_args().out)


if __name__ == "__main__":
    raise SystemExit(main())
