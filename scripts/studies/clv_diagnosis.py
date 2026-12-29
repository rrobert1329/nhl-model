"""Study D49: why is our closing-line value negative? Rebuilds the card's morning price for every game the card
priced (not only plays), lines it up with the market's morning and closing price, and runs the tests written in D49.
Usage: python -m scripts.studies.clv_diagnosis --out <folder>   (reads work/: team_games, goalie_games, goalie_log,
odds_log, bet_log, history_predictions, holdout_predictions)
"""
import argparse
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from nhl import settings
from nhl.settings import season_of
from nhl.card.odds import fair_and_best
from nhl.card.slate import today_rows
from nhl.engine.calibrate import _logit, shrink, shrink_probs
from nhl.engine.ratings import RatingParams, _norm_id, expected_goals
from nhl.engine.simulate import remove_en, simulate
from scripts.studies import results_dir
from scripts.studies.history_run import load_sim

CT = ZoneInfo("America/Chicago")
N_SIMS, SEED, BOOT, RNG = 10_000, 20261208, 2_000, 49   # fixed in D49


def slate_from_team_games(tg, day):
    """The day's games in slate shape, from team_games (the NHL API is not reachable from here). shortcut: assumes no
    neutral-site games, true for Dec 8-17 2026; pass a real slate if this is reused for a day with one."""
    g = tg[(pd.to_datetime(tg.game_date).dt.date == day) & tg.is_home.astype(bool) & ~tg.playoff.astype(bool)]
    return pd.DataFrame(dict(game_id=g.game_id.values, game_date=day, start_utc=pd.NaT, home=g.team.values,
                             away=g.opponent.values, season=g.season.values, neutral=False, venue=None, venue_tz=None))


def rebuild_prices(tg, gg, glog, params, sim, lag_days=0) -> pd.DataFrame:
    """Morning model price for every logged game, raw (no shrink) plus today's shrink and the no-stretch shrink.
    lag_days = 1 rebuilds what the card saw when the morning tables were missing yesterday's games."""
    raw_sim = {k: v for k, v in sim.items() if k != "shrink"}
    out = []
    for day in sorted(pd.to_datetime(glog.date).dt.date.unique()):
        sl = slate_from_team_games(tg, day)
        st = glog[pd.to_datetime(glog.date).dt.date == day][["game_id", "team", "goalie_id"]]
        sl = sl[sl.game_id.isin(st.game_id)]
        if sl.empty:
            continue
        cut = day - pd.Timedelta(days=lag_days)
        t0, g0 = tg[pd.to_datetime(tg.game_date).dt.date < cut], gg[pd.to_datetime(gg.game_date).dt.date < cut]
        rows = today_rows(sl, st, t0)
        known = {_norm_id(x) for x in g0.goalie_id[~g0.game_id.isin(t0.game_id[t0.playoff.astype(bool)])].dropna()}
        for s in ("home", "away"):
            rows[f"{s}_starter_id"] = rows[f"{s}_starter_id"].where(rows[f"{s}_starter_id"].map(_norm_id).isin(known), pd.NA)
        xg = expected_goals(rows, t0, g0, params, unlock_locked=True)  # the simulator, which priced the card until D55
        p = simulate(remove_en(xg.home_xg, sim), remove_en(xg.away_xg, sim), raw_sim, N_SIMS, SEED).p_home_win
        out.append(rows[["game_id", "game_date", "home", "away"]].assign(p_sim=p))
    df = pd.concat(out, ignore_index=True)
    sh = sim["shrink"]
    df["p_late"] = shrink_probs(df.p_sim, df.game_date, sim)
    df["p_raw"] = shrink_probs(df.p_sim, df.game_date, {"shrink": {**sh, "s_late": 1.0}})
    return df


def market_open_close(odds) -> pd.DataFrame:
    """Per odds-feed game: fair home chance at the first snapshot on/after 10:00 UTC of its Central day (open) and at
    the last snapshot before the start (close)."""
    odds = odds.assign(t=pd.to_datetime(odds.taken_at, utc=True), start=pd.to_datetime(odds.commence_utc, utc=True))
    rows = []
    for game, g in odds.groupby("game"):
        start = g.start.iloc[0]
        day = start.tz_convert(CT).date()
        opens = g[(g.t >= pd.Timestamp(day, tz="UTC") + pd.Timedelta(hours=10)) & (g.t < start)]
        if opens.empty:
            continue
        t_open, t_close = opens.t.min(), g.t[g.t < start].max()
        if t_close <= t_open:
            continue
        fo, fc = (fair_and_best(g[g.t == t].drop(columns=["t", "start"])).iloc[0] for t in (t_open, t_close))
        rows.append(dict(game=game, day=day, home=g.home.iloc[0], away=g.away.iloc[0], open=fo.fair_home,
                         open_src=fo.fair_source, close=fc.fair_home, close_src=fc.fair_source,
                         best_home=fo.best_home_price, best_away=fo.best_away_price))
    return pd.DataFrame(rows)


def ols_slope(x, y, intercept=True):
    X = np.column_stack([np.ones_like(x), x]) if intercept else x[:, None]
    return np.linalg.lstsq(X, y, rcond=None)[0][-1]


def boot(f, n, seed=RNG):
    """2.5% and 97.5% of f(index sample) over BOOT resamples of games."""
    r = np.random.default_rng(seed)
    v = np.array([f(r.integers(0, n, n)) for _ in range(BOOT)])
    return np.nanpercentile(v, [2.5, 97.5])


def xg_share_change(tg, day, season) -> dict:
    """Per team: this season's xG share before `day` minus last season's full regular-season xG share."""
    reg = tg[~tg.playoff.astype(bool)]

    def share(d):
        s = d.groupby("team")[["xg_for", "xg_against"]].sum()
        return s.xg_for / (s.xg_for + s.xg_against)
    now = share(reg[(reg.season == season) & (pd.to_datetime(reg.game_date).dt.date < day)])
    last = share(reg[reg.season == season - 1])
    return (now - last).to_dict()


def logloss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _am_dec(a):
    return 1 + (a / 100 if a > 0 else 100 / -a)


def tests_a_to_d(d, tg, h, sim, label):
    """Tests A-D of D49 on one version of the model price (columns p_late, p_raw). Returns report lines."""
    d, L, n = d.copy(), [f"# Tests A-D on {label}", ""], len(d)
    lo, lc, lm, lr = (_logit(d[c].to_numpy()) for c in ("open", "close", "p_late", "p_raw"))
    # Test A
    x, y = lm - lo, lc - lo
    b = ols_slope(x, y)
    ci = boot(lambda i: ols_slope(x[i], y[i]), n)
    verdict = ("no verdict (under 50 games)" if n < 50 else "model adds information" if ci[0] > 0
               else "worse than nothing" if ci[1] < 0 else "no evidence the model adds anything beyond the morning price")
    L += ["## Test A (primary): does the market move toward the model?",
          f"Slope b = {b:.3f} (95% range {ci[0]:.3f} to {ci[1]:.3f}). **{verdict}**.",
          f"Mean |gap| model vs open: {np.mean(np.abs(d.p_late - d.open)) * 100:.1f} points; mean |move| open to close: "
          f"{np.mean(np.abs(d.close - d.open)) * 100:.1f} points.", ""]

    # Test B
    L += ["## Test B: is the model more spread out than the market?"]
    kk = {}
    for name, lp in (("p_late (s_late 1.151, today)", lm), ("p_raw (s_late 1.0)", lr)):
        k = ols_slope(lc - h, lp - h, intercept=False)
        kci = boot(lambda i: ols_slope((lc - h)[i], (lp - h)[i], intercept=False), n)
        kk[name] = (k, kci)
        L += [f"- {name}: k = {k:.3f} (95% range {kci[0]:.3f} to {kci[1]:.3f})"]
    k_late, kci_late = kk["p_late (s_late 1.151, today)"]
    k_raw = kk["p_raw (s_late 1.0)"][0]
    stretch_cause = kci_late[0] > 1
    L += [f"Stretch is a cause (k for p_late entirely above 1): **{'YES' if stretch_cause else 'NO'}**. "
          f"s_late that would give k = 1 (information only): {sim['shrink']['s_late'] / k_late:.3f}", ""]

    # Test C
    cache = {}
    vals = []
    for r in d.itertuples():
        key = (r.day, season_of(r.day))
        if key not in cache:
            cache[key] = xg_share_change(tg, r.day, key[1])
        c = cache[key]
        vals.append(c.get(r.home, np.nan) - c.get(r.away, np.nan))
    d["form_change"] = vals
    gap_c = (d.p_late - d.close).to_numpy()
    ok = ~np.isnan(d.form_change.to_numpy())
    fc, gc = d.form_change.to_numpy()[ok], gap_c[ok]
    r_c = np.corrcoef(fc, gc)[0, 1]
    rci = boot(lambda i: np.corrcoef(fc[i], gc[i])[0, 1], len(fc))
    vc = ("carryover is a cause" if r_c <= -0.25 and rci[1] < 0 else "not a cause" if abs(r_c) < 0.15 else "unclear")
    L += ["## Test C: December carryover",
          f"r(form change, model - close) = {r_c:.3f} (95% range {rci[0]:.3f} to {rci[1]:.3f}), {len(fc)} games. **{vc}**.", ""]

    # Test D (report only)
    d["side"] = np.where(d.p_late >= d.open, "home", "away")
    sgn = np.where(d.side == "home", 1, -1)
    d["gap_side"] = sgn * (d.p_late - d.open)
    d["move_side"] = sgn * (d.close - d.open)
    price = np.where(d.side == "home", d.best_home, d.best_away).astype(float)
    p_close_side = np.where(d.side == "home", d.close, 1 - d.close)
    d["clv_side"] = [p * _am_dec(a) - 1 if not np.isnan(a) else np.nan for p, a in zip(p_close_side, price)]
    d["gap_third"] = pd.qcut(d.gap_side, 3, labels=["small", "middle", "big"])
    t = d.groupby("gap_third", observed=True).agg(games=("game_id", "size"), mean_gap=("gap_side", "mean"),
                                                  mean_move_toward_us=("move_side", "mean"), mean_clv=("clv_side", "mean"))
    L += ["## Test D (report only): selection by gap size (model-preferred side of every game, best US price at the open)",
          (t * [1, 100, 100, 100]).round(2).to_string(), ""]
    return L, stretch_cause, k_late, k_raw, d


def run(out: str) -> int:
    folder, L = results_dir(out), ["# CLV diagnosis (D49)", ""]
    W = settings.WORK_DIR
    tg, gg = pd.read_parquet(W / "team_games.parquet"), pd.read_parquet(W / "goalie_games.parquet")
    glog, odds, bets = (pd.read_parquet(W / f) for f in ("goalie_log.parquet", "odds_log.parquet", "bet_log.parquet"))
    params, sim = RatingParams.load(), load_sim()
    h = _logit(sim["shrink"]["home_rate"])

    fresh = rebuild_prices(tg, gg, glog, params, sim, lag_days=0)
    stale = rebuild_prices(tg, gg, glog, params, sim, lag_days=1)
    # D49 amendment: the card saw tables missing last night's games, except Dec 8 (run by hand in the afternoon)
    first = pd.to_datetime(fresh.game_date).dt.date == pd.Timestamp("2026-12-08").date()
    px = pd.concat([fresh[first], stale[~stale.game_id.isin(fresh.game_id[first])]], ignore_index=True)
    px = px.merge(fresh[["game_id", "p_late", "p_raw"]].rename(columns={"p_late": "p_late_fresh", "p_raw": "p_raw_fresh"}),
                  on="game_id")
    px.to_parquet(folder / "rebuilt_prices.parquet", index=False)
    chk = bets.merge(px, on="game_id")
    chk["p_rebuilt"] = np.where(chk.side == "home", chk.p_late, 1 - chk.p_late)
    diff = (chk.p_rebuilt - chk.p_model).abs()
    L += [f"Sanity: rebuilt card price vs logged p_model on {len(chk)} plays: max diff {diff.max():.4f}, mean {diff.mean():.4f}"]
    if diff.max() > 0.02:
        L += ["**STOP (D49): rebuilt prices do not match the card within 0.02.**",
              chk[["date", "team", "p_model", "p_rebuilt"]].to_string(index=False)]
        (folder / "report.md").write_text("\n".join(L))
        print("\n".join(L))
        return 1

    mk = market_open_close(odds)
    d = px.assign(day=pd.to_datetime(px.game_date).dt.date).merge(mk, on=["day", "home", "away"])
    res = tg[tg.is_home.astype(bool)][["game_id", "goals_for", "goals_against"]]
    d = d.merge(res, on="game_id", how="left")
    d["home_win"] = (d.goals_for > d.goals_against).astype(float).where(d.goals_for.notna())
    L += [f"Games with a model price, an open and a later close: {len(d)} (open from Pinnacle {(d.open_src == 'pinnacle').sum()}, "
          f"close from Pinnacle {(d.close_src == 'pinnacle').sum()})", ""]
    la, stretch_cause, k_late, k_raw, d = tests_a_to_d(d, tg, h, sim, "the card's price")
    lf, *_ = tests_a_to_d(d.assign(p_late=d.p_late_fresh, p_raw=d.p_raw_fresh), tg, h, sim,
                          "fresh price (full tables), REPORT ONLY")
    L += la + lf

    # Test F
    played = set(zip(pd.to_datetime(tg.game_date).dt.date, tg.team))
    y = d.day - pd.Timedelta(days=1)
    b2b = np.array([(yy, hh) in played or (yy, aa) in played for yy, hh, aa in zip(y, d.home, d.away)])
    lc_ = _logit(d.close.to_numpy())
    gap_card = np.abs(_logit(d.p_late.to_numpy()) - lc_)[b2b]
    gap_fresh = np.abs(_logit(d.p_late_fresh.to_numpy()) - lc_)[b2b]
    dd = gap_card - gap_fresh
    fci = boot(lambda i: dd[i].mean(), len(dd))
    L += ["## Test F: did the stale tables cost us? (games where either team played the day before)",
          f"{len(dd)} games. Mean distance to the close (log-odds): card {gap_card.mean():.3f}, fresh {gap_fresh.mean():.3f}; "
          f"difference {dd.mean():.3f} (95% range {fci[0]:.3f} to {fci[1]:.3f}). "
          f"**{'The stale tables cost us' if fci[0] > 0 else 'Not shown'}**.",
          f"Same on the other {(~b2b).sum()} games: card {np.abs(_logit(d.p_late.to_numpy()) - lc_)[~b2b].mean():.3f}, "
          f"fresh {np.abs(_logit(d.p_late_fresh.to_numpy()) - lc_)[~b2b].mean():.3f}.", ""]


    # Test E (report only)
    s = bets[bets.result.isin(["win", "loss"])].copy()
    s["fav"] = np.where(s.american < 0, "favourite", "underdog")
    s["model_bin"] = pd.cut(s.p_model, [0, .45, .55, .65, 1], labels=["<45", "45-55", "55-65", "65+"])
    s["gap"] = s.p_model - s.p_fair

    def tab(by):
        return s.groupby(by, observed=True).agg(plays=("team", "size"), won=("result", lambda r: (r == "win").sum()),
                                                units=("units", "sum"), mean_clv_pct=("clv", lambda c: c.mean() * 100),
                                                with_clv=("clv", "count"), mean_gap_pts=("gap", lambda g: g.mean() * 100)).round(2)
    d["mkt_bin"] = pd.cut(d.close, [0, .4, .5, .6, 1], labels=["<40", "40-50", "50-60", "60+"])
    e2 = d.groupby("mkt_bin", observed=True).agg(games=("game_id", "size"),
                                                 mean_gap_home_pts=("close", lambda c: (d.loc[c.index, "p_late"] - c).mean() * 100),
                                                 home_won=("home_win", "mean")).round(3)
    L += ["## Test E (report only): favourites",
          f"Settled plays: {len(s)}.", "By price:", tab("fav").to_string(), "", "By model chance:", tab("model_bin").to_string(), "",
          "All games, model minus close (home side) by the market's home chance:", e2.to_string(), ""]

    # Card change rule (only s_late 1.151 -> 1.0)
    hist = pd.read_parquet(W / "history_predictions.parquet")
    hold = pd.read_parquet(W / "holdout_predictions.parquet")
    outcome = res.assign(y=(res.goals_for > res.goals_against).astype(float))[["game_id", "y"]].drop_duplicates("game_id")
    L += ["## Card change rule (s_late 1.151 -> 1.0)"]
    lls = []
    for name, f in (("2023-24 Dec-Apr (history)", hist[hist.season.isin([2023, 2024])]),
                    ("2025-26 + 2026-27 Dec-Apr (holdout)", hold)):
        f = f.merge(outcome, on="game_id")
        f = f[~pd.to_datetime(f.game_date).dt.month.isin([10, 11])]
        pr = f.p_home_win.to_numpy()
        a, bb = (logloss(shrink(pr, s_, sim["shrink"]["home_rate"]), f.y.to_numpy()) for s_ in (sim["shrink"]["s_late"], 1.0))
        lls.append(bb - a)
        L += [f"- {name}: {len(f)} games, log loss s_late 1.151 = {a:.5f}, s_late 1.0 = {bb:.5f} (change {bb - a:+.5f})"]
    change = stretch_cause and abs(k_raw - 1) < abs(k_late - 1) and all(x <= 0.0005 for x in lls)
    L += [f"**Change the card: {'YES' if change else 'NO'}** (needs Test B cause, k_raw closer to 1, and both log-loss "
          "changes <= +0.0005).", ""]

    d.to_parquet(folder / "games.parquet", index=False)
    (folder / "report.md").write_text("\n".join(L))
    print("\n".join(L))
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    raise SystemExit(run(ap.parse_args().out))


if __name__ == "__main__":
    main()
