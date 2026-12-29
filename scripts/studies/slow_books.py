"""Study D59 idea 1: does a US sportsbook's price lag behind Pinnacle's? Bets the best US price whenever it beats
Pinnacle's fair price and measures closing-line value. Uses our odds log only; no model.
Usage: python -m scripts.studies.slow_books
"""
import numpy as np
import pandas as pd

from nhl import settings
from nhl.card.odds import fair_and_best
from nhl.card.plays import american_to_decimal

SPLIT = pd.Timestamp("2026-12-18")


def snapshots(o) -> pd.DataFrame:
    """One row per game, snapshot and side: EV of the best US price against Pinnacle, and CLV against the last snapshot."""
    o = o.assign(t=pd.to_datetime(o.taken_at, utc=True, format="ISO8601"), start=pd.to_datetime(o.commence_utc, utc=True))
    o = o[o.t < o.start]
    f = pd.concat([fair_and_best(g).assign(t=t) for t, g in o.groupby("t")], ignore_index=True)
    f = f[f.fair_source == "pinnacle"].sort_values("t")
    f["last_t"] = f.groupby("game").t.transform("max")
    f["close"] = f.groupby("game").fair_home.transform("last")
    f["day"] = pd.to_datetime(f.commence_utc, utc=True).dt.tz_convert("America/Chicago").dt.tz_localize(None).dt.normalize()
    out = []
    for side in ("home", "away"):
        p, c = (f.fair_home, f.close) if side == "home" else (1 - f.fair_home, 1 - f.close)
        dec = pd.to_numeric(f[f"best_{side}_price"]).map(american_to_decimal, na_action="ignore")
        out.append(f[["game", "day", "t", "last_t"]].assign(side=side, book=f[f"best_{side}_book"], ev=dec * p - 1, clv=dec * c - 1))
    return pd.concat(out).dropna(subset=["ev"])


def bets(s, bar) -> pd.DataFrame:
    b = s[(s.ev > bar) & (s.t < s.last_t)].sort_values("t")
    return b.drop_duplicates(["game", "side"])


def line(b) -> str:
    if len(b) < 2:
        return f"{len(b)} bets"
    r, g = np.random.default_rng(57), [x.clv.to_numpy() for _, x in b.groupby("day")]
    m = [np.concatenate([g[i] for i in r.integers(0, len(g), len(g))]).mean() for _ in range(5000)]
    lo, hi = np.percentile(m, [2.5, 97.5])
    return f"{len(b)} bets, EV {b.ev.mean():+.2%}, CLV {b.clv.mean():+.2%} ({lo:+.2%} to {hi:+.2%}), beat close {(b.clv > 0).mean():.0%}, books {b.book.value_counts().to_dict()}"


if __name__ == "__main__":
    s = snapshots(pd.read_parquet(settings.WORK_DIR / "odds_log.parquet"))
    print(f"{s.game.nunique()} games, {len(s)} price checks, {(s.ev > 0).mean():.1%} above zero")
    for bar in (0.0, 0.01, 0.02):
        b = bets(s, bar)
        print(f"bar {bar:.0%}: build {line(b[b.day < SPLIT])}\n        check {line(b[b.day >= SPLIT])}")
