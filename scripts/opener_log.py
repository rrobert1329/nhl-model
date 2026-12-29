"""Saves NHL opening moneylines as they appear (D59, idea 4's forward test). Reads ESPN's free feed (DraftKings) for today and the
next three days and adds a row to work/opener_log.parquet whenever a game's opening or current price is new or has changed.
Usage: python -m scripts.opener_log
"""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from nhl import settings
from scripts.studies.edge_shrink import ODDS, _american, _events, _get

PRICES = ["open_home", "open_away", "now_home", "now_away"]


def prices(event) -> dict | None:
    """DraftKings' opening and current moneylines for one game, or None if it has none yet."""
    x = next((i for i in _get(ODDS.format(event)).get("items", []) if i["provider"]["name"] == "DraftKings"), {})
    ml = lambda side, when: _american((((x.get(side) or {}).get(when) or {}).get("moneyLine") or {}).get("american"))
    p = dict(zip(PRICES, [ml(s, w) for w in ("open", "current") for s in ("homeTeamOdds", "awayTeamOdds")]))
    return p if pd.notna(p["open_home"]) and pd.notna(p["open_away"]) else None


def add_new(old, rows: pd.DataFrame) -> pd.DataFrame:
    """The log plus the rows whose prices differ from that game's last saved ones."""
    if old is None or old.empty:
        return rows.reset_index(drop=True)
    last = old.drop_duplicates("id", keep="last").set_index("id")[PRICES].fillna(0)
    same = [r.id in last.index and (last.loc[r.id] == pd.Series(r._asdict())[PRICES].fillna(0)).all() for r in rows.itertuples()]
    return pd.concat([old, rows[[not s for s in same]]], ignore_index=True)


def main() -> None:
    now = pd.Timestamp.now("UTC")
    today = now.tz_convert("America/Chicago").normalize()
    ev = [e for n in range(4) for e in _events(f"{today + pd.Timedelta(days=n):%Y%m%d}")]
    with ThreadPoolExecutor(8) as ex:
        found = list(ex.map(lambda e: prices(e["id"]), ev))
    # games without a price are saved too: they show how long before we first saw one that there was none
    rows = pd.DataFrame([{**e, **(p or dict.fromkeys(PRICES, float("nan"))), "seen_at": now.isoformat()} for e, p in zip(ev, found)])
    path = settings.WORK_DIR / "opener_log.parquet"
    old = pd.read_parquet(path) if path.exists() else None
    new = add_new(old, rows) if len(rows) else old
    if new is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        new.to_parquet(path, index=False)
    print(f"{len(ev)} games, {sum(p is not None for p in found)} with a price, {0 if new is None else len(new) - (0 if old is None else len(old))} rows added.")


if __name__ == "__main__":
    main()
