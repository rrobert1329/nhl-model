"""Study: information-only diagnostics before the one retune (D43, step 0). Decides nothing. Shows log loss for
regulation vs overtime/shootout games, calibration slope by season and by month group, and a carryover x prior grid.
Only seasons 2015-2025 are used; 2026-27 rows are dropped the moment they are read.
Usage: python -m scripts.studies.retune_diagnostics --out <folder>
"""
import argparse
import sys
import traceback
from dataclasses import replace

import numpy as np
import pandas as pd

from nhl import settings
from nhl.engine.ratings import RatingParams
from nhl.grade import calibration_checks, log_loss
from scripts.studies import results_dir
from scripts.studies import score_holdout as sh
from scripts.studies.tune_ratings import TUNE_FIRST, TUNE_LAST, score

LAST = sh.GRADED                       # 2025 = 2025-26; later seasons are never used
CARRY = [0.5, 0.6, 0.7, 0.8, 0.9, 0.9998]   # 0.9998 = today's carryover
PRIORS = [10, 25, 50, 100]
PERIODS = [("2015-2022", TUNE_FIRST, TUNE_LAST), ("2023-2025", TUNE_LAST + 1, LAST)]


def predictions(hist, hold) -> pd.DataFrame:
    """History (2015-2024) plus the holdout file's 2025 rows. Rows of 2026 or later are dropped right here."""
    hold = hold[hold.season <= LAST]
    hist = hist[hist.season <= LAST]
    return pd.concat([hist[["game_id", "season", "p_home_win"]], hold[["game_id", "season", "p_home_win"]]],
                     ignore_index=True)


def month_group(game_date) -> pd.Series:
    m = pd.to_datetime(pd.Series(game_date)).dt.month
    return m.isin([10, 11]).map({True: "Oct-Nov", False: "Dec-Apr"})


def frame(pred, games) -> pd.DataFrame:
    """Predictions joined to outcomes: y (home win), ot (reached overtime), month group."""
    g = games[games.season <= LAST][["game_id", "home_win", "went_ot", "game_date"]]
    d = pred.merge(g, on="game_id")
    if len(d) != len(pred):
        raise ValueError(f"{len(pred) - len(d)} predicted games have no result")
    d["y"] = d.home_win.astype(bool)
    d["ot"] = d.went_ot.astype("boolean")
    d["month_group"] = month_group(d.game_date).to_numpy()
    return d


def ot_table(d) -> pd.DataFrame:
    """Per season: games and log loss for regulation-decided vs overtime/shootout games (games with no known
    period are left out of both)."""
    rows = []
    for s, x in d.groupby("season"):
        reg, ot = x[x.ot == False], x[x.ot == True]  # noqa: E712 (pandas nullable booleans)
        rows.append(dict(season=s, n_reg=len(reg), ll_reg=log_loss(reg.p_home_win, reg.y) if len(reg) else np.nan,
                         n_ot=len(ot), ll_ot=log_loss(ot.p_home_win, ot.y) if len(ot) else np.nan))
    return pd.DataFrame(rows)


def _slope(x) -> dict:
    c = calibration_checks(x.p_home_win, x.y)
    return dict(games=len(x), slope=c["slope"], low=c["slope_low"], high=c["slope_high"])


def slope_tables(d) -> dict:
    """Calibration slope per season, and pooled per period x month group."""
    by_season = pd.DataFrame([dict(season=s, **_slope(x)) for s, x in d.groupby("season")])
    pooled = pd.DataFrame([dict(period=name, month_group=m, **_slope(x))
                           for name, a, b in PERIODS for m, x in d[d.season.between(a, b)].groupby("month_group")])
    return dict(season=by_season, pooled=pooled)


def grid(games, tg, gg, params) -> pd.DataFrame:
    """Tuning log loss 2015-2022 (analytic, as tune_ratings.score) for every carryover x prior_games pair."""
    return pd.DataFrame([dict(carryover=c, prior_games=p,
                              log_loss=score(games, tg, gg, replace(params, carryover=c, prior_games=p),
                                             TUNE_FIRST, TUNE_LAST))
                         for c in CARRY for p in PRIORS])


def _table(df, fmt) -> list:
    L = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    return L + ["| " + " | ".join(fmt.get(c, str)(v) for c, v in zip(df.columns, r)) + " |"
                for r in df.itertuples(index=False)]


def build_report(d, cells, params) -> str:
    ot, sl = ot_table(d), slope_tables(d)
    f4, f3 = (lambda v: f"{v:.4f}"), (lambda v: f"{v:.3f}")
    lab = lambda v: settings.season_label(int(v))
    pv = cells.pivot(index="carryover", columns="prior_games", values="log_loss")
    grid_rows = [f"| {c}{' (today)' if abs(c - params.carryover) < 5e-4 else ''} | "
                 + " | ".join(f"{pv.loc[c, p]:.4f}" for p in PRIORS) + " |" for c in CARRY]
    return "\n".join([
        "# Retune diagnostics", "", "**This study is information only (D43).** Nothing here decides anything. Seasons 2015-16 to "
        "2025-26 only (all already seen); no later game is used.", "",
        "## 1. Log loss: regulation vs overtime/shootout games (lower is better; 0.693 = coin flip)", "",
        *_table(ot.assign(season=ot.season.map(lab)), dict(ll_reg=f4, ll_ot=f4)), "",
        "## 2. Calibration slope (1 = honest; below 1 = overconfident). 95% range beside it.", "",
        "### By season", "", *_table(sl["season"].assign(season=sl["season"].season.map(lab)),
                                      dict(slope=f3, low=f3, high=f3)), "",
        "### Pooled, by month group (Oct-Nov vs Dec-Apr)", "",
        *_table(sl["pooled"], dict(slope=f3, low=f3, high=f3)), "",
        "## 3. Tuning log loss 2015-2022 by carryover and prior games (other settings from ratings.json)", "",
        f"Today: carryover {params.carryover:.4f}, prior_games {params.prior_games:.1f}. "
        "The 0.9998 row is today's carryover.", "",
        "| carryover \\ prior_games | " + " | ".join(map(str, PRIORS)) + " |", "|---|" + "---|" * len(PRIORS),
        *grid_rows, ""])


def run(out: str) -> int:
    folder = results_dir(out)
    try:
        hist_path, hold_path = (settings.WORK_DIR / f"{n}_predictions.parquet" for n in ("history", "holdout"))
        missing = [str(p) for p in (hist_path, hold_path) if not p.exists()]
        if missing:
            raise FileNotFoundError("missing input files: " + ", ".join(missing))
        pred = predictions(pd.read_parquet(hist_path), pd.read_parquet(hold_path))
        games, tg, gg, _ = sh.load_holdout_inputs()
        games, tg, gg = games[games.season <= LAST], tg[tg.season <= LAST], gg[gg.season <= LAST]
        params = RatingParams.load()
        report = build_report(frame(pred, games), grid(games, tg, gg, params), params)
    except Exception as e:  # say so in the report, exit 1
        traceback.print_exc()
        (folder / "report.md").write_text(f"# Retune diagnostics\n\nFAILED: {type(e).__name__}: {e}\n")
        return 1
    (folder / "report.md").write_text(report)
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True)
    sys.exit(run(p.parse_args().out))
