"""Study D49: player projections, second try. Downloads what is missing (MoneyPuck skater seasons and player bios,
NHL box scores 2015 to now), projects every skater, builds tonight's team rates and blends them into the goal model.
Tunes on 2015-2022, checks 2023-2024, then grades once on 2025-26 and 2026-27 to date, by the rule committed first.
Usage: python -m scripts.studies.player_proj --out <folder>
"""
import argparse
import json
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import numpy as np
import pandas as pd
import requests
from urllib.parse import quote, urlencode

from nhl import settings
from nhl.engine.calibrate import shrink_probs
from nhl.engine.games import build_games
from nhl.engine.ratings import RatingParams, expected_goals
from nhl.engine.winprob import home_win_prob
from nhl.ingest.moneypuck import download
from nhl.ingest.nhl_api import fetch_json
from nhl.projections import fit_aging, newcomer_prior, parse_box, project, sit_rows, team_rates
from scripts.studies import results_dir
from scripts.studies.history_run import load_sim
from scripts.studies.player_model import breakdown, split, table
from scripts.studies.tune_ratings import CHECK_LAST, TUNE_FIRST, TUNE_LAST, keep_adjustment, restrict_seasons

KS, W0S, FADES = (500, 1500), (0.25, 0.5, 0.75, 1.0), (0, 10, 30)    # fixed in D49
GRADE_SEASONS = (2025, 2026)
# the skater twin of settings.MP_GOALIE_GAMES_URL (MoneyPuck's download host, listed on moneypuck.com/data.htm);
# moneypuck.com itself answers scripts with a "data license" page instead of the file (seen 2026-12-18)
SKATERS_URL = "https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary/skaters/{y}.zip"
SK_DIR, BOX_DIR = settings.RAW_DIR / "players", settings.RAW_DIR / "boxscores"
SUM_COLS = ["icetime", "OnIce_F_scoreVenueAdjustedxGoals", "OnIce_A_scoreVenueAdjustedxGoals", "I_F_xGoals", "I_F_goals"]


def season_file(y: int) -> None:
    """Download one season's game-by-game skater zip and save its season totals (per player and situation) as a CSV.
    shortcut: only the totals are kept (the zips are large); keep the zip if per-game skater data is ever needed."""
    z = SK_DIR / f"skaters_{y}.zip"
    download(SKATERS_URL.format(y=y), z)
    if not zipfile.is_zipfile(z):
        z.unlink()
        raise IOError(f"{SKATERS_URL.format(y=y)} did not return a zip file")
    with zipfile.ZipFile(z) as zz:
        df = pd.concat([pd.read_csv(zz.open(n)) for n in zz.namelist() if n.endswith(".csv")], ignore_index=True)
    for adj, plain in (("OnIce_F_scoreVenueAdjustedxGoals", "OnIce_F_xGoals"), ("OnIce_A_scoreVenueAdjustedxGoals", "OnIce_A_xGoals")):
        if adj not in df:
            df[adj] = df[plain]
    df = df[df.get("playoffGame", 0) == 0] if "playoffGame" in df else df
    pos = df.groupby("playerId").position.last()
    out = df.groupby(["playerId", "situation"], as_index=False)[SUM_COLS].sum()
    out["position"] = out.playerId.map(pos)
    out.to_csv(SK_DIR / f"skaters_{y}.csv", index=False)
    z.unlink()


STATS_BIOS = "https://api.nhle.com/stats/rest/en/skater/bios"


def _bios_season(y, get):
    """One season's skater bios. The stats site has rejected some query spellings (HTTP 400), so try the spellings
    nhl.com itself uses; print the reply when all fail and carry on (the player pages fill the gap)."""
    s = f"{y}{y + 1}"
    tries = [f"gameTypeId=2 and seasonId<={s} and seasonId>={s}", f"seasonId={s} and gameTypeId=2", f"seasonId={s}"]
    for exp in tries:
        for extra in ({"sort": '[{"property":"playerId","direction":"ASC"}]'}, {}):
            q = {"isAggregate": "false", "isGame": "false", "start": 0, "limit": -1, "cayenneExp": exp, **extra}
            try:
                r = get(STATS_BIOS + "?" + urlencode(q, quote_via=quote), timeout=60)
                if r.status_code == 200:
                    return r.json().get("data", [])
                last = f"{r.status_code} {r.text[:200]}"
            except Exception as e:
                last = repr(e)[:200]
            time.sleep(1)
    print(f"bios {s}: every query spelling failed, last reply: {last}", flush=True)
    return []


def fetch_births(pids, get=requests.get) -> None:
    """Birth dates (MoneyPuck ids are NHL ids), saved to births.csv. One NHL stats "bios" call per season covers every
    skater who played it; the few left go to the NHL player page one at a time. Only found dates are saved."""
    path = SK_DIR / "births.csv"
    have = pd.read_csv(path).dropna() if path.exists() else pd.DataFrame(columns=["playerId", "birthDate"])
    found = dict(zip(have.playerId.astype(int), have.birthDate))
    want = set(int(p) for p in pids)
    if want - set(found):
        for y in range(2008, 2027):
            rows = _bios_season(y, get)
            found.update({int(d["playerId"]): d["birthDate"] for d in rows if d.get("birthDate")})
    left = sorted(want - set(found))
    print(f"birth dates: {len(want & set(found))} of {len(want)} from the season lists; {len(left)} by player page", flush=True)
    for i in left:
        d = None
        for wait in (1, 5, 15):
            try:
                d = fetch_json(f"/player/{i}/landing").get("birthDate")
                break
            except Exception:
                time.sleep(wait)
        if d:
            found[i] = d
        time.sleep(1)
    pd.DataFrame(sorted(found.items()), columns=["playerId", "birthDate"]).to_csv(path, index=False)


def fetch_data(results: pd.DataFrame, lines: list) -> None:
    """Download what is not on disk yet. Box scores are kept as one zip of raw JSON per season."""
    SK_DIR.mkdir(parents=True, exist_ok=True)
    for y in range(2008, 2026):
        if not (SK_DIR / f"skaters_{y}.csv").exists():
            season_file(y)
            print(f"skaters {y}: saved", flush=True)
    BOX_DIR.mkdir(parents=True, exist_ok=True)
    res = results.assign(season=results.game_id // 1_000_000)
    res = res[(res.season >= 2015) & (res.game_id.astype(str).str[4:6] == "02")]
    failed = 0
    for season, ids in res.groupby("season").game_id:
        path = BOX_DIR / f"box_{season}.zip"
        have = set(zipfile.ZipFile(path).namelist()) if path.exists() else set()
        todo = [int(i) for i in ids if f"{int(i)}.json" not in have]
        if not todo:
            continue

        def get(i):
            try:
                return i, fetch_json(f"/gamecenter/{i}/boxscore")
            except Exception:
                return i, None

        miss = []
        with ThreadPoolExecutor(3) as pool, zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
            for i, js in pool.map(get, todo):
                if js is None:
                    miss.append(i)
                else:
                    z.writestr(f"{i}.json", json.dumps(js))
            for i in list(miss):          # the NHL feed turns away bursts: second try one at a time, slowly
                time.sleep(1.0)
                i, js = get(i)
                if js is not None:
                    z.writestr(f"{i}.json", json.dumps(js)); miss.remove(i)
        failed += len(miss)
        print(f"box scores {season}: {len(todo)} needed, {len(todo) - len(miss)} saved", flush=True)
    lines += [f"Box scores that could not be fetched: {failed}.", ""]


def load_players():
    """(lineups, starters, {season: situation rows}, {pid: birth date})."""
    lus, sts = [], []
    for path in sorted(BOX_DIR.glob("box_*.zip")):
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                lu, st = parse_box(json.loads(z.read(n)))
                lus.append(lu); sts.append(st)
    lineups = pd.concat(lus, ignore_index=True)
    starters = pd.concat(sts, ignore_index=True).astype({"starter_id": "Int64"})
    by_season = {y: sit_rows(pd.read_csv(SK_DIR / f"skaters_{y}.csv")) for y in range(2008, 2026)}
    fetch_births(set(lineups.pid) | {p for r in by_season.values() for p in r.pid})
    bios = pd.read_csv(SK_DIR / "births.csv")
    births = dict(zip(bios.playerId, bios.birthDate))
    if sum(isinstance(v, str) for v in births.values()) < 0.9 * len(births):   # D49: no aging -> stop, do not run without it
        raise SystemExit("fewer than 90% of skaters have a birth date; the study stops (D49)")
    return lineups, starters, by_season, births


def with_rates(games: pd.DataFrame, rates: pd.DataFrame) -> pd.DataFrame:
    r = rates.set_index(["game_id", "team"])
    g = games.copy()
    for side in ("home", "away"):
        idx = pd.MultiIndex.from_arrays([g.game_id, g[side]])
        g[f"{side}_patt"] = r.patt.reindex(idx).to_numpy()
        g[f"{side}_pdef"] = r.pdef.reindex(idx).to_numpy()
    return g


def all_rates(lineups, games, by_season, births, aging, prior, seasons, K):
    proj = {s: project(by_season, births, s, K, aging, prior) for s in seasons}
    season_of = dict(zip(games.game_id, games.season))
    lu = lineups[lineups.game_id.isin(games.game_id)]
    return {m: team_rates(lu, season_of, proj, m) for m in ("projected", "actual")}


def phase_a(games, tg, gg, lineups, by_season, births, aging, prior, base, lines, folder):
    rows, outs = [], {}
    out0 = expected_goals(games, tg, gg, base)
    t0, c0 = split(out0)
    rows.append(dict(mode="today", K=0, w0=0.0, k=0, tuning=t0, check=c0))
    print(f"today's model: tuning {t0:.5f} check {c0:.5f}", flush=True)
    seasons = range(TUNE_FIRST, CHECK_LAST + 1)
    for K in KS:
        rates = all_rates(lineups, games, by_season, births, aging, prior, seasons, K)
        for mode in ("projected", "actual"):
            gm = with_rates(games, rates[mode])
            if K == KS[0]:
                lines.append(f"- {mode}: games with no player rate for a side: {int(gm.home_patt.isna().sum() + gm.away_patt.isna().sum())}")
            for w0 in W0S:
                for k in FADES:
                    out = expected_goals(gm, tg, gg, replace(base, player_w=w0, player_k=float(k)))
                    t, c = split(out)
                    rows.append(dict(mode=mode, K=K, w0=w0, k=k, tuning=t, check=c))
                    outs[(mode, K, w0, k)] = out
                    print(f"{mode} K={K} w0={w0} k={k}: tuning {t:.5f} check {c:.5f}", flush=True)
    g = pd.DataFrame(rows)
    lines += [""]
    chosen = {}
    for mode in ("projected", "actual"):
        t = g[g["mode"] == mode].sort_values("tuning")
        best = t.iloc[0]
        kept = bool(keep_adjustment(best.tuning, t0, best.check, c0))
        chosen[mode] = dict(K=int(best.K), w0=float(best.w0), k=int(best.k), kept=kept)
        lines += [f"## {mode} lineups (tuning 2015-2022, check 2023-2024){' (report only)' if mode == 'actual' else ''}", "",
                  table(t.set_index(["K", "w0", "k"])[["tuning", "check"]].head(12)), "",
                  f"- Today's model: tuning {t0:.5f}, check {c0:.5f}.",
                  f"- Best: K {int(best.K)}, w0 {best.w0}, k {int(best.k)}: tuning {best.tuning:.5f} (gain {t0 - best.tuning:+.5f}), "
                  f"check {best.check:.5f} (change {best.check - c0:+.5f}).",
                  f"- Keep rule (gain >= 0.0005, check not worse by more than 0.0005): **{'KEPT' if kept else 'DROPPED'}**.", ""]
    rows3 = []
    for label, out in (("today's model", out0),
                       *((f"+ players {m}", outs[(m, chosen[m]["K"], chosen[m]["w0"], chosen[m]["k"])]) for m in ("projected", "actual"))):
        p = np.clip(home_win_prob(out.home_xg.to_numpy(), out.away_xg.to_numpy()), 1e-6, 1 - 1e-6)
        rows3.append(breakdown(out, p, label))
    lines += ["## Report only: where does the gain sit? (2015-2024, no shrink)", "", table(pd.DataFrame(rows3).set_index("model")), ""]
    g.to_csv(folder / "grid.csv", index=False)
    return chosen



def phase_b(chosen, base, lines, lineups, starters, by_season, births, aging, prior, results):
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    gg = pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    end = min(str(results.game_date.max()), str(tg.game_date.max()))
    tg, gg = tg[tg.game_date.astype(str) <= end], gg[gg.game_date.astype(str) <= end]
    games = build_games(tg, gg, results, starters, last_season=2026)
    games = games[(games.game_date.astype(str) <= end) & (games.season >= TUNE_FIRST)].reset_index(drop=True)
    sim = load_sim()
    outs = {"today's model": expected_goals(games, tg, gg, base, unlock_locked=True)}
    for mode in ("projected", "actual"):
        c = chosen[mode]
        rates = all_rates(lineups, games, by_season, births, aging, prior, range(TUNE_FIRST, 2027), c["K"])[mode]
        outs[f"+ players {mode} (K {c['K']}, w0 {c['w0']}, k {c['k']})"] = expected_goals(
            with_rates(games, rates), tg, gg, replace(base, player_w=c["w0"], player_k=float(c["k"])), unlock_locked=True)
    rows = []
    for label, out in outs.items():
        o = out[out.season.isin(GRADE_SEASONS)]
        p = np.clip(home_win_prob(o.home_xg.to_numpy(), o.away_xg.to_numpy()), 1e-6, 1 - 1e-6)
        for tag, q in (("no shrink", p), ("with D43 shrink", shrink_probs(p, o.game_date, sim))):
            rows.append({"model": label, "probabilities": tag, **{k: v for k, v in breakdown(o, q, label).items() if k != "model"}})
    t = pd.DataFrame(rows)
    sh = t[t.probabilities == "with D43 shrink"].set_index("model")["all"]
    base_ll, proj_ll = sh.iloc[0], sh.iloc[1]
    switch = chosen["projected"]["kept"] and (proj_ll - base_ll) <= 0.0005
    lines += ["## Final grade: 2025-26 and 2026-27 to date (graded once)", "", f"Games graded: {int(t.n.iloc[0])} (results through {end}).", "",
              table(t.set_index(["model", "probabilities"])), "",
              f"- Today's model {base_ll:.5f}; projected-lineup player model {proj_ll:.5f} (change {proj_ll - base_ll:+.5f}), D43 shrink on both.",
              f"- Card switch rule (projected kept AND graded loss not worse by more than 0.0005): **{'SWITCH' if switch else 'DO NOT SWITCH'}**.", ""]
    return switch


def run(out: str) -> int:
    folder, t0 = results_dir(out), time.time()
    lines = ["# Player projections, second try (D49)", ""]
    results = pd.read_parquet(settings.RAW_DIR / "results_history.parquet")
    fetch_data(results, lines)
    lineups, starters, by_season, births = load_players()
    aging = fit_aging(by_season, births, last=TUNE_LAST)
    prior = newcomer_prior(by_season, 2011, TUNE_LAST)
    lines += ["## Fitted on 2008-2022 only", "",
              f"- Aging, yearly change in log 5-on-5 attack at 21/25/29/33: " +
              ", ".join(f"{a + b * x + c * x * x:+.3f}" for x in (21, 25, 29, 33) for a, b, c in [aging["f"]]),
              f"- Aging, yearly change in log 5-on-5 defence (xG against) at 21/25/29/33: " +
              ", ".join(f"{a + b * x + c * x * x:+.3f}" for x in (21, 25, 29, 33) for a, b, c in [aging["a"]]),
              f"- Newcomer prior (for ratio, against ratio): " + "; ".join(f"{k[0]} {k[1]}: {v[0]:.3f}, {v[1]:.3f}" for k, v in sorted(prior.items())),
              f"- Skaters with a birth date: {sum(1 for v in births.values() if isinstance(v, str))}; box-score lineups: {lineups.game_id.nunique()} games.", ""]
    tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
    gg = pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    tg_a, gg_a = restrict_seasons(tg, gg)                    # D21: nothing from 2025 on while tuning
    games = build_games(tg_a, gg_a, results, starters)
    games = games[games.season >= TUNE_FIRST].reset_index(drop=True)
    base = RatingParams.load()
    chosen = phase_a(games, tg_a, gg_a, lineups, by_season, births, aging, prior, base, lines, folder)
    del games, tg_a, gg_a
    switch = phase_b(chosen, base, lines, lineups, starters, by_season, births, aging, prior, results)
    lines += [f"Whole study: {(time.time() - t0) / 60:.1f} minutes."]
    (folder / "report.md").write_text("\n".join(lines))
    (folder / "chosen.json").write_text(json.dumps({**chosen, "switch": bool(switch),
                                                    "aging": {k: list(map(float, v)) for k, v in aging.items()}}, indent=1))
    print("\n".join(lines))
    return 0


def main():
    p = argparse.ArgumentParser(description="Player projections, second try (D49).")
    p.add_argument("--out", required=True)
    return run(p.parse_args().out)


if __name__ == "__main__":
    raise SystemExit(main())
