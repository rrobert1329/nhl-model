"""Study D64: is the pure rating model or Pinnacle's no-vig price closer to real win rates (games from Dec 8 2026), and
is blending the model toward the market warranted? Rebuilds the model's morning price (D49's code) and applies D64.
Usage: python -m scripts.studies.pinnacle_test --out <folder>   (reads work/: team_games, goalie_games, goalie_log,
odds_log, results; raw/results_history)
"""
import argparse

import numpy as np
import pandas as pd

from nhl import settings
from nhl.engine.calibrate import _logit
from nhl.engine.ratings import RatingParams
from scripts.studies import results_dir
from scripts.studies.clv_diagnosis import logloss, market_open_close, rebuild_prices
from scripts.studies.edge_shrink import slope_result
from scripts.studies.history_run import load_sim

FIRST, MIN_GAMES, BOOT, SEED = "2026-12-08", 150, 2_000, 64   # fixed in D64 (amendment: no end date)
BINS, LABELS = [0, 0.02, 0.04, 0.06, 1], ["0-2", "2-4", "4-6", "6+"]


def bins_table(d: pd.DataFrame, market: str) -> pd.DataFrame:
    """Per gap bin, on the side the model rates higher than the market: means and the real win rate."""
    home = d.p_late >= d[market]
    side = pd.DataFrame(dict(model=np.where(home, d.p_late, 1 - d.p_late), pin=np.where(home, d[market], 1 - d[market]),
                             won=np.where(home, d.home_win, 1 - d.home_win)))
    side["bin"] = pd.cut(side.model - side.pin, BINS, labels=LABELS, include_lowest=True)
    t = side.groupby("bin", observed=True).agg(games=("won", "size"), model=("model", "mean"), pinnacle=("pin", "mean"),
                                              real=("won", "mean"))
    t["closer"] = np.where((t.model - t.real).abs() < (t.pinnacle - t.real).abs(), "model", "Pinnacle")
    return t


def verdict(lo: float, hi: float) -> str:
    if hi < 1:
        return "blending toward the market is warranted"
    return "the model beats Pinnacle; no blend" if lo > 1 else "not shown"


def measure(d: pd.DataFrame, market: str) -> dict:
    """w and the log-loss difference (model - Pinnacle), each with a 95% range over resampled game days."""
    mk, gap, y = _logit(d[market].to_numpy()), _logit(d.p_late.to_numpy()) - _logit(d[market].to_numpy()), d.home_win.to_numpy(float)
    pm, pp = d.p_late.to_numpy(), d[market].to_numpy()
    f = lambda i: (slope_result(gap[i], mk[i], y[i]), logloss(pm[i], y[i]) - logloss(pp[i], y[i]))
    groups = list(pd.Series(np.arange(len(d))).groupby(d.day.to_numpy()).indices.values())
    r = np.random.default_rng(SEED)
    b = np.array([f(np.concatenate([groups[k] for k in r.integers(0, len(groups), len(groups))])) for _ in range(BOOT)])
    v, (lo, hi) = f(np.arange(len(d))), np.percentile(b, [2.5, 97.5], axis=0)
    return dict(n=len(d), w=(v[0], lo[0], hi[0]), dll=(v[1], lo[1], hi[1]), ll_model=logloss(pm, y), ll_pin=logloss(pp, y))


def section(d, market, title) -> list:
    m = measure(d, market)
    w, lo, hi = m["w"]
    return [f"## {title}", f"{m['n']} games.", "", bins_table(d, market).round(3).to_string(), "",
            f"w = {w:.2f} (95% range {lo:.2f} to {hi:.2f}): **{verdict(lo, hi)}**; weight to give the model "
            f"{0.0 if hi < 0 else min(max(w, 0.0), 1.0):.2f}.",
            f"Log loss: model {m['ll_model']:.4f}, Pinnacle {m['ll_pin']:.4f}; model minus Pinnacle {m['dll'][0]:+.4f} "
            f"(95% range {m['dll'][1]:+.4f} to {m['dll'][2]:+.4f}).", ""]


def run(out: str) -> int:
    folder, W = results_dir(out), settings.WORK_DIR
    tg, gg, glog, odds = (pd.read_parquet(W / f"{f}.parquet") for f in ("team_games", "goalie_games", "goalie_log", "odds_log"))
    day = pd.to_datetime(glog.date).dt.date
    glog = glog[day >= pd.Timestamp(FIRST).date()]  # games not yet finished drop out at the results merge
    res = pd.read_parquet(settings.RAW_DIR / "results_history.parquet")
    new = pd.read_parquet(W / "results.parquet")
    res = pd.concat([res, new[~new.game_id.isin(res.game_id)]], ignore_index=True)
    res = res.assign(home_win=(res.home_goals > res.away_goals).astype(float))[["game_id", "home_win"]]  # NHL scores count the shootout goal

    px = rebuild_prices(tg, gg, glog, RatingParams.load(), load_sim(), lag_days=0)
    mk = market_open_close(odds)
    d = px.assign(day=pd.to_datetime(px.game_date).dt.date).merge(mk, on=["day", "home", "away"]).merge(res, on="game_id")
    L = ["# Model vs Pinnacle (D64)", "",
         f"Model prices rebuilt: {len(px)}; with a market open and a result: {len(d)}; "
         f"open from Pinnacle: {(d.open_src == 'pinnacle').sum()}; close from Pinnacle: {(d.close_src == 'pinnacle').sum()}.", ""]
    d.to_parquet(folder / "games.parquet", index=False)
    op = d[d.open_src == "pinnacle"]
    if len(op) < MIN_GAMES:
        L += [f"**No verdict (D64): {len(op)} games, fewer than {MIN_GAMES}.**"]
    else:
        L += section(op, "open", "Pinnacle's morning price (decides)")
        cl = d[d.close_src == "pinnacle"]
        L += section(cl, "close", "Pinnacle's last price before the start (report only)") if len(cl) >= MIN_GAMES else \
            [f"Close (report only): {len(cl)} games, too few."]
    (folder / "report.md").write_text("\n".join(L))
    print("\n".join(L))
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    raise SystemExit(run(ap.parse_args().out))


if __name__ == "__main__":
    main()
