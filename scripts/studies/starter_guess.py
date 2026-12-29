"""Study D58: can we guess the starting goalie clearly better than the D44 fallback rule? Fits the starter model on
2015-2022 and judges it by step A of the written rule. It failed, so steps B and C (the opening line, bets) were never run.
Needs edge_shrink.py from the PR 9 branch (it loads the games and applies the fallback rule); no price is used.
Usage: python -m scripts.studies.starter_guess --out <folder>
"""
import argparse
import json
import sys

import numpy as np
import pandas as pd

from nhl import settings
from nhl.card.goalies import _starters
from nhl.engine import starter as sm
from nhl.engine.games import starters_from_shots
from nhl.engine.ratings import RatingParams
from scripts.studies import results_dir
from scripts.studies import edge_shrink as es

FIT, BUILD, LAST = (2015, 2022), (2023, 2024), 2026     # fixed in D58


def all_starters(tg, gg) -> pd.DataFrame:
    """game_id, season, game_date, team, starter_id: first goalie to face a shot (2015 on), else the one with most ice."""
    shots = pd.concat([pd.read_parquet(settings.RAW_DIR / "shots" / f"shots_slim_{s}.parquet") for s in range(FIT[0], LAST + 1)])
    start = starters_from_shots(shots)
    rest = _starters(gg).rename(columns={"goalie_id": "starter_id"})[["game_id", "team", "starter_id"]]
    start = pd.concat([start, rest]).drop_duplicates(["game_id", "team"])
    return tg[["game_id", "season", "game_date", "team"]].merge(start, on=["game_id", "team"], how="left")


def pick(c, p) -> pd.DataFrame:
    """Most likely starter of every team-game, and the model's log loss there."""
    c = c.assign(p=p)
    g = c.groupby(["game_id", "team"])
    top = c.loc[g.p.idxmax(), ["game_id", "team", "season", "goalie_id"]].set_index(["game_id", "team"])
    return top.assign(loss=-np.log(c[c.y == 1].set_index(["game_id", "team"]).p))


def by_team_game(games):
    return pd.concat([games.set_index(["game_id", s])[f"{s}_starter_id"].rename_axis(["game_id", "team"]) for s in ("home", "away")])


def run(out) -> int:
    folder, L = results_dir(out), []
    say = lambda x="": (L.append(x), print(x, flush=True))
    params = RatingParams.load()
    games, tg, gg = es.load_games()
    reg = tg[~tg.playoff.astype(bool)]
    rgg = gg[gg.game_id.isin(reg.game_id) & gg.goalie_id.notna()]
    st = all_starters(reg, rgg)
    get = lambda hide: sm.candidates(st, rgg, params.goalie_prior_xga, params.half_life_games, hide).query("season >= @FIT[0]").reset_index(drop=True)
    c, late = get(0), get(1)
    w = sm.fit(c[c.season <= FIT[1]].reset_index(drop=True))
    (folder / "weights.json").write_text(json.dumps(w, indent=1))
    top, top_late = (pick(x, sm.chances(x, w)) for x in (c, late))

    guess = es.fallback_starters(games, gg)
    real, fall = by_team_game(games), by_team_game(guess)
    t = top.join(real.rename("real")).join(fall.rename("fall")).dropna(subset=["real"])
    hits = pd.DataFrame(dict(season=t.season, new=t.goalie_id == t.real, old=(t.fall == t.real).fillna(False), loss=t.loss))
    say("# Predicting the starting goalie (D58)\n")
    say("| Season | Team-games | Fallback right | New model right | New model log loss |\n|---|---|---|---|---|")
    for s, h in hits.groupby("season"):
        say(f"| {s} | {len(h):,} | {h.old.mean():.1%} | {h.new.mean():.1%} | {h.loss.mean():.4f} |")
    b = hits[hits.season.isin(BUILD)]
    a_ok = b.new.mean() - b.old.mean() >= 0.03
    say(f"\n**Step A {'PASS' if a_ok else 'FAIL'}**: build seasons, {b.old.mean():.1%} to {b.new.mean():.1%}.\n")
    lt = top_late.join(real.rename("real")).dropna(subset=["real"])
    say(f"With yesterday hidden, {BUILD[0]} on: {(lt.goalie_id == lt.real).mean():.1%} (all known: {hits.new.mean():.1%}).\n")
    cc = c.assign(p=sm.chances(c, w))[lambda x: x.season >= BUILD[0]]
    say("| Chance given | Goalies | Started |\n|---|---|---|")
    for k, g in cc.groupby(pd.cut(cc.p, [0, .1, .3, .5, .7, .9, 1])):
        say(f"| {g.p.mean():.0%} | {len(g):,} | {g.y.mean():.0%} |")
    say("\nWeights: " + ", ".join(f"{k} {v:.2f}" for k, v in w.items()) + "\n")
    log = pd.read_parquet(settings.WORK_DIR / "goalie_log.parquet").drop_duplicates(["game_id", "team"], keep="last")
    k = log.merge(t.reset_index()[["game_id", "team", "goalie_id", "real", "fall"]], on=["game_id", "team"], suffixes=("_card", ""))
    for name, m in (("all", k), ("unconfirmed DailyFaceoff", k[(k.source == "dailyfaceoff") & ~k.confirmed]), ("confirmed", k[k.confirmed])):
        say(f"- Card names, {name}: {len(m)} team-games; card {(m.goalie_id_card == m.real).mean():.0%}, new model {(m.goalie_id == m.real).mean():.0%}, fallback {(m.fall == m.real).mean():.0%}")
    say()
    (folder / "report.md").write_text("\n".join(L))
    return 0


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out", required=True)
    sys.exit(run(a.parse_args().out))
