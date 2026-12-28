"""Study: builds the score-first model (D54). The first run fits each piece on 2015-2022, keeps or drops it on the written
rule with 2023-2024 as the check, and writes score.json plus report.md. It never loads 2025-26.
--market <file> compares with the closing line afterwards (yardstick only; the lines never touch a setting).
--holdout then scores the committed score.json on 2025-26 once (2026-27 to date shown beside it) and says PASS or FAIL.
Usage: python -m scripts.studies.score_model --out <folder> [--holdout | --market <file>]
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.interpolate import BSpline, make_interp_spline
from scipy.optimize import minimize, minimize_scalar

from nhl import settings
from nhl.engine import scoretable as st
from nhl.engine.calibrate import shrink_probs
from nhl.engine.latergame import fit_pulls_by_goal, fit_time_bands
from nhl.engine.ratings import RatingParams, expected_goals
from nhl.grade import bootstrap_share_better, calibration_checks, log_loss
from scripts.studies import history_run as hr
from scripts.studies import results_dir
from scripts.studies.fit_latergame import real_en_games
from scripts.studies.tune_ratings import CHECK_FIRST, CHECK_LAST, TUNE_FIRST, TUNE_LAST

BAR = 0.0005           # D25 / D54 keep rule
HOLDOUT, INFO = 2025, 2026
REPORT = Path(__file__).resolve().parents[2] / "docs" / "score_model_report.md"  # its existence = holdout already scored
SIGMAS, KS = (0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30), (10, 20, 40, 80)
LOG_GRID = np.linspace(np.log(0.25), np.log(16), 45)


def lattice(sim):
    """A fast stand-in for regulation_table: exact tables on a grid of scoring rates, smooth curves in between."""
    r = np.exp(LOG_GRID)
    n = len(r)
    exact = st.regulation_table(np.repeat(r, n), np.tile(r, n), sim).reshape(n, n, -1)
    knots = make_interp_spline(LOG_GRID, np.eye(n), k=3)
    coef = make_interp_spline(LOG_GRID, exact, k=3).c                                    # home direction
    coef = make_interp_spline(LOG_GRID, coef.transpose(1, 0, 2), k=3).c                  # away direction: away, home, cell

    def basis(x):
        x = np.log(np.asarray(x, float))
        if x.min() < LOG_GRID[0] or x.max() > LOG_GRID[-1]:
            raise ValueError("scoring rate outside the grid")
        d = BSpline.design_matrix(x, knots.t, 3).tocsr()
        return d.indices.reshape(-1, 4), d.data.reshape(-1, 4)

    def table(h, a, _sim=None):
        (ih, wh), (ia, wa) = basis(h), basis(a)
        out = np.zeros((len(ih), coef.shape[2]))
        for i in range(4):
            for j in range(4):
                out += (wh[:, i] * wa[:, j])[:, None] * coef[ia[:, j], ih[:, i]]
        return np.maximum(out, 0).reshape(-1, st.N, st.N)
    return table


def season_games_played(games) -> pd.DataFrame:
    """Each team's regular-season games before this one, this season (games sorted by date)."""
    long = pd.concat([games[["game_id", "season", "game_date", s]].rename(columns={s: "team"}).assign(side=s)
                      for s in ("home", "away")]).sort_values(["game_date", "game_id"], kind="stable")
    long["n"] = long.groupby(["season", "team"]).cumcount()
    return long.pivot(index="game_id", columns="side", values="n")


def prepare(games, tg, gg, params, seasons, unlock=False) -> pd.DataFrame:
    """Expected goals, league level, games played and the real 60-minute score, one row per game."""
    g = games[games.season.isin(seasons)]
    d = expected_goals(g, tg, gg, params, unlock_locked=unlock).reset_index(drop=True)
    if d[["home_xg", "away_xg", "league_goals"]].isna().any().any():
        raise ValueError("games without expected goals")
    if d.last_period.isna().any():
        raise ValueError("games without a known ending (regulation, overtime or shootout)")
    n = season_games_played(g)
    d["home_n"], d["away_n"] = d.game_id.map(n.home), d.game_id.map(n.away)
    tied = d.last_period.isin(["OT", "SO"])
    if (tied & ((d.home_goals - d.away_goals).abs() != 1)).any():
        raise ValueError("an overtime game not decided by one goal")
    low = np.minimum(d.home_goals, d.away_goals)
    d["reg_h"], d["reg_a"] = d.home_goals.where(~tied, low).astype(int), d.away_goals.where(~tied, low).astype(int)
    if ((d.reg_h == d.reg_a) != tied).any():
        raise ValueError("a regulation game that ended tied")
    return d


def tables(d, sim, sp, table):
    """(60-minute tables, expected goals used) for every row of d."""
    h, a = st.adjusted_goals(d.home_xg, d.away_xg, d.league_goals, d.neutral, d.game_date, sim, sp,
                             RatingParams.load().home_ice)
    sd = st.rate_sd(d.home_n, d.away_n, sp)
    return st.price_tables(h, a, sd, sim, sp, table), h, a


def score_loss(p, d) -> np.ndarray:
    """-ln(chance given to the real 60-minute score), per game."""
    cell = p[np.arange(len(d)), np.minimum(d.reg_h, st.N - 1), np.minimum(d.reg_a, st.N - 1)]
    return -np.log(np.maximum(cell, 1e-9))


def result_loss(p, d) -> np.ndarray:
    """-ln(chance given to the real three-way regulation result), per game."""
    w = st.three_way(p)
    k = np.where(d.reg_h > d.reg_a, 0, np.where(d.reg_h == d.reg_a, 1, 2))
    return -np.log(w[np.arange(len(d)), k])


def measure(p, d) -> dict:
    tune = (d.season <= TUNE_LAST).to_numpy()
    s, r = score_loss(p, d), result_loss(p, d)
    return dict(score_tune=s[tune].mean(), score_check=s[~tune].mean(), res_tune=r[tune].mean(),
                res_check=r[~tune].mean(), ties_tune=st.three_way(p)[tune, 1].mean(),
                ties_check=st.three_way(p)[~tune, 1].mean())


def keep(new: dict, old: dict) -> bool:
    return bool(old["score_tune"] - new["score_tune"] >= BAR and new["score_check"] - old["score_check"] <= BAR
                and new["res_tune"] - old["res_tune"] <= BAR and new["res_check"] - old["res_check"] <= BAR)


def fit(games, tg, gg, shots, params, sim0, say=print):
    """Pieces A1, A3, A2, B, C, D in order. Returns (score.json contents, step rows, data, final tables)."""
    d = prepare(games, tg, gg, params, range(TUNE_FIRST, CHECK_LAST + 1))
    tune = (d.season <= TUNE_LAST).to_numpy()
    dt = d[tune]
    late, sp, sim, table = {}, dict(st.OFF), dict(sim0), lattice(sim0)
    now = measure(tables(d, sim, sp, table)[0], d)
    rows = [dict(piece="today's rules", setting="", kept=True, **now)]

    def step(name, setting, new, commit):
        nonlocal now
        ok = keep(new, now)
        rows.append(dict(piece=name, setting=setting, kept=ok, **new))
        say(name, setting, "KEPT" if ok else "dropped", {k: round(v, 5) for k, v in new.items()})
        if ok:
            now = new
            commit()

    # A1 then A3: late-game rates measured on the tuning shots
    ts = shots[shots.season <= TUNE_LAST]
    for name, part in (("A1 late-game rates by time", fit_time_bands(ts, st.BANDS)),
                       ("A3 empty-net goals not bunched", fit_pulls_by_goal(ts))):
        sim1, table1 = {**sim, **part}, lattice({**sim, **part})

        def use():
            nonlocal sim, table
            sim, table = sim1, table1
            late.update(part)
        step(name, "measured", measure(tables(d, sim1, sp, table1)[0], d), use)

    # A2: tie weight
    real = (dt.reg_h == dt.reg_a).to_numpy()
    if real.mean() - now["ties_tune"] > 0.005:
        base = st.three_way(tables(dt, sim, sp, table)[0])[:, 1]
        q = lambda w: w * base / (w * base + 1 - base)
        w = float(minimize_scalar(lambda w: -np.mean(np.where(real, np.log(q(w)), np.log(1 - q(w)))),
                                  bounds=(0.5, 2), method="bounded").x)
        new = {**sp, "tie": w}
        step("A2 tie weight", f"{w:.3f}", measure(tables(d, sim, new, table)[0], d), lambda: sp.update(new))

    # B: goal level and total
    loss = lambda s, x: score_loss(tables(x, sim, s, table)[0], x).mean()
    b = minimize(lambda v: loss({**sp, "total_level": v[0], "total_keep": v[1]}, dt), [1.0, 0.8], method="Nelder-Mead",
                 options=dict(xatol=1e-3, fatol=1e-7)).x
    new_b = {**sp, "total_level": float(b[0]), "total_keep": float(b[1])}
    step("B goal level and total", f"level {b[0]:.3f}, keep {b[1]:.3f}", measure(tables(d, sim, new_b, table)[0], d),
         lambda: sp.update(new_b))

    # C: rating uncertainty
    grid = {(s, k): loss({**sp, "sigma0": s, "sigma_k": float(k)}, dt) for s in SIGMAS for k in KS if s or k == KS[0]}
    (s0, k0) = min(grid, key=grid.get)
    new_c = {**sp, "sigma0": s0, "sigma_k": float(k0)}
    if s0:
        step("C rating uncertainty", f"spread {s0}, k {k0}", measure(tables(d, sim, new_c, table)[0], d),
             lambda: sp.update(new_c))
    else:
        rows.append(dict(piece="C rating uncertainty", setting="best spread is 0", kept=False, **now))

    # D: gap between the teams, early and late season
    g = minimize(lambda v: loss({**sp, "gap_early": v[0], "gap_late": v[1]}, dt), [0.85, 1.0], method="Nelder-Mead",
                 options=dict(xatol=1e-3, fatol=1e-7)).x
    new_d = {**sp, "gap_early": float(g[0]), "gap_late": float(g[1])}
    step("D gap between the teams", f"early {g[0]:.3f}, late {g[1]:.3f}", measure(tables(d, sim, new_d, table)[0], d),
         lambda: sp.update(new_d))
    out = {"_notes": "Score-first model (D54), fitted by the score_model study on 2015-2022, checked on 2023-2024. "
                     "late = settings that replace the same names in sim.json. Not used by the daily card.",
           "late": late, **sp}
    return out, rows, grid, d, sim, table


def market_free_moneyline(p, h, a, sim):
    return st.home_win(p, st.overtime_home_chance(h, a, sim))


def realism(d, p, h, a, sim, shots) -> list:
    """D41-style reality check: ties, empty-net games, total goals, margins, in regulation."""
    total = np.add.outer(np.arange(st.N), np.arange(st.N))
    diff = np.abs(np.subtract.outer(np.arange(st.N), np.arange(st.N)))
    real_t, real_m = d.reg_h + d.reg_a, (d.reg_h - d.reg_a).abs()
    en = st.regulation_table(h, a, sim, split=True)[1].sum((1, 2))
    L = ["| | Real | Model |", "|---|---|---|",
         f"| Tied after 60 minutes | {(real_m == 0).mean():.1%} | {st.three_way(p)[:, 1].mean():.1%} |",
         f"| Late empty-net goal (leader up 1-3, last 5 minutes) | {d.game_id.isin(real_en_games(shots)).mean():.1%} | "
         f"{en.mean():.1%} |",
         f"| Average 60-minute total | {real_t.mean():.3f} | {(p * total).sum((1, 2)).mean():.3f} |"]
    for m, name in ((1, "Won by 1"), (2, "Won by 2"), (3, "Won by 3")):
        L.append(f"| {name} | {(real_m == m).mean():.1%} | {p[:, diff == m].sum(1).mean():.1%} |")
    return L + [f"| Won by 4 or more | {(real_m >= 4).mean():.1%} | {p[:, diff >= 4].sum(1).mean():.1%} |", ""]


def step_table(rows) -> list:
    L = ["| Piece | Setting | Score log loss, tuning | Check | Three-way log loss, tuning | Check | Ties, tuning | Verdict |",
         "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['piece']} | {r['setting']} | {r['score_tune']:.5f} | {r['score_check']:.5f} | {r['res_tune']:.5f} "
                 f"| {r['res_check']:.5f} | {r['ties_tune']:.1%} | {'kept' if r['kept'] else 'dropped'} |")
    return L + [""]


def run_fit(folder) -> int:
    games, tg, gg, shots = hr.load_inputs()
    params, sim0 = RatingParams.load(), hr.load_sim()
    out, rows, grid, d, sim, table = fit(games, tg, gg, shots, params, sim0)
    (folder / "score.json").write_text(json.dumps(out, indent=1) + "\n")
    p, h, a = tables(d, sim, out, table)
    p0, h0, a0 = tables(d, sim0, st.OFF, lattice(sim0))
    L = ["# Score-first model: fit (D54)", "", "Lower log loss is better. 2025-26 was not loaded.", "", *step_table(rows),
         "Rating uncertainty, tuning score log loss by spread and k:", "",
         *[f"- spread {s}, k {k}: {v:.5f}" for (s, k), v in grid.items()], ""]
    for name, m in ((f"Tuning {TUNE_FIRST}-{TUNE_LAST}", d.season <= TUNE_LAST), (f"Check {CHECK_FIRST}-{CHECK_LAST}", d.season >= CHECK_FIRST)):
        m = m.to_numpy()
        x = d[m]
        live = shrink_probs(market_free_moneyline(p0, h0, a0, sim0), d.game_date, sim0)
        L += [f"## {name}, {len(x):,} games", "", *realism(x, p[m], h[m], a[m], sim, shots),
              f"- Moneyline log loss: new {log_loss(market_free_moneyline(p, h, a, sim)[m], x.home_win):.5f}, "
              f"live card's rule {log_loss(live[m], x.home_win):.5f}.", ""]
        for part, mm in (("October-November", pd.to_datetime(x.game_date).dt.month.isin([10, 11]).to_numpy()),):
            for label, w in ((part, mm), ("December on", ~mm)):
                L.append(f"- {label}: score log loss new {score_loss(p[m][w], x[w]).mean():.5f}, today "
                         f"{score_loss(p0[m][w], x[w]).mean():.5f} ({w.sum():,} games).")
        L.append("")
    (folder / "report.md").write_text("\n".join(L))
    return 0


def load_model():
    """(sim settings with the kept late-game rates, score settings) from the committed files."""
    sp = st.load_params()
    return {**hr.load_sim(), **sp["late"]}, sp


def average_table(d) -> np.ndarray:
    """The no-knowledge table: how often each 60-minute score happened in d (half a game added to every cell)."""
    t = np.full((st.N, st.N), 0.5)
    np.add.at(t, (np.minimum(d.reg_h, st.N - 1), np.minimum(d.reg_a, st.N - 1)), 1)
    return t / t.sum()


def boot(diff, n=10_000, seed=54) -> tuple:
    """Share of resamples with a positive mean, and the 95% range of the mean."""
    rng = np.random.default_rng(seed)
    m = np.array([diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(n)])
    return float((m > 0).mean()), *np.quantile(m, [0.025, 0.975])


def grade(d, avg, sim, sp, sim0) -> dict:
    """Every number of the verdict for one season."""
    t = d.reset_index(drop=True)
    p, h, a = tables(t, sim, sp, st.regulation_table)
    p0, h0, a0 = tables(t, sim0, st.OFF, st.regulation_table)
    s, s0 = score_loss(p, t), score_loss(p0, t)
    sa = score_loss(np.broadcast_to(avg, p.shape), t)
    ml = market_free_moneyline(p, h, a, sim)
    card = shrink_probs(market_free_moneyline(p0, h0, a0, sim0), t.game_date, sim0)
    out = dict(games=len(t), score=s.mean(), today=s0.mean(), average=sa.mean(), boot=boot(s0 - s),
               ml=log_loss(ml, t.home_win), card=log_loss(card, t.home_win), res=result_loss(p, t).mean(),
               res0=result_loss(p0, t).mean(), ml_slope=calibration_checks(ml, t.home_win),
               card_slope=calibration_checks(card, t.home_win), overs={}, overs0={},
               goals=[(t.reg_h.mean(), (p.sum(2) * np.arange(st.N)).sum(1).mean()),
                      (t.reg_a.mean(), (p.sum(1) * np.arange(st.N)).sum(1).mean())])
    full = t.home_goals + t.away_goals
    for line in (5.5, 6.5):
        out["overs"][line] = calibration_checks(st.total_chances(p, line)[0], full > line)
        out["overs0"][line] = calibration_checks(st.total_chances(p0, line)[0], full > line)
    q, tied = st.three_way(p)[:, 1], (t.reg_h == t.reg_a)
    out["ties"] = (tied.mean(), q.mean(), float((tied.sum() - q.sum()) / np.sqrt((q * (1 - q)).sum())))
    out["tests"] = {
        "score log loss beats today's table and the average table": s.mean() < min(s0.mean(), sa.mean()),
        "totals honest at 5.5 and 6.5": all(c["passed"] for c in out["overs"].values()),
        "moneyline not worse than the live card": out["ml"] - out["card"] <= BAR,
        "regulation ties honest": abs(out["ties"][2]) <= 1.96}
    return out


def grade_lines(title, r, verdict) -> list:
    L = [f"## {title}, {r['games']:,} games", ""]
    if verdict:
        L += [f"**{'PASS' if all(r['tests'].values()) else 'FAIL'}**", "",
              *[f"- {'pass' if v else 'FAIL'}: {k}" for k, v in r["tests"].items()], ""]
    share, lo, hi = r["boot"]
    L += ["| | New model | Today | Average table |", "|---|---|---|---|",
          f"| 60-minute score log loss | {r['score']:.4f} | {r['today']:.4f} | {r['average']:.4f} |",
          f"| Three-way result log loss | {r['res']:.4f} | {r['res0']:.4f} | |",
          f"| Moneyline log loss | {r['ml']:.4f} | {r['card']:.4f} (live card) | |",
          f"| Moneyline slope (1 = honest) | {r['ml_slope']['slope']:.2f} ({r['ml_slope']['slope_low']:.2f} to "
          f"{r['ml_slope']['slope_high']:.2f}) | {r['card_slope']['slope']:.2f} ({r['card_slope']['slope_low']:.2f} to "
          f"{r['card_slope']['slope_high']:.2f}) | |"]
    for line in (5.5, 6.5):
        f = lambda c: f"slope {c['slope']:.2f} ({c['slope_low']:.2f} to {c['slope_high']:.2f}), z {c['level_z']:.2f}"
        L.append(f"| Over {line} | {f(r['overs'][line])} | {f(r['overs0'][line])} | |")
    return L + ["", f"- New beats today's table in {share:.1%} of resamples ({'clear' if share >= .95 else 'weak'}); gain "
                f"{r['today'] - r['score']:.4f} per game, 95% range {lo:.4f} to {hi:.4f}.",
                f"- Tied after 60: real {r['ties'][0]:.1%}, model {r['ties'][1]:.1%} (z {r['ties'][2]:.2f}).",
                f"- Goals per 60 minutes: home real {r['goals'][0][0]:.2f}, model {r['goals'][0][1]:.2f}; away real "
                f"{r['goals'][1][0]:.2f}, model {r['goals'][1][1]:.2f}.", ""]


def run_holdout(folder) -> int:
    from scripts.studies.score_holdout import guard_problems, load_holdout_inputs
    if REPORT.exists():
        raise RuntimeError("the 2025-26 holdout was already scored (D54 allows one)")
    games, tg, gg, _ = load_holdout_inputs()
    if guard_problems(games):
        raise ValueError("inputs incomplete: " + "; ".join(guard_problems(games)))
    params, sim0 = RatingParams.load(), hr.load_sim()
    sim, sp = load_model()
    d = prepare(games, tg, gg, params, [*range(TUNE_FIRST, TUNE_LAST + 1), HOLDOUT, INFO], unlock=True)
    avg = average_table(d[d.season <= TUNE_LAST])
    L = ["# Score-first model: holdout (D54)", ""]
    for s, title in ((HOLDOUT, "2025-26, the holdout"), (INFO, "2026-27 to date, information only")):
        L += grade_lines(title, grade(d[d.season == s], avg, sim, sp, sim0), s == HOLDOUT)
    (folder / "report.md").write_text("\n".join(L))
    x = d[d.season >= HOLDOUT].reset_index(drop=True)
    p, h, a = tables(x, sim, sp, st.regulation_table)
    x = x[["game_id", "season", "game_date", "home", "away", "reg_h", "reg_a", "home_goals", "away_goals"]].assign(
        home_exp=h, away_exp=a, p_home_win=market_free_moneyline(p, h, a, sim))
    x.join(pd.DataFrame(p.reshape(len(p), -1).astype(np.float32), columns=hr.SCORE_COLS)).to_parquet(folder / "score_model_holdout.parquet", index=False)
    return 0


def implied_goals(p_home, line, p_over, sim, sp, table):
    """The two scoring rates whose table gives the market's home-win chance and its over chance (pushes left out)."""
    x = np.column_stack([np.log(np.asarray(line, float) - 0.2), np.log(p_home / (1 - p_home)) / 2])  # log total, gap
    flat = {**sp, "sigma0": 0.0}

    def miss(x):
        h = np.exp(x[:, 0]) / (1 + np.exp(-x[:, 1]))
        a = np.exp(x[:, 0]) - h
        p = st.price_tables(h, a, np.zeros(len(h)), sim, flat, table)
        over = np.full(len(h), np.nan)
        for v in np.unique(line):
            o, _, u = st.total_chances(p, v)
            over = np.where(line == v, o / (o + u), over)
        return np.column_stack([over - p_over, market_free_moneyline(p, h, a, sim) - p_home]), h, a, p
    for _ in range(12):  # Newton steps, slopes by a small nudge
        m = miss(x)[0]
        J = np.stack([(miss(x + np.eye(2)[k] * 1e-3)[0] - m) / 1e-3 for k in (0, 1)], axis=2)
        x = x - np.linalg.solve(J, m[:, :, None])[:, :, 0]
    m, h, a, p = miss(x)
    if np.abs(m).max() > 1e-4:
        raise ValueError("market prices could not be matched")
    return h, a, p


def run_market(folder, path) -> int:
    from scripts.studies.score_holdout import load_holdout_inputs
    if not REPORT.exists():
        raise RuntimeError("score the holdout first (D54): the market comparison shows 2025-26")
    games, tg, gg, _ = load_holdout_inputs()
    sim0, (sim, sp) = hr.load_sim(), load_model()
    d = prepare(games, tg, gg, RatingParams.load(), range(TUNE_FIRST, INFO + 1), unlock=True)
    avg = average_table(d[d.season <= TUNE_LAST])
    m = pd.read_parquet(path)[["game_id", "mkt_h", "line", "mkt_o"]].dropna()
    x = d[d.season >= CHECK_FIRST].merge(m, on="game_id").reset_index(drop=True)
    table = lattice(sim)
    p, h, a = tables(x, sim, sp, table)
    p0 = tables(x, sim0, st.OFF, lattice(sim0))[0]
    mh, ma, pm = implied_goals(x.mkt_h.to_numpy(), x.line.to_numpy(), x.mkt_o.to_numpy(), sim, sp, table)
    s = {"avg": score_loss(np.broadcast_to(avg, p.shape), x), "today": score_loss(p0, x), "new": score_loss(p, x),
         "market": score_loss(pm, x)}
    L = ["# Score-first model against the closing line (yardstick only, D54)", "",
         "The closing moneyline and total are turned into the two scoring rates that explain them, using the new "
         "model's own table rules, so only the expected goals differ.", "",
         "| Season | Games | Average table | Today | New | Closing line | New minus closing line (95% range) |",
         "|---|---|---|---|---|---|---|"]
    for name, w in [(settings.season_label(k), (x.season == k).to_numpy()) for k in sorted(x.season.unique())] + \
            [("All", np.ones(len(x), bool))]:
        _, lo, hi = boot((s["new"] - s["market"])[w])
        L.append(f"| {name} | {w.sum():,} | " + " | ".join(f"{s[k][w].mean():.4f}" for k in ("avg", "today", "new", "market"))
                 + f" | {(s['new'] - s['market'])[w].mean():+.4f} ({lo:+.4f} to {hi:+.4f}) |")
    gap = lambda a_, b_: float(np.abs(a_ - b_).mean())
    L += ["", f"- Average distance from the closing line: total {gap(h + a, mh + ma):.2f} goals, home minus away "
              f"{gap(h - a, mh - ma):.2f} goals.",
          f"- Moneyline log loss, all: new {log_loss(market_free_moneyline(p, h, a, sim), x.home_win):.4f}, closing line "
          f"{log_loss(x.mkt_h, x.home_win):.4f}.", ""]
    (folder / "report.md").write_text("\n".join(L))
    return 0


def run(out: str, holdout: bool = False, market: str | None = None) -> int:
    folder = results_dir(out)
    if market:
        return run_market(folder, market)
    return run_holdout(folder) if holdout else run_fit(folder)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out", required=True)
    a.add_argument("--holdout", action="store_true", help="score the committed score.json on 2025-26, once")
    a.add_argument("--market", help="closing-line table (game_id, mkt_h, line, mkt_o) to compare with")
    v = a.parse_args()
    if v.holdout and v.market:
        a.error("--holdout and --market cannot be combined")
    sys.exit(run(v.out, v.holdout, v.market))
