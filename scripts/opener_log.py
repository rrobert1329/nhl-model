"""Saves NHL opening moneylines and totals as they appear (D59, the edge search's forward test). Reads ESPN's free feed (DraftKings) for today and the
next three days and adds a row to work/opener_log.parquet whenever a game's opening or current price is new or has changed.
When new openers appear it also saves what every US sportsbook offers at that moment (work/opener_books.parquet, The Odds API).
Usage: python -m scripts.opener_log
"""
import os

import pandas as pd

from nhl import settings
from nhl.card.odds import fetch_odds
from scripts.studies.edge_shrink import ODDS, _american, _events, _get

ML = ["open_home", "open_away", "now_home", "now_away"]
TOTAL = ["open_line", "open_over", "open_under", "now_line", "now_over", "now_under"]   # over/under: decimal prices
PRICES = ML + TOTAL
CALLS_A_DAY, KEEP_CREDITS = 2, 100   # 2 credits a call, at most 4 a day; the card needs about 8 a day from the same free 500 a month


def prices(event) -> dict | None:
    """DraftKings' opening and current moneyline and total for one game, or None if it has no moneyline yet."""
    x = next((i for i in _get(ODDS.format(event)).get("items", []) if i["provider"]["name"] == "DraftKings"), {})
    ml = lambda side, when: _american((((x.get(side) or {}).get(when) or {}).get("moneyLine") or {}).get("american"))
    p = dict(zip(ML, [ml(s, w) for w in ("open", "current") for s in ("homeTeamOdds", "awayTeamOdds")]))
    for w, when in (("open", "open"), ("now", "current")):
        t = x.get(when) or {}
        k = t.get("total") or {}
        p[f"{w}_line"] = pd.to_numeric(str(k.get("american", k.get("alternateDisplayValue"))), errors="coerce")
        p.update({f"{w}_{s}": (t.get(s) or {}).get("decimal", float("nan")) for s in ("over", "under")})
    return p if pd.notna(p["open_home"]) and pd.notna(p["open_away"]) else None


def add_new(old, rows: pd.DataFrame) -> pd.DataFrame:
    """The log plus the rows whose prices differ from that game's last saved ones."""
    if old is None or old.empty:
        return rows.reset_index(drop=True)
    last = old.drop_duplicates("id", keep="last").set_index("id").reindex(columns=PRICES).fillna(0)   # rows from before totals were saved lack them
    same = [r.id in last.index and (last.loc[r.id] == pd.Series(r._asdict())[PRICES].fillna(0)).all() for r in rows.itertuples()]
    return pd.concat([old, rows[[not s for s in same]]], ignore_index=True)


def new_openers(old, rows: pd.DataFrame) -> int:
    """How many games have a price now that had none in the log."""
    had = set() if old is None else set(old.id[old.open_home.notna()])
    return int((rows.open_home.notna() & ~rows.id.isin(had)).sum())


def save_books(now, fetch=fetch_odds) -> str:
    """Every US book's moneylines and totals right now, at most CALLS_A_DAY times a day. Never stops the opener log."""
    path, key = settings.WORK_DIR / "opener_books.parquet", os.environ.get("ODDS_API_KEY")
    old = pd.read_parquet(path) if path.exists() else None
    if not key:
        return "no ODDS_API_KEY, sportsbooks not saved"
    if old is not None and len(old):
        t = pd.to_datetime(old.drop_duplicates("taken_at").taken_at, utc=True)
        if (t > now - pd.Timedelta(hours=24)).sum() >= CALLS_A_DAY:
            return "daily limit of sportsbook calls reached"
        if old.credits_left.iloc[-1] < KEEP_CREDITS and t.iloc[-1].month == now.month:
            return "few odds credits left this month, kept for the card"
    try:
        js, left = fetch(key, regions="us", markets="h2h,totals")
    except Exception as e:  # fetch_odds' message never contains the key
        return f"WARN: {e}"
    rows = pd.DataFrame([dict(game=e["id"], commence_utc=e["commence_time"], home=e["home_team"], away=e["away_team"], book=b["key"], market=m["key"],
                              side=o["name"], point=float(o.get("point", "nan")), american=float(o["price"]), taken_at=now.isoformat(),
                              credits_left=float("nan") if left is None else float(left))
                         for e in js for b in e["bookmakers"] for m in b["markets"] for o in m["outcomes"]])
    if len(rows):
        (rows if old is None else pd.concat([old, rows], ignore_index=True)).to_parquet(path, index=False)
    return f"{len(rows)} sportsbook prices saved, {left} odds credits left"


def history(today) -> None:
    """Adds finished games' prices and line-ups to the tables the card's formula reads (D61). Never stops the opener log."""
    from nhl.card.opening import update_history
    warns = []
    try:
        update_history(today.date(), pd.read_parquet(settings.WORK_DIR / "team_games.parquet"), warns)
    except Exception as e:
        warns.append(f"{type(e).__name__}: {e}")
    print("Past prices for the card:", "; ".join(warns) or "complete")


def main() -> None:
    now = pd.Timestamp.now("UTC")
    today = now.tz_convert("America/Chicago").normalize()
    ev = [e for n in range(4) for e in _events(f"{today + pd.Timedelta(days=n):%Y%m%d}")]
    found = [prices(e["id"]) for e in ev]
    if ev and not any(found):   # ESPN hides odds from GitHub's West Coast machines (2026-12-29): that is not "no price yet"
        print(f"{len(ev)} games, none with a price: ESPN shows this machine no odds, nothing saved.")
        return
    history(today)
    # games without a price are saved too: they show how long before we first saw one that there was none
    rows = pd.DataFrame([{**e, **(p or dict.fromkeys(PRICES, float("nan"))), "seen_at": now.isoformat()} for e, p in zip(ev, found)])
    path = settings.WORK_DIR / "opener_log.parquet"
    old = pd.read_parquet(path) if path.exists() else None
    if old is not None and len(rows):   # an empty answer for a game that had a price is ESPN's miss, not news
        rows = rows[rows.open_home.notna() | ~rows.id.isin(old.id[old.open_home.notna()])]
    new = add_new(old, rows) if len(rows) else old
    if new is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        new.to_parquet(path, index=False)
    if len(rows) and old is not None and new_openers(old, rows):   # the very first run sees only old openers
        print(save_books(now))
    print(f"{len(ev)} games, {sum(p is not None for p in found)} with a price, {0 if new is None else len(new) - (0 if old is None else len(old))} rows added.")


if __name__ == "__main__":
    main()
