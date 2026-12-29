"""Saves NHL opening moneylines and totals as they appear (D59, the edge search's forward test). Reads ESPN's free feed (DraftKings) for today and the
next three days and adds a row to work/opener_log.parquet whenever a game's opening or current price is new or has changed.
Its last line tells opener-log.yml what to do (D62): NEXT: card (price new games), wait (look again later), done, or retry (this machine cannot see odds).
Usage: python -m scripts.opener_log
"""
import pandas as pd

from nhl import settings
from scripts.studies.edge_shrink import ODDS, _american, _events, _get, _prices

ML = ["open_home", "open_away", "now_home", "now_away"]
TOTAL = ["open_line", "open_over", "open_under", "now_line", "now_over", "now_under"]   # over/under: decimal prices
PRICES = ML + TOTAL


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


def unpriced(ev, found, looks, today) -> tuple[int, int]:
    """(games after today that have a price but that the card has not looked at yet, games of the next game day not looked at yet)."""
    done = set() if looks is None else set(zip(pd.to_datetime(looks.date), looks.home, looks.away))
    left = [(e["game_date"], p is not None) for e, p in zip(ev, found)
            if e["game_date"] > today and (e["game_date"], e["home"], e["away"]) not in done]
    later = [e["game_date"] for e in ev if e["game_date"] > today]
    return sum(priced for _, priced in left), sum(d == min(later) for d, _ in left)


def blind() -> bool:
    """True if ESPN shows this machine no odds even for the last finished game whose prices we have."""
    past = settings.WORK_DIR / "line_history.parquet"
    return not past.exists() or _prices(pd.read_parquet(past).sort_values("game_date").id.iloc[-1]) is None


def history(today) -> None:
    """Adds finished games' prices and line-ups to the tables the card's formula reads (D61). Never stops the opener log."""
    from nhl.card.opening import update_history
    from scripts.card import _plus, fill_last_night, last_night
    warns = []
    try:
        tg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet")
        update_history(today.date(), _plus(tg, fill_last_night(last_night(today.date()), tg, tg.iloc[:0], lambda g: tg.iloc[:0])[0]), warns)
    except Exception as e:
        warns.append(f"{type(e).__name__}: {e}")
    print("Past prices for the card:", "; ".join(warns) or "complete")


def main() -> None:
    now = pd.Timestamp.now("UTC")
    today = now.tz_convert("America/Chicago").normalize()
    ev = [e for n in range(4) for e in _events(f"{today + pd.Timedelta(days=n):%Y%m%d}")]
    found = [prices(e["id"]) for e in ev]
    if not any(found) and blind():   # ESPN hides odds from GitHub's West Coast machines (2026-12-29): that is not "no price yet"
        print("ESPN shows this machine no odds, nothing saved.\nNEXT: retry")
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
    print(f"{len(ev)} games, {sum(p is not None for p in found)} with a price, {0 if new is None else len(new) - (0 if old is None else len(old))} rows added.")
    looks = settings.WORK_DIR / "opener_looks.parquet"
    ready, left = unpriced(ev, found, pd.read_parquet(looks) if looks.exists() else None, today.tz_localize(None))
    print(f"{ready} games ready for the card, {left} of the next game day still to price.\nNEXT: {'card' if ready else 'wait' if left else 'done'}")


if __name__ == "__main__":
    main()
