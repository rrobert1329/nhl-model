"""The live test of idea 11 (D59): takes each opening price at the moment our own hourly log first saw it, applies the frozen formula
(edge_frozen.json) and measures the bets against the close. Nothing is fitted here. Needs the study tables refreshed first.
Usage: python -m scripts.studies.edge_forward
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from nhl import settings
from nhl.card.odds import _prob, devig_power
from nhl.engine.calibrate import _logit
from scripts.studies import edge_search as es, edge_totals as et

FROZEN = json.loads(Path(__file__).with_name("edge_frozen.json").read_text())
START = pd.Timestamp("2026-12-29T02:57:20Z")   # when the rule was committed; earlier openers do not count
LOOKS = {50: 99.0, 100: 96.0}   # bets needed: range used. Two looks share the 5% chance of a lucky pass


def first_seen(log) -> pd.DataFrame:
    """The first priced row of each game, only where an earlier run saw the game without a price (so we caught it opening)."""
    log = log.assign(t=pd.to_datetime(log.seen_at, utc=True)).sort_values("t", kind="stable")
    first = log[log.open_home.notna()].drop_duplicates("id")
    blank = log[log.open_home.isna()].groupby("id").t.min()
    return first[(first.t > first.id.map(blank)) & (first.t > START)].dropna(subset=["now_home", "now_away"])


def at_seen_price(m, seen, kind) -> pd.DataFrame:
    """m's games with the opener replaced by the price on offer when first seen, and both gaps moved to match."""
    cols = ["now_home", "now_away"] if kind == "moneyline" else ["now_line", "now_over", "now_under"]
    m = m.merge(seen[["id", *cols]].dropna(), on="id")
    if kind == "moneyline":
        new = np.array([devig_power(_prob(h), _prob(a))[0] for h, a in zip(m.now_home, m.now_away)], float)
        shift, gaps = _logit(m.open.to_numpy()) - _logit(new), ["mkt_gap_g", "gap"]
        m = m.assign(open_home=m.now_home, open_away=m.now_away)
    else:
        new = np.array([et.implied_goals(*r) for r in zip(m.now_line, m.now_over, m.now_under)], float)
        shift, gaps = np.log(m.open.to_numpy() / new), ["mkt_gap", "gap"]
        m = m.assign(open_line=m.now_line, open_over=m.now_over, open_under=m.now_under)
    for g in gaps:
        m[g] = np.where((m[g] == 0) & (g != "gap"), 0.0, m[g] + shift)   # 0 = too little history for a market rating
    return m.assign(open=new)


def verdict(b, games) -> str:
    """D59's pass line, read only at 50 and at 100 bets (the first ones by day, whole days)."""
    n = b.groupby("day").size().sort_index().cumsum()
    out = [f"{len(b)} bets so far on {games} games"]
    for need, level in LOOKS.items():
        if n.empty or n.iloc[-1] < need:
            out.append(f"look at {need}: not yet")
            continue
        last = n.index[n >= need][0]
        x = b[b.day <= last]
        g, r = [v.clv.to_numpy() for _, v in x.groupby("day")], np.random.default_rng(59)
        lo = np.percentile([np.concatenate([g[i] for i in r.integers(0, len(g), len(g))]).mean() for _ in range(5000)], (100 - level) / 2)
        out.append(f"look at {need}: {len(x)} bets, CLV {x.clv.mean():+.2%}, low end {lo:+.2%}, {'PASS' if x.clv.mean() >= 0.01 and lo > 0 else 'no pass'}")
    return "\n".join(out)


def main() -> None:
    seen = first_seen(pd.read_parquet(settings.WORK_DIR / "opener_log.parquet"))
    ml = es.inputs4(es.inputs())
    m = es.inputs8(es.inputs5(ml))
    m["drift"] = es.past_moves(m, (_logit(m.close) - _logit(m.open)).to_numpy())
    d = et.load(ml)
    d["drift"] = es.past_moves(d, np.log(d.close / d.open).to_numpy(), away=1)
    m, d, bar = at_seen_price(m, seen, "moneyline"), at_seen_price(d, seen, "totals"), FROZEN["bar"]
    f = FROZEN["moneyline"]
    x = [k for k in f if k != "const"]
    b = [es.bets(m, es.predicted_close(m, x, np.array([f["const"], *(f[k] for k in x)])), bar, es.real_opener).assign(market="moneyline")]
    f = FROZEN["totals"]
    et.X[:] = [k for k in f if k != "const"]
    b.append(et.bets(d, np.array([f["const"], *(f[k] for k in et.X)]), bar).assign(market="totals"))
    b = pd.concat(b)
    b.to_parquet(settings.WORK_DIR / "edge_forward_bets.parquet")
    print(verdict(b, len(m)))
    for k, g in b.groupby("market"):
        print(k, es.line(g, max(len(m), 1)))


if __name__ == "__main__":
    main()
