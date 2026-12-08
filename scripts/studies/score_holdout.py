"""Study: the one-time Phase 3 grade (D42). Scores the model's home-win chances on the locked 2025-26 season against
two baselines (home rate, frozen ratings) and checks calibration, then writes report.md with PASS or FAIL.
--dry-run proves the code on 2023-24/2024-25 only and never loads 2025+. --inputs-only loads the real 2025+ inputs
and checks they are complete, without reading any outcome.
--retune (D42/D43) grades the one retuned model on 2026-27 games to date; allowed after the official run.
Usage: python -m scripts.studies.score_holdout --out <folder> [--sims 10000] [--seed 20261207] [--dry-run|--inputs-only|--retune]
"""
import argparse
import sys
import traceback

import numpy as np
import pandas as pd

from nhl import settings
from nhl.engine.calibrate import shrink
from nhl.engine.games import build_games, starters_from_shots
from nhl.engine.ratings import LOCKED_FROM, RatingParams, _norm_id
from nhl.engine.simulate import MAX_GOALS
from nhl.grade import bins_table, bootstrap_share_better, calibration_checks, log_loss
from scripts.studies import history_run as hr
from scripts.studies import results_dir
from scripts.studies.tune_ratings import CHECK_FIRST, CHECK_LAST, TUNE_FIRST, TUNE_LAST, refuse_locked

SEEN = [CHECK_FIRST, CHECK_LAST]   # 2023-24, 2024-25: seen once (D25)
GRADED, INFO = 2025, 2026          # 2025-26 decides; 2026-27 to date is information only
NEED = 0.95                        # D42: model better in at least 95% of bootstrap resamples
EXPECTED_2025_GAMES = 1312         # 32 teams x 82 games / 2: a short table means the fetch missed games
MAX_MISSING_STARTERS = 0.01        # more 2025 games than this without a known starter: inputs are incomplete


def load_holdout_inputs():
    """Unlocked loader (D42, official run only): tables and shots 2015-2026; 2026-27 dropped if its shots are absent."""
    shot = lambda s: settings.RAW_DIR / "shots" / f"shots_slim_{s}.parquet"
    paths = [settings.WORK_DIR / "team_games.parquet", settings.WORK_DIR / "goalie_games.parquet",
             settings.RAW_DIR / "results_history.parquet"] + [shot(s) for s in range(TUNE_FIRST, GRADED + 1)]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise FileNotFoundError("missing input files: " + ", ".join(missing))
    tg, gg, results = (pd.read_parquet(p) for p in paths[:3])
    # a day the results fetch has not reached yet is left out, so build_games never trips on it
    last = pd.to_datetime(results.game_date).max()
    tg, gg = tg[pd.to_datetime(tg.game_date) <= last], gg[pd.to_datetime(gg.game_date) <= last]
    shot_paths = paths[3:]
    if shot(INFO).exists():
        shot_paths.append(shot(INFO))
    else:  # no 2026-27 shots yet: no starters for it, so leave the season out ("not available" in the report)
        tg, gg = tg[tg.season < INFO], gg[gg.season < INFO]
    shots = pd.concat([pd.read_parquet(p) for p in shot_paths], ignore_index=True)
    games = build_games(tg, gg, results, starters_from_shots(shots), last_season=INFO)
    return games, tg, gg, shots


def missing_starter_share(games, season) -> float:
    """Share of the season's games where the home or away starting goalie is unknown (NaN if no games)."""
    g = games[games.season == season]
    return float((g.home_starter_id.isna() | g.away_starter_id.isna()).mean()) if len(g) else float("nan")


def guard_problems(games) -> list:
    """Completeness guard for the official run: what is wrong with the 2025 inputs (empty list = fine)."""
    n, miss = int((games.season == GRADED).sum()), missing_starter_share(games, GRADED)
    out = []
    if n != EXPECTED_2025_GAMES:
        out.append(f"2025-26 has {n:,} games, expected exactly {EXPECTED_2025_GAMES:,}")
    if n and miss > MAX_MISSING_STARTERS:
        out.append(f"{miss:.1%} of 2025-26 games have a missing starter (limit {MAX_MISSING_STARTERS:.0%})")
    return out


def inputs_report(games) -> tuple:
    """--inputs-only: games, dates and missing starters per season; no outcomes. Returns (text, guard passed)."""
    problems = guard_problems(games)
    L = ["# Phase 3 scoring: inputs only", "",
         "Checks the real 2025-26 inputs load and are complete. No result, chance or score is read or shown.", "",
         "| Season | Games | First date | Last date | Missing starter |", "|---|---|---|---|---|"]
    for s in SEEN + [GRADED, INFO]:
        g = games[games.season == s]
        L.append(f"| {settings.season_label(s)} | {len(g):,} | {g.game_date.min() if len(g) else '-'} | "
                 f"{g.game_date.max() if len(g) else '-'} | "
                 f"{f'{missing_starter_share(games, s):.1%}' if len(g) else 'not available'} |")
    L += ["", "Completeness check: " + ("**ok**." if not problems else "**not ok**: " + "; ".join(problems) + "."), ""]
    return "\n".join(L), not problems


def home_rate(games) -> float:
    """Home-win share of the tuning seasons 2015-2022: baseline (a) gives every game this chance."""
    w = games[games.season.between(TUNE_FIRST, TUNE_LAST)]
    if w.empty:
        raise ValueError(f"no games in {TUNE_FIRST}-{TUNE_LAST} for the home-rate baseline")
    return float(w.home_win.astype(bool).mean())


def frozen_predictions(games, tg, gg, params, sim, season, n_sims, seed) -> pd.DataFrame:
    """Baseline (b): season S predicted from games of earlier seasons only, so ratings never update during S.
    A starter never seen in those games counts as a league-average goalie."""
    g = games[games.season == season].copy()
    tg, gg = tg[tg.season < season], gg[gg.season < season]
    reg = gg[~gg.game_id.isin(tg.game_id[tg.playoff.astype(bool)])]  # regular season only, as in expected_goals
    known = {_norm_id(x) for x in reg.goalie_id.dropna()}
    for s in ("home", "away"):
        col = f"{s}_starter_id"
        g[col] = g[col].where(g[col].map(_norm_id).isin(known), pd.NA)
    out = hr.predict(g, tg, gg, params, sim, n_sims, seed, seasons=[season], unlock=season >= LOCKED_FROM)
    return out[["game_id", "p_home_win"]]


def rule1_rows(d) -> pd.DataFrame:
    """Per season: log loss of the model and both baselines, and the bootstrap share where the model is better."""
    rows = []
    for s, x in d.groupby("season"):
        rows.append(dict(season=s, games=len(x), ll_model=log_loss(x.p_model, x.y), ll_home=log_loss(x.p_home, x.y),
                         ll_frozen=log_loss(x.p_frozen, x.y),
                         share_home=bootstrap_share_better(x.p_model, x.p_home, x.y),
                         share_frozen=bootstrap_share_better(x.p_model, x.p_frozen, x.y)))
    return pd.DataFrame(rows)


def rule1_passed(rows) -> bool:
    """D42 rule 1, on 2025-26 alone: lower log loss than each baseline and better in >= 95% of resamples vs each."""
    r = rows[rows.season == GRADED]
    if len(r) != 1:
        raise ValueError("no 2025-26 row to judge rule 1 on")
    r = r.iloc[0]
    return bool(r.ll_model < r.ll_home and r.ll_model < r.ll_frozen
                and r.share_home >= NEED and r.share_frozen >= NEED)


def verdict_line(rule1: bool, rule2: bool) -> str:
    failed = [n for n, ok in (("1", rule1), ("2", rule2)) if not ok]
    if not failed:
        return "PHASE 3: PASS"
    return "PHASE 3: FAIL (rule 1)" if failed == ["1"] else \
        "PHASE 3: FAIL (rule 2)" if failed == ["2"] else "PHASE 3: FAIL (rules 1 and 2)"


def _ok(b) -> str:
    return "pass" if b else "fail"


def _status(s, dry_run) -> str:
    if s in SEEN:
        return "seen once (D25)" + (", information only" if dry_run else "")
    return "graded" if s == GRADED else "information only"


def not_graded(d) -> list:
    """D41: shown, not judged. d = one season's predictions with real scores."""
    real_total, sim_total = hr.total_goals_table(d)
    h = np.minimum(d.home_goals, MAX_GOALS).astype(int).to_numpy()
    a = np.minimum(d.away_goals, MAX_GOALS).astype(int).to_numpy()
    grid = d[hr.SCORE_COLS].to_numpy(float).reshape(len(d), hr.N, hr.N)
    k = np.arange(hr.N)
    return [f"- Games reaching overtime: real {d.went_ot.astype(float).mean():.1%}, predicted {d.p_ot.mean():.1%}.",
            f"- Home team winning by 2 or more (covers -1.5): real "
            f"{((d.home_goals - d.away_goals) >= 2).mean():.1%}, predicted {d.p_home_cover_minus_1_5.mean():.1%}.",
            f"- Average total goals: real {(real_total * k).sum():.3f}, predicted {(sim_total * k).sum():.3f} "
            "(10+ counted as 10 on both sides).",
            f"- Average predicted chance of the exact final score that happened: "
            f"{grid[np.arange(len(d)), h, a].mean():.1%}."]


def build_report(d, base, dry_run, sims, have_info, data_lines=()) -> str:
    rows = rule1_rows(d)
    pooled = d[d.season.isin(SEEN + [GRADED])]
    cal = calibration_checks(pooled.p_model, pooled.y)
    bins = bins_table(pooled.p_model, pooled.y)
    pooled_names = ", ".join(settings.season_label(s) for s in sorted(pooled.season.unique()))
    if dry_run:
        head = ["# Phase 3 scoring", "", "DRY RUN - 2023-24/2024-25 only, no verdict", "",
                "This run proves the scoring code end to end. It never loads 2025-26 or later, and nothing here "
                "is judged: every number is information only."]
    else:
        r1, r2 = rule1_passed(rows), cal["passed"]
        head = ["# Phase 3 scoring: the 2025-26 holdout", "", f"**{verdict_line(r1, r2)}**", "",
                "Rules written down before any 2025-26 number was seen (D42). Only the home-team win chance is "
                "graded."]
    hist_versions = ", ".join(sorted(map(str, d.model_version.dropna().unique()))) if "model_version" in d else "-"
    L = head + ["", f"Each game was simulated {sims:,} times. Model version today: {hr.model_version()}; "
                f"versions in the pooled predictions: {hist_versions}.", "",
                *data_lines,
                "## What the numbers mean",
                "- **Log loss**: how good the win chances are; lower is better (0.693 = a coin flip).",
                f"- **Home rate** baseline: every game gets the same home-win chance, {base:.1%} "
                f"(the home-win share of {settings.season_label(TUNE_FIRST)} to {settings.season_label(TUNE_LAST)}).",
                "- **Frozen** baseline: the same model, but ratings are set once at the start of the season "
                "(the usual carry-over from last season) and never update during it.",
                "- **Share better**: the season's games are re-drawn at random 10,000 times; this is how often the "
                f"model still beats the baseline. Rule 1 needs at least {NEED:.0%}.",
                "- **Slope check**: do bigger predicted edges come true just as strongly as predicted? "
                "1 means yes; it passes if 1 is inside the 95% range.",
                "- **Level check**: did the home teams win about as many games in total as predicted? "
                "z counts the miss in units of normal luck; it passes if z is between -1.96 and 1.96.", "",
                "## Rule 1: beats both baselines" + (" (information only)" if dry_run else " on 2025-26"), "",
                "| Season | Status | Games | Model | Home rate | Frozen | Share better vs home rate | "
                "Share better vs frozen |", "|---|---|---|---|---|---|---|---|"]
    for r in rows.itertuples():
        L.append(f"| {settings.season_label(r.season)} | {_status(r.season, dry_run)} | {r.games:,} | "
                 f"{r.ll_model:.4f} | {r.ll_home:.4f} | {r.ll_frozen:.4f} | {r.share_home:.1%} | {r.share_frozen:.1%} |")
    if not dry_run and not have_info:
        L.append(f"| {settings.season_label(INFO)} | not available | 0 | - | - | - | - | - |")
    if not dry_run:
        L += ["", f"Rule 1 (2025-26 only): **{_ok(r1)}**."]
    L += ["", f"## Rule 2: calibrated ({pooled_names} pooled{', information only' if dry_run else ''})", "",
          f"{len(pooled):,} games.", "",
          f"- Slope: {cal['slope']:.3f} (95% range {cal['slope_low']:.3f} to {cal['slope_high']:.3f}): "
          f"**{_ok(cal['slope_ok'])}**.",
          f"- Level: z = {cal['level_z']:.2f}: **{_ok(cal['level_ok'])}**."]
    if not dry_run:
        L.append(f"- Rule 2: **{_ok(cal['passed'])}**.")
    L += ["", "### 5-point bins (shown, not judged)", "",
          "Gap = actual minus predicted. Luck band = how far a perfect model's gap can wander by luck alone "
          "(95%).", "",
          "| Predicted | Games | Average predicted | Actual home-win share | Gap | Luck band | Inside luck band? |",
          "|---|---|---|---|---|---|---|",
          *[f"| {b.low:.2f} - {b.high:.2f} | {b.games:,} | {b.avg_predicted:.3f} | {b.actual:.3f} | {b.gap:+.3f} | "
            f"±{b.luck_band:.3f} | {'yes' if abs(b.gap) <= b.luck_band else 'no'} |" for b in bins.itertuples()]]
    ng = CHECK_FIRST if dry_run else GRADED
    L += ["", f"## Not graded, known biased (D41): {settings.season_label(ng)}", "",
          "These come from the same simulation but are known to be off (D41), so they are shown, not judged.", "",
          *not_graded(d[d.season == ng]), ""]
    return "\n".join(L)


def _score(sims, seed, dry_run):
    """Load, predict, build the report. Returns (report text, holdout predictions or None in the dry run)."""
    if dry_run:
        games, tg, gg, _ = hr.load_inputs()
        for t in (games, tg, gg):
            refuse_locked(t)
        seasons = SEEN
    else:
        games, tg, gg, _ = load_holdout_inputs()
        problems = guard_problems(games)
        if problems:  # stop before anything is scored
            raise ValueError("inputs incomplete: " + "; ".join(problems))
        seasons = SEEN + [GRADED, INFO]
    path = settings.WORK_DIR / "history_predictions.parquet"
    if not path.exists():
        raise FileNotFoundError(f"missing input files: {path}")
    hist = pd.read_parquet(path)
    refuse_locked(hist)
    hist = hist[hist.season.isin(SEEN)]
    need = games.game_id[games.season.isin(SEEN)]
    miss = need[~need.isin(hist.game_id)]
    if len(miss):
        raise ValueError(f"{len(miss)} games of 2023-2024 missing from history_predictions.parquet, "
                         f"e.g. {list(miss[:5])}")
    params, sim = RatingParams.load(), hr.load_sim()
    model, new = hist, None
    if not dry_run:
        new = hr.predict(games, tg, gg, params, sim, sims, seed, seasons=[GRADED, INFO], unlock=True)
        model = pd.concat([hist, new], ignore_index=True)
    base = home_rate(games)
    frozen = pd.concat([frozen_predictions(games, tg, gg, params, sim, s, sims, seed + 100 * (s - 2000))
                        for s in seasons if (games.season == s).any()]).rename(columns={"p_home_win": "p_frozen"})
    d = model.merge(games[["game_id", "home_goals", "away_goals", "home_win", "went_ot"]], on="game_id") \
        .merge(frozen, on="game_id")
    if len(d) != len(model):
        raise ValueError(f"{len(model) - len(d)} predicted games lost when joining results and the frozen baseline")
    d["p_model"], d["p_home"], d["y"] = d.p_home_win, base, d.home_win.astype(bool)
    if dry_run:
        refuse_locked(d)  # d holds every model and frozen row that was scored
    holdout = None if dry_run else new.merge(frozen, on="game_id").assign(p_home_rate=base)
    data = [] if dry_run else ["## Data", *[
        f"- {settings.season_label(x)}: {(games.season == x).sum():,} games; missing starter in "
        + (f"{missing_starter_share(games, x):.1%}" if (games.season == x).any() else "- (not available)")
        + " of them." for x in (GRADED, INFO)], ""]
    return build_report(d, base, dry_run, sims, (games.season == INFO).any(), data), holdout


def shrink_probs(p, game_date, sim) -> np.ndarray:
    """D43 piece (c): one shrink toward the home rate, s_early for Oct-Nov games, s_late otherwise.
    No-op if sim.json has no 'shrink' entry."""
    p = np.asarray(p, float)
    sh_ = sim.get("shrink")
    if not sh_:
        return p
    early = pd.to_datetime(pd.Series(list(game_date))).dt.month.isin([10, 11]).to_numpy()
    return shrink(p, np.where(early, sh_["s_early"], sh_["s_late"]), sh_["home_rate"])


def retune_verdict(ll_ok: bool, cal_ok: bool) -> str:
    failed = [n for n, ok in (("log loss", ll_ok), ("calibration", cal_ok)) if not ok]
    return "RETUNE: PASS" if not failed else f"RETUNE: FAIL ({' and '.join(failed)})"


def build_retune_report(d, base, sims, data_lines=()) -> str:
    rows = rule1_rows(d)
    r = rows[rows.season == INFO].iloc[0]
    new = d[d.season == INFO]
    cal = calibration_checks(new.p_model, new.y)
    ll_ok = bool(r.ll_model < r.ll_home and r.ll_model < r.ll_frozen)
    bins = bins_table(new.p_model, new.y)
    L = ["# Phase 3 retune grade: 2026-27 to date", "", f"**{retune_verdict(ll_ok, cal['passed'])}**", "",
         "The one retune allowed by D42, as planned in D43. It is judged on 2026-27 games played so far, with "
         "two tests: log loss lower than both baselines, and both calibration checks passed. The 2026-27 sample is "
         "small (Ryne accepted this), so a result either way is weak evidence. The bootstrap is shown but does not "
         "decide.", "", f"Each game was simulated {sims:,} times. Model version: {hr.model_version()}.", "",
         *data_lines, "## What the numbers mean",
         "- **Log loss**: how good the win chances are; lower is better (0.693 = a coin flip).",
         f"- **Home rate** baseline: every game gets {base:.1%}. **Frozen** baseline: same model, ratings never "
         "update during the season. Both use today's settings, including the overtime edge and the shrink.",
         "- **Share better** (bootstrap): how often the model still wins when the games are re-drawn 10,000 "
         "times. Reported only.", "",
         "## Log loss", "", "| Season | Status | Games | Model | Home rate | Frozen | Share better vs home rate | "
         "Share better vs frozen |", "|---|---|---|---|---|---|---|---|"]
    for x in rows.itertuples():
        st = "graded (small sample)" if x.season == INFO else "seen"
        L.append(f"| {settings.season_label(x.season)} | {st} | {x.games:,} | {x.ll_model:.4f} | {x.ll_home:.4f} | "
                 f"{x.ll_frozen:.4f} | {x.share_home:.1%} | {x.share_frozen:.1%} |")
    L += ["", f"Log loss test (2026-27): **{_ok(ll_ok)}**.", "",
          f"## Calibration on 2026-27 alone ({len(new):,} games)", "",
          f"- Slope: {cal['slope']:.3f} (95% range {cal['slope_low']:.3f} to {cal['slope_high']:.3f}): "
          f"**{_ok(cal['slope_ok'])}**.",
          f"- Level: z = {cal['level_z']:.2f}: **{_ok(cal['level_ok'])}**.",
          f"- Calibration test: **{_ok(cal['passed'])}**.", "", "### 5-point bins (shown, not judged)", "",
          "| Predicted | Games | Average predicted | Actual home-win share | Gap | Luck band | Inside luck band? |",
          "|---|---|---|---|---|---|---|",
          *[f"| {b.low:.2f} - {b.high:.2f} | {b.games:,} | {b.avg_predicted:.3f} | {b.actual:.3f} | {b.gap:+.3f} | "
            f"±{b.luck_band:.3f} | {'yes' if abs(b.gap) <= b.luck_band else 'no'} |" for b in bins.itertuples()]]
    L += ["", f"## Not graded, known biased (D41): {settings.season_label(INFO)}", "",
          "These come from the same simulation but are known to be off (D41), so they are shown, not judged.", "",
          *not_graded(new), ""]
    return "\n".join(L)


def _score_retune(sims, seed):
    """Retuned model (current repo params, shrink if in sim.json) vs baselines on 2025-26 and 2026-27."""
    games, tg, gg, _ = load_holdout_inputs()
    problems = guard_problems(games)
    if problems:
        raise ValueError("inputs incomplete: " + "; ".join(problems))
    if not (games.season == INFO).any():
        raise ValueError("no 2026-27 games to grade the retune on")
    params, sim = RatingParams.load(), hr.load_sim()
    seasons = [GRADED, INFO]
    new = hr.predict(games, tg, gg, params, sim, sims, seed, seasons=seasons, unlock=True)
    frozen = pd.concat([frozen_predictions(games, tg, gg, params, sim, s, sims, seed + 100 * (s - 2000))
                        for s in seasons]).rename(columns={"p_home_win": "p_frozen"})
    dates = games.set_index("game_id").game_date
    new["p_home_win_raw"] = new.p_home_win
    new["p_home_win"] = shrink_probs(new.p_home_win, new.game_id.map(dates), sim)
    frozen["p_frozen"] = shrink_probs(frozen.p_frozen, frozen.game_id.map(dates), sim)
    base = home_rate(games)
    d = new.merge(games[["game_id", "home_goals", "away_goals", "home_win", "went_ot"]], on="game_id") \
        .merge(frozen, on="game_id")
    if len(d) != len(new):
        raise ValueError(f"{len(new) - len(d)} predicted games lost when joining results and the frozen baseline")
    d["p_model"], d["p_home"], d["y"] = d.p_home_win, base, d.home_win.astype(bool)
    data = ["## Data", *[f"- {settings.season_label(x)}: {(games.season == x).sum():,} games; missing starter in "
                         f"{missing_starter_share(games, x):.1%} of them." for x in seasons], ""]
    return build_retune_report(d, base, sims, data), new.merge(frozen, on="game_id").assign(p_home_rate=base)


def run(out: str, sims: int = 10_000, seed: int = 20261207, dry_run: bool = False, inputs_only: bool = False,
        retune: bool = False) -> int:
    folder = results_dir(out)
    try:
        once = settings.WORK_DIR / "holdout_predictions.parquet"
        if not (dry_run or inputs_only or retune) and once.exists():
            raise RuntimeError("the official 2025-26 scoring already ran (D42 allows one); "
                               "a retune is judged on 2026-27")
        if inputs_only:
            text, ok = inputs_report(load_holdout_inputs()[0])
            (folder / "report.md").write_text(text)
            return 0 if ok else 1
        if retune and not once.exists():
            raise RuntimeError("the official 2025-26 scoring has not run yet; --retune comes after it")
        report, holdout = _score_retune(sims, seed) if retune else _score(sims, seed, dry_run)
    except Exception as e:  # missing inputs or any error: say so in the report, exit 1
        traceback.print_exc()
        (folder / "report.md").write_text(f"# Phase 3 scoring\n\nFAILED: {type(e).__name__}: {e}\n")
        return 1
    if holdout is not None:
        name = "retune_predictions.parquet" if retune else "holdout_predictions.parquet"
        holdout.to_parquet(folder / name, index=False)
        settings.WORK_DIR.mkdir(parents=True, exist_ok=True)
        holdout.to_parquet(settings.WORK_DIR / name, index=False)
    (folder / "report.md").write_text(report)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    p.add_argument("--sims", type=int, default=10_000)
    p.add_argument("--seed", type=int, default=20261207)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--inputs-only", action="store_true", help="official loader + completeness check, no outcomes")
    p.add_argument("--retune", action="store_true", help="grade the retuned model on 2026-27 (D42/D43)")
    a = p.parse_args()
    if a.dry_run + a.inputs_only + a.retune > 1:
        p.error("--dry-run, --inputs-only and --retune cannot be combined")
    sys.exit(run(a.out, a.sims, a.seed, a.dry_run, a.inputs_only, a.retune))
