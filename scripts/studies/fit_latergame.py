"""Study: fits the simulator's late-game numbers (score effects, pulled goalies, empty nets, overtime, shootouts)
from the 2015-2022 slim shot files and writes sim.json plus a plain-English report.md into --out.
Usage: python -m scripts.studies.fit_latergame --out <folder>
"""
import argparse
import json
import sys

import numpy as np
import pandas as pd

from nhl import settings
from nhl.engine.games import build_games, starters_from_shots
from nhl.engine.latergame import LATE, TUNE_FIRST, TUNE_LAST, fit_latergame
from nhl.engine.simulate import simulate
from scripts.studies import results_dir

SEASONS = range(TUNE_FIRST, TUNE_LAST + 1)  # tuning seasons only: 2023+ is never loaded (D21)
SANITY_SIMS = 200_000

NOTES = (
    "Fitted by the fit_latergame study on tuning seasons 2015-2022 (see D38 and the study report). "
    "Time in each game state is estimated from the shot stream: each gap between shots is split in half, each half "
    "taking the empty-net state seen at the shot on its side. score_effect[lead]: goals per minute in that lead state "
    "(both nets in) / goals the same team would score in that time at its own season rate, scaled so the "
    "time-weighted average is 1. pull_share[deficit][minutes_left]: share of that minute the trailing team's net was "
    "empty. en_goal_for_mult / en_goal_against_mult: goals by the trailing / leading team while the trailing net was "
    "empty in the last 5 minutes / goals expected at normal rate x score effect. ot_goal_rate: OT-winning goals per "
    "team-minute of 3-on-3 / regulation goals per team-minute with both nets in. shootout_home_win: share of "
    "shootouts won by the home team. en_offset: empty-net goals per team per game in the "
    "shots (all periods); the ratings already count these, so Task 7 subtracts it from each side's expected goals "
    "before simulating (remove_en, floor 0.5 per 60); simulate() itself does not use it.")


def real_en_games(shots: pd.DataFrame) -> set:
    """Game ids with a goal by a team leading by 1-3 into an empty net in the last 5 minutes (the simulator's event)."""
    lead = np.where(shots.is_home, 1, -1) * (shots.home_goals_before - shots.away_goals_before)
    en = shots.is_goal & shots.shot_on_empty_net & (shots.period <= 3) & (shots.game_seconds >= LATE) & \
        (lead >= 1) & (lead <= 3)
    return set(shots.game_id[en])


def _real_en_share(shots: pd.DataFrame) -> float:
    """Share of games with such a goal."""
    return len(real_en_games(shots)) / shots.game_id.nunique()


def run(out: str) -> int:
    folder = results_dir(out)
    paths = [settings.WORK_DIR / "team_games.parquet", settings.RAW_DIR / "results_history.parquet"] + \
        [settings.RAW_DIR / "shots" / f"shots_slim_{s}.parquet" for s in SEASONS]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        (folder / "report.md").write_text("# Late-game fit\n\nFAILED: missing input files:\n"
                                          + "\n".join(f"- {m}" for m in missing) + "\n")
        return 1
    shots = pd.concat([pd.read_parquet(p) for p in paths[2:]], ignore_index=True)
    tg = pd.read_parquet(paths[0])
    tg = tg[tg.season.between(TUNE_FIRST, TUNE_LAST)]
    games = build_games(tg, pd.DataFrame(), pd.read_parquet(paths[1]), starters_from_shots(shots))
    games = games[games.season.between(TUNE_FIRST, TUNE_LAST)]

    fit = fit_latergame(shots, games)
    n = fit.pop("_samples")
    sim = {"_notes": NOTES, **fit}
    (folder / "sim.json").write_text(json.dumps(sim, indent=2) + "\n")

    xg = n["base_rate_per_team_minute"] * 60
    r = simulate(np.array([xg]), np.array([xg]), sim, SANITY_SIMS, seed=0)
    real_ot, real_en = float(games.went_ot.astype(float).mean()), _real_en_share(shots)

    se, ps = fit["score_effect"], fit["pull_share"]
    lines = [
        "# Late-game fit (tuning seasons 2015-2022)", "",
        f"Games used: {n['games']:,} (shots) and {len(games):,} (game table). Normal scoring rate with both goalies "
        f"in: {xg:.2f} goals per team per 60 minutes.", "",
        "## Score effects",
        "How much faster (above 1) or slower (below 1) a team scores, by its own lead, compared with its own season "
        "rate. Scaled so that, averaged over the time teams spend in each state, it is exactly 1.", "",
        "| Lead | Multiplier | Minutes in state | Goals |", "|---|---|---|---|",
        *[f"| {k} | {se[k]:.3f} | {n['score_minutes'][k]:,.0f} | {n['score_goals'][k]:,} |" for k in se], "",
        "## Pulled goalie",
        "Share of each of the last 5 minutes that the trailing team's net was empty (minutes of game time trailing "
        "by that much, in brackets).", "",
        "| Down by | 5 min left | 4 | 3 | 2 | 1 min left |", "|---|---|---|---|---|---|",
        *[f"| {d} | " + " | ".join(f"{ps[d][m]:.2f} ({n['pull_minutes'][d][m]:,.0f})" for m in "54321") + " |"
          for d in ps], "",
        f"- While the net is empty the trailing team scores at {fit['en_goal_for_mult']:.2f} x its normal late rate "
        f"({n['en_for']['goals']:,} goals vs {n['en_for']['expected']:,.1f} expected).",
        f"- The leading team scores at {fit['en_goal_against_mult']:.2f} x its normal late rate "
        f"({n['en_against']['goals']:,} goals vs {n['en_against']['expected']:,.1f} expected).", "",
        "## Overtime and shootout",
        f"- 3-on-3 overtime: goals come {fit['ot_goal_rate']:.2f} x as fast as in regulation "
        f"({n['ot']['ot_games_with_goal_found']:,} OT winners found in the shots out of {n['ot']['ot_games']:,} OT "
        f"games, plus {n['ot']['shootout_games']:,} shootout games; {n['ot']['ot_minutes']:,.0f} OT minutes).",
        f"- Home team wins {fit['shootout_home_win']:.1%} of shootouts ({n['ot']['shootout_games']:,} shootouts).", "",
        "## Empty-net offset",
        f"Teams score {fit['en_offset']:.3f} empty-net goals per game on average. The ratings already include these "
        "goals and the simulator adds its own, so this amount is taken off each team's expected goals before "
        "simulating (Task 7).", "",
        "## Rough sanity check (the real realism check is Task 7)",
        f"Simulating {SANITY_SIMS:,} games between two equal teams at the normal rate. Equal teams tie more often "
        "than real, unequal teams, so the simulated overtime share should come out a bit high.", "",
        "| | Real games 2015-2022 | Simulated |", "|---|---|---|",
        f"| Share of games reaching overtime | {real_ot:.1%} | {r.p_ot[0]:.1%} |",
        f"| Share of games with an empty-net goal (leader up 1-3, last 5 minutes) | {real_en:.1%} | {r.p_en_goal[0]:.1%} |",
        "", "Estimator notes: " + NOTES, "",
    ]
    (folder / "report.md").write_text("\n".join(lines))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("args", nargs="*")
    sys.exit(run(p.parse_args().out))
