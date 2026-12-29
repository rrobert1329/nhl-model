"""Study D56: how much of our gap to the opening price is real? Compares the score model's win chances with opening and
closing moneylines (ESPN's archive, 2023-24 on), finds the share of a gap to believe, and shows what that does to the
number of bets. Prices are only compared with the model here; they never go into it.
Usage: python -m scripts.studies.edge_shrink --out <folder> [--fetch]   (--fetch downloads the prices first)
"""
import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

from nhl import settings
from nhl.card.goalies import _starters
from nhl.card.odds import _prob, devig_power, fair_and_best
from nhl.card.plays import american_to_decimal
from nhl.engine import scoretable as st
from nhl.engine.calibrate import _logit
from nhl.engine.games import build_games, starters_from_shots
from nhl.engine.ratings import RatingParams, _norm_id, expected_goals
from nhl.teams import FULL_NAMES
from scripts.studies import results_dir
from scripts.studies.score_model import lattice, load_model, market_free_moneyline, tables

FIRST, LAST = 2023, 2026                 # ESPN has no opening prices before 2023-24
BOOT, SEED = 2_000, 56                   # fixed in D56
LIMIT, CHECK, MAX_PLAYS = 0.08, 0.05, 3
BARS = {"0%": (0.0, 0.0), "1%": (0.01, 0.01), "2%": (0.02, 0.02), "today's 3% / 5%": (0.03, 0.05)}
NAMES = {**FULL_NAMES, "Arizona Coyotes": "UTA"}
SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard"
ODDS = "https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl/events/{0}/competitions/{0}/odds"


def _get(url, params=None):
    for i in range(5):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return {}
        except requests.RequestException:
            pass
        time.sleep(2 ** i)
    raise RuntimeError(f"ESPN did not answer: {url}")


def _events(day):
    out = []
    for e in _get(SCOREBOARD, dict(dates=day, limit=100)).get("events", []):
        t = {c["homeAway"]: c["team"]["displayName"] for c in e["competitions"][0]["competitors"]}
        if e["season"]["type"] == 2:     # regular season
            out.append(dict(id=e["id"], game_date=pd.Timestamp(day), home=NAMES.get(t["home"]), away=NAMES.get(t["away"])))
    return out


def _american(x):
    v = pd.to_numeric(str(x).replace("EVEN", "100").replace("+", ""), errors="coerce")
    return v if abs(v) >= 100 else np.nan


def _prices(event, items=None):
    """The first book holding a full opening and closing two-way moneyline (books inside a 1-12% margin only)."""
    items = {x["provider"]["name"]: x for x in (_get(ODDS.format(event)).get("items", []) if items is None else items)}
    for book in ("ESPN BET", "DraftKings"):
        x = items.get(book) or {}
        ml = lambda side, when: _american((((x.get(side) or {}).get(when) or {}).get("moneyLine") or {}).get("american"))
        p = [ml(s, w) for w in ("open", "close") for s in ("homeTeamOdds", "awayTeamOdds")]
        if not np.isnan(p).any() and all(1.01 <= _prob(a) + _prob(b) <= 1.12 for a, b in (p[:2], p[2:])):
            return dict(id=event, book=book, open_home=p[0], open_away=p[1], close_home=p[2], close_away=p[3])
    return None


def fetch_prices(last_day) -> pd.DataFrame:
    days = [d.strftime("%Y%m%d") for y in range(FIRST, LAST + 1)
            for d in pd.date_range(f"{y}-09-25", min(pd.Timestamp(f"{y + 1}-04-25"), pd.Timestamp(last_day)))]
    with ThreadPoolExecutor(8) as ex:
        ev = pd.DataFrame([r for rows in ex.map(_events, days) for r in rows]).drop_duplicates("id")
        pr = pd.DataFrame([r for r in ex.map(_prices, ev.id) if r])
    d = ev.merge(pr, on="id").dropna(subset=["home", "away"])
    for w in ("open", "close"):
        d[w] = [devig_power(_prob(h), _prob(a))[0] for h, a in zip(d[f"{w}_home"], d[f"{w}_away"])]
    return d


def fallback_starters(games, goalie_games) -> pd.DataFrame:
    """D44's fallback goalie for every game at once: most starts in the team's last 10 games, or his partner if he
    started yesterday. Same rule as nhl.card.goalies.fallback_starter, which is too slow for thousands of games."""
    s = _starters(goalie_games).assign(game_date=lambda x: pd.to_datetime(x.game_date)).sort_values("game_date", kind="stable")
    by_team = {t: (g.game_date.to_numpy(), g.goalie_id.to_numpy()) for t, g in s.groupby("team")}
    out = games.copy()
    for side in ("home", "away"):
        ids = []
        for team, day in zip(games[side], pd.to_datetime(games.game_date)):
            dates, who = by_team[team]
            n = np.searchsorted(dates, np.datetime64(day))
            counts = pd.Series(who[max(0, n - 10):n]).value_counts()
            pick = counts.index[0] if len(counts) else pd.NA
            if len(counts) > 1 and dates[n - 1] == np.datetime64(day - pd.Timedelta(days=1)) and who[n - 1] == pick:
                pick = counts.index[1]
            ids.append(pick)
        out[f"{side}_starter_id"] = pd.array(ids, "Int64")
    return out


def load_games():
    """(games from 2023-24 to the last result, with real starters; team_games; goalie_games)."""
    tg, gg = (pd.read_parquet(settings.WORK_DIR / f"{f}.parquet") for f in ("team_games", "goalie_games"))
    res = pd.read_parquet(settings.RAW_DIR / "results_history.parquet")
    new = pd.read_parquet(settings.WORK_DIR / "results.parquet")  # recent days: no venue columns, so none is neutral
    res = pd.concat([res, new[~new.game_id.isin(res.game_id)].assign(neutral_site=False)], ignore_index=True)
    last = pd.to_datetime(res.game_date).max()
    tg, gg = (x[pd.to_datetime(x.game_date) <= last] for x in (tg, gg))
    shots = pd.concat([pd.read_parquet(settings.RAW_DIR / "shots" / f"shots_slim_{s}.parquet") for s in range(FIRST, LAST + 1)])
    start = starters_from_shots(shots)
    late = _starters(gg[~gg.game_id.isin(start.game_id)]).rename(columns={"goalie_id": "starter_id"})
    start = pd.concat([start, late[["game_id", "team", "starter_id"]]], ignore_index=True)
    games = build_games(tg, gg, res, start.astype({"starter_id": "Int64"}), last_season=LAST)
    return games[games.season.between(FIRST, LAST)].reset_index(drop=True), tg, gg


def model_chances(games, tg, gg, late_days=0) -> np.ndarray:
    """The D54 score model's home-win chance. late_days=1 hides the last day's games from the ratings."""
    sim, sp = load_model()
    if late_days:
        tg, gg = (x.assign(game_date=pd.to_datetime(x.game_date) + pd.Timedelta(days=late_days)) for x in (tg, gg))
    d = expected_goals(games, tg, gg, RatingParams.load(), unlock_locked=True).reset_index(drop=True)
    d["home_n"] = d["away_n"] = 0        # rating uncertainty was dropped in D54, so games played do not matter
    assert not sp["sigma0"]
    p, h, a = tables(d, sim, sp, lattice(sim))
    return market_free_moneyline(p, h, a, sim)


def slope_move(gap, move) -> float:
    return float(np.polyfit(gap, move, 1)[0])


def slope_result(gap, market, won) -> float:
    """Coefficient on the gap in a logistic regression of the winner, the market's log-odds as a fixed offset."""
    x, b = np.column_stack([np.ones_like(gap), gap]), np.zeros(2)
    for _ in range(25):
        p = 1 / (1 + np.exp(-(market + x @ b)))
        b = b + np.linalg.solve(x.T @ (x * (p * (1 - p))[:, None]), x.T @ (won - p))
    return float(b[1])


def believe(p_model, p_market, w):
    """Our betting chance: the market's, moved the share w of the way to the model's (on the log-odds scale)."""
    m = _logit(np.asarray(p_market, float))
    return 1 / (1 + np.exp(-(m + w * (_logit(np.asarray(p_model, float)) - m))))


def slopes(d, model="p", start="open", end="close", boot=BOOT) -> dict:
    """w_move and w_result with 95% ranges (whole game days resampled)."""
    mk, gap = _logit(d[start].to_numpy()), _logit(d[model].to_numpy()) - _logit(d[start].to_numpy())
    move, won = _logit(d[end].to_numpy()) - mk, d.home_win.to_numpy(float)
    f = lambda i: (slope_move(gap[i], move[i]), slope_result(gap[i], mk[i], won[i]))
    groups = [np.asarray(v) for v in pd.Series(np.arange(len(d))).groupby(pd.to_datetime(d.game_date).to_numpy()).indices.values()]
    r = np.random.default_rng(SEED)
    b = np.array([f(np.concatenate([groups[k] for k in r.integers(0, len(groups), len(groups))])) for _ in range(boot)])
    v, lo, hi = f(np.arange(len(d))), *np.percentile(b, [2.5, 97.5], axis=0)
    return dict(n=len(d), move=(v[0], lo[0], hi[0]), result=(v[1], lo[1], hi[1]))


def choose(s) -> float:
    """D56's rule for the share of a gap to believe."""
    (m, lo, _), (r, rlo, rhi) = s["move"], s["result"]
    if lo <= 0:
        return 0.0
    return m if rlo <= m <= rhi else max(0.0, min(m, r))


def bets(d, w, bars, limit=LIMIT, cap=MAX_PLAYS) -> pd.DataFrame:
    """The bets D56's rule makes at the opening price: best EV first, at most 3 a day. w = one number or one per game."""
    p, rows = believe(d.p, d.open, w), []
    for side, q, mk, md, price, close, won in (
            ("home", p, d.open, d.p, d.open_home, d.close, d.home_win), ("away", 1 - p, 1 - d.open, 1 - d.p, d.open_away, 1 - d.close, ~d.home_win)):
        dec = price.map(american_to_decimal).to_numpy()
        ev = q * dec - 1
        ok = (ev > 0) & (ev >= np.where(price >= 111, bars[1], bars[0])) & ((md - mk).abs().to_numpy() <= limit)
        rows.append(pd.DataFrame(dict(season=d.season, day=d.game_date, side=side, ev=ev, gap=md - mk, clv=dec * close - 1,
                                      units=np.where(won, dec - 1, -1.0)))[ok])
    b = pd.concat(rows).sort_values(["day", "ev"], ascending=[True, False], kind="stable")
    return b.groupby("day").head(cap)


def own_log(d) -> pd.DataFrame:
    """Our own odds log (from Dec 8 2026), one row per game: the first snapshot, the morning one the card bets at, and
    the last before the start. Fair chance (Pinnacle first) and best US prices, as on the card."""
    o = pd.read_parquet(settings.WORK_DIR / "odds_log.parquet")
    o["t"], o["start"] = pd.to_datetime(o.taken_at, utc=True, format="ISO8601"), pd.to_datetime(o.commence_utc, utc=True)
    o = o[o.t < o.start]
    o["game_date"] = o.start.dt.tz_convert("America/Chicago").dt.tz_localize(None).dt.normalize()
    early = o[o.t.dt.tz_convert("America/Chicago").dt.tz_localize(None) < o.game_date + pd.Timedelta(hours=9)]
    out = d[["game_date", "home", "away", "season", "p", "home_win"]]
    for name, s, pick in (("first", o, "min"), ("am", early, "max"), ("last", o, "max")):
        f = fair_and_best(s[s.t == s.groupby("game").t.transform(pick)]).drop(columns="commence_utc")
        f["game_date"] = f.game.map(o.groupby("game").game_date.last()).astype(d.game_date.dtype)
        f = f[["game_date", "home", "away", "fair_home", "taken_at", "best_home_price", "best_away_price"]].rename(
            columns={"fair_home": name, "taken_at": f"{name}_at", "best_home_price": f"{name}_home", "best_away_price": f"{name}_away"})
        out = out.merge(f, on=["game_date", "home", "away"])
    return out.dropna().reset_index(drop=True)


def own_report(d, w) -> list:
    k = own_log(d)
    L = ["## Our own odds log (reported only)", "", f"{len(k)} games, {k.game_date.min():%Y-%m-%d} to {k.game_date.max():%Y-%m-%d}.", "",
         "| Price compared with | Games | Line moves toward us | Results |", "|---|---|---|---|"]
    for name, at in (("First snapshot", "first"), ("5 a.m. snapshot", "am")):
        g = k[k[f"{at}_at"] < k.last_at]
        x = slopes(g, start=at, end="last")
        L.append(f"| {name} | {len(g)} | {pct(x['move'])} | {pct(x['result'])} |")
    cost = k.am_home.map(_prob) + k.am_away.map(_prob)
    L += ["", f"Best US prices at 5 a.m. add up to {cost.mean():.2%} (100% = no margin at all).", "",
          "Bets at those 5 a.m. best prices, no daily cap and no 8-point limit:", "",
          "| Share believed, EV bar | Bets | Per season | Average claimed EV | CLV vs fair close | Beat the close | Return |", "|---|---|---|---|---|---|---|"]
    k = k.rename(columns={"am": "open", "am_home": "open_home", "am_away": "open_away", "last": "close"})
    for share in (w, 1.0):
        L += [bet_row(f"{share:.2f}, {n}", bets(k, share, b, 1.0, 99), len(k) / 1312) for n, b in BARS.items()]
    return L


def pct(x):
    return f"{x[0]:.2f} ({x[1]:.2f} to {x[2]:.2f})"


def bet_row(name, b, seasons) -> str:
    if b.empty:
        return f"| {name} | 0 | 0 | | | | |"
    se = lambda x: x.std() / np.sqrt(len(x)) if len(x) > 1 else np.nan
    return (f"| {name} | {len(b)} | {len(b) / seasons:.0f} | {b.ev.mean():+.1%} | {b.clv.mean():+.2%} (+/- {1.96 * se(b.clv):.2%}) | "
            f"{(b.clv > 0).mean():.0%} | {b.units.mean():+.1%} (+/- {1.96 * se(b.units):.1%}) |")


def report(d) -> list:
    s = slopes(d)
    w = choose(s)
    by = {y: slopes(g) for y, g in d.groupby("season")}
    stable = all(by[y]["move"][0] > 0 for y in (2023, 2024, 2025) if y in by)
    gap = (d.p - d.open).abs()
    big, small = slopes(d[gap > LIMIT]), slopes(d[gap <= LIMIT])
    drop_limit = big["move"][0] >= small["move"][0] and big["move"][1] > 0
    L = ["# How much of our gap to the opening price is real? (D56)", "",
         f"{len(d):,} games, {d.game_date.min():%Y-%m-%d} to {d.game_date.max():%Y-%m-%d}. Score model (D54), projected goalies.", "",
         f"**Share of a gap to believe: w = {w:.3f}.** Stable across full seasons: {'yes' if stable else 'NO'}. "
         f"8-point limit: {'dropped' if drop_limit else 'kept'}.", "",
         "| Games | Count | Line moves toward us (w_move) | Results (w_result) |", "|---|---|---|---|"]
    row = lambda name, x: f"| {name} | {x['n']:,} | {pct(x['move'])} | {pct(x['result'])} |"
    L += [row("All", s), *[row(f"{y}-{(y + 1) % 100}", x) for y, x in by.items()], row("Gap up to 8 points", small), row("Gap over 8 points", big),
          row("Real starting goalies", slopes(d, "p_real")), row("Ratings one day older", slopes(d, "p_old")), ""]
    L += [f"Distance from the opener, points: sd {(d.p - d.open).std() * 100:.1f}, over 3: {(gap > .03).mean():.0%}, over 5: "
          f"{(gap > CHECK).mean():.0%}, over 8: {(gap > LIMIT).mean():.0%}. Opener to close, sd {(d.close - d.open).std() * 100:.1f}.", ""]
    L += ["## By size of gap (side we like more than the opener)", "| Gap, points | Games | Average gap | Line moved our way | We said | Opener said | Close said | Won |",
          "|---|---|---|---|---|---|---|---|"]
    sg = np.sign(d.p - d.open)
    side = lambda x: np.where(sg > 0, x, 1 - x)
    v = pd.DataFrame(dict(g=gap * 100, p=side(d.p), o=side(d.open), c=side(d.close), w=side(d.home_win.astype(float))))
    for lo, hi in ((0, 2), (2, 3), (3, 5), (5, 8), (8, 100)):
        k = v[(v.g > lo) & (v.g <= hi)]
        L.append(f"| {lo} to {hi} | {len(k):,} | {k.g.mean():.1f} | {(k.c - k.o).mean() * 100:+.2f} | {k.p.mean():.1%} | {k.o.mean():.1%} "
                 f"| {k.c.mean():.1%} | {k.w.mean():.1%} (+/- {1.96 * np.sqrt((k.c * (1 - k.c)).sum()) / len(k):.1%}) |")
    seasons = len(d) / 1312
    loo = d.season.map({y: choose(slopes(d[d.season != y], boot=500)) for y in by})
    head = ["| EV bar | Bets | Per season | Average claimed EV | CLV vs fair close | Beat the close | Return |", "|---|---|---|---|---|---|---|"]
    L += ["", f"## Bets at the opening price, w fitted on the other seasons ({', '.join(f'{y}: {x:.3f}' for y, x in loo.groupby(d.season).first().items())})", "", *head,
          *[bet_row(n, bets(d, loo.to_numpy(), b), seasons) for n, b in BARS.items()], "",
          "## The same without the 8-point limit", "", *head,
          *[bet_row(n, bets(d, loo.to_numpy(), b, 1.0), seasons) for n, b in BARS.items()], "",
          "## The same with no shrink (w = 1)", "", *head,
          bet_row("today's 3% / 5%, 8-point limit", bets(d, 1.0, BARS["today's 3% / 5%"]), seasons),
          bet_row("today's 3% / 5%, no limit", bets(d, 1.0, BARS["today's 3% / 5%"], 1.0), seasons), ""]
    return L + own_report(d, w)


def run(out, fetch=False) -> int:
    folder, path = results_dir(out), settings.WORK_DIR / "open_close.parquet"
    games, tg, gg = load_games()
    if fetch or not path.exists():
        fetch_prices(games.game_date.max()).to_parquet(path)
    prices = pd.read_parquet(path)
    guess = fallback_starters(games, gg)
    games = games.assign(p=model_chances(guess, tg, gg), p_real=model_chances(games, tg, gg), p_old=model_chances(guess, tg, gg, 1),
                         game_date=pd.to_datetime(games.game_date))
    prices["game_date"] = prices.game_date.astype(games.game_date.dtype)
    d = games.merge(prices, on=["game_date", "home", "away"], validate="one_to_one").reset_index(drop=True)
    d["home_win"] = d.home_win.astype(bool)
    d.drop(columns=["venue"], errors="ignore").to_parquet(folder / "edge_shrink_games.parquet")
    L = report(d)
    L.insert(3, f"Games with prices, by season: " + ", ".join(
        f"{y}: {(d.season == y).sum():,} of {(games.season == y).sum():,}" for y in range(FIRST, LAST + 1)) + ".")
    (folder / "report.md").write_text("\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--out", required=True)
    a.add_argument("--fetch", action="store_true")
    v = a.parse_args()
    sys.exit(run(v.out, v.fetch))
