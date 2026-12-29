"""The card's model since D61, the opening-line formula (edge search idea 11): predicts where tonight's moneyline and total will close,
from what sportsbooks charged for each team's recent games, how those lines moved, our score model, rest and missing regulars.
Uses past betting lines on purpose (Ryne, D61). Numbers fitted on 2023-24 and 2024-25 only (scripts/studies/edge_frozen.json).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from nhl import settings
from nhl.card.odds import US_BOOKS, _prob, devig_power
from nhl.card.plays import MODEL, american_to_decimal
from nhl.card.slate import today_rows
from nhl.engine.calibrate import _logit
from nhl.engine.ratings import _norm_id, expected_goals
from nhl.engine.scoretable import adjusted_goals, home_win, overtime_home_chance, price_tables
from nhl.teams import full_name_to_code
from scripts.studies import edge_search as es, edge_totals as et
from scripts.studies.edge_shrink import ODDS, _events, _get, _prices

FROZEN = json.loads((Path(es.__file__).with_name("edge_frozen.json")).read_text())
BAR = FROZEN["bar"]
MIN_PRICED = 0.9      # share of the season's games that must have prices; fewer = no plays
PRICE_COLS = ["home", "away", "commence_utc", "book", "side", "line", "american"]
TOTAL_COLS = ["date", "game_id", "commence_utc", "home", "away", "side", "line", "american", "book", "decimal", "goals", "ev", "bar",
              "stake_flat", "result", "units", "clv", "taken_at", "model"]


def _total(k) -> dict:
    """{line, over, under} from one of ESPN's open / close / current blocks (decimal prices)."""
    t = k.get("total") or {}
    return dict(line=pd.to_numeric(str(t.get("american", t.get("alternateDisplayValue"))).replace("+", ""), errors="coerce"),
                **{s: (k.get(s) or {}).get("decimal", np.nan) for s in ("over", "under")})


def _history_row(e) -> dict | None:
    """One finished game's opening and closing prices, or None if ESPN has none."""
    items = _get(ODDS.format(e["id"])).get("items", [])
    p = _prices(e["id"], items)
    if p is None:
        return None
    x = next(i for i in items if i["provider"]["name"] == p["book"])
    return {**e, **p, **{f"{w}_{k}": v for w in ("open", "close") for k, v in _total(x.get(w) or {}).items()}}


def update_history(day, tg, warns) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(lines, minutes) of this season's games before `day`: saved in work/, only missing games are downloaded.
    ESPN shows no odds to GitHub's machines on the West Coast (seen 2026-12-29): after 5 blanks in a row we stop asking for prices."""
    day = pd.Timestamp(day)
    g = tg[(tg.season == settings.season_of(day.date())) & tg.is_home.astype(bool) & ~tg.playoff.astype(bool)]
    g = g.assign(game_date=pd.to_datetime(g.game_date)).rename(columns={"team": "home", "opponent": "away"})
    g = g[g.game_date < day][["game_id", "season", "game_date", "home", "away"]]
    paths = [settings.WORK_DIR / f"{n}.parquet" for n in ("line_history", "skater_minutes")]
    lines, mins = (pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=["game_id"]) for p in paths)
    need = g[~g.game_id.isin(lines.game_id) | ~g.game_id.isin(mins.game_id)]
    new_l, new_m, blank = [], [], 0
    for d, x in need.groupby("game_date"):
        for e in _events(f"{d:%Y%m%d}"):
            r = x[(x.home == e["home"]) & (x.away == e["away"])]
            if r.empty:
                continue
            r = r.iloc[0]
            if r.game_id not in set(lines.game_id) and blank < 5:
                p = _history_row(e)
                blank = 0 if p else blank + 1
                if p:
                    new_l.append({**r, **p})
            if r.game_id not in set(mins.game_id):
                new_m += es.ice_times(pd.Series(dict(id=e["id"], game_id=r.game_id)))
    if new_l:
        lines = pd.concat([lines, pd.DataFrame(new_l)], ignore_index=True)
        lines.to_parquet(paths[0], index=False)
    if new_m:
        mins = pd.concat([mins, pd.DataFrame(new_m, columns=["game_id", "side", "player", "minutes"])], ignore_index=True)
        mins.to_parquet(paths[1], index=False)
    lines, mins = lines[lines.game_id.isin(g.game_id)], mins[mins.game_id.isin(g.game_id)]
    for name, n in (("prices", lines.game_id.nunique()), ("line-ups", mins.game_id.nunique())):
        if len(g) and n < MIN_PRICED * len(g):
            raise ValueError(f"only {n} of this season's {len(g)} past games have {name}")
        if n < len(g):
            warns.append(f"{len(g) - n} of this season's {len(g)} past games have no {name} from ESPN: left out.")
    return lines, mins.merge(g, on="game_id")


def current_prices(table, totals) -> pd.DataFrame:
    """DraftKings' price on offer now: home, away, now_home, now_away, line, over, under (decimal). table = odds_table's snapshot,
    totals = totals_table. Not from ESPN: it hides odds from some of GitHub's machines."""
    m = table[table.book == "draftkings"].assign(side=lambda x: "now_" + x.side).pivot_table(
        index=["home", "away", "commence_utc"], columns="side", values="american", aggfunc="first").reindex(columns=["now_home", "now_away"]).reset_index()
    t = totals[totals.book == "draftkings"].assign(dec=lambda x: x.american.map(american_to_decimal).astype(float)).pivot_table(
        index=["home", "away", "commence_utc", "line"], columns="side", values="dec", aggfunc="first").reindex(columns=["over", "under"]).reset_index()
    return m.merge(t.drop_duplicates(["home", "away", "commence_utc"]), on=["home", "away", "commence_utc"], how="left")


def _last10(tg, value) -> dict:
    t = tg.assign(day=pd.to_datetime(tg.game_date), v=value.astype(float)).sort_values("day", kind="stable")
    return {k: (g.day.to_numpy(), g.v.to_numpy()) for k, g in t.groupby(["team", "season"])}


def _form(by, team, season, day, less=0.0) -> float:
    """Average over the team's last 10 games two or more days old, minus `less`; 0 with under 3 games."""
    days, v = by.get((team, season), (np.array([], "datetime64[ns]"), np.array([])))
    v = v[:np.searchsorted(days, np.datetime64(day - pd.Timedelta(days=1)))][-10:]
    return v.mean() - less if len(v) >= 3 else 0.0


def score_model(games, starters, tg, gg, extra_tg, params, sim, sp) -> pd.DataFrame:
    """The score model's home chance and total goals without yesterday's games in the ratings, as the formula was fitted."""
    rows = today_rows(games, starters, pd.concat([tg, extra_tg], ignore_index=True) if len(extra_tg) else tg)
    known = {_norm_id(x) for x in gg.goalie_id.dropna()}
    for s in ("home", "away"):
        rows[f"{s}_starter_id"] = rows[f"{s}_starter_id"].where(rows[f"{s}_starter_id"].map(_norm_id).isin(known), pd.NA)
    late = [x.assign(game_date=pd.to_datetime(x.game_date) + pd.Timedelta(days=1)) for x in (tg, gg)]
    x = expected_goals(rows, *late, params, unlock_locked=True)
    h, a = adjusted_goals(x.home_xg, x.away_xg, x.league_goals, x.neutral, x.game_date, sim, sp, params.home_ice)
    return pd.DataFrame(dict(game_id=rows.game_id, p=home_win(price_tables(h, a, 0.0, sim, sp), overtime_home_chance(h, a, sim)),
                             goals=np.asarray(h) + np.asarray(a)))


def predict(games, now, lines, mins, tables, extra, models) -> pd.DataFrame:
    """One row per game: p_close (expected no-vig closing chance of the home side) and goals_close (expected closing total in goals).
    now = current_prices (tonight only); tables = (team_games, goalie_games); extra = rows of both missing from the tables (last night's, and games still to be played before these); models = card.load_models()."""
    (tg, gg), (xtg, xgg) = tables, extra
    day = pd.Timestamp(games.game_date.iloc[0])
    tg, gg = tg[pd.to_datetime(tg.game_date) < day], gg[pd.to_datetime(gg.game_date) < day]
    plus = lambda a, b: pd.concat([a, b[~b.game_id.isin(a.game_id)]], ignore_index=True) if len(b) else a  # noqa: E731
    all_tg, all_gg = plus(tg, xtg), plus(gg, xgg)
    done = all_tg[all_tg.goals_for.notna()]   # extra may hold games not played yet (D62)
    d = games[["game_id", "season", "home", "away"]].assign(game_date=day).merge(now, on=["home", "away"])
    ok = d.now_home.notna() & d.now_away.notna()
    d = d[ok].reset_index(drop=True)
    if d.empty:
        return pd.DataFrame(columns=["game_id", "p_close", "goals_close"])
    d["open"] = [devig_power(_prob(h), _prob(a))[0] for h, a in zip(d.now_home, d.now_away)]   # the price on offer stands in for the opener
    lines = lines.assign(game_date=pd.to_datetime(lines.game_date))
    old = lines.assign(open=[devig_power(_prob(h), _prob(a))[0] for h, a in zip(lines.open_home, lines.open_away)],
                       close=[devig_power(_prob(h), _prob(a))[0] for h, a in zip(lines.close_home, lines.close_away)])
    key = ["game_id", "season", "game_date", "home", "away"]
    likely = es.early_goalies(d[key], all_gg)
    st = pd.concat([likely[["game_id", s, f"{s}_starter_id"]].rename(columns={s: "team", f"{s}_starter_id": "goalie_id"}) for s in ("home", "away")])
    m = score_model(games[games.game_id.isin(d.game_id)].reset_index(drop=True), st, tg, gg, xtg, *models).set_index("game_id").loc[d.game_id]
    # moneyline
    d["gap"] = _logit(m.p.to_numpy()) - _logit(d.open.to_numpy())
    c = old[key].assign(mkt_h=old.close)
    past = es.goalie_tables(d, c, d[key], all_gg)
    d["mkt_gap_g"] = np.nan_to_num(es.market_rating(d, c, all_tg, goalies=past) - _logit(d.open.to_numpy()))
    by = _last10(done, done.goals_for - done.goals_against)
    d["form"] = [_form(by, h, s, day) - _form(by, a, s, day) for h, a, s in zip(d.home, d.away, d.season)]
    d["home_tired"], d["away_tired"] = es.played_yesterday(d, all_tg)
    toi = mins.assign(team=np.where(mins.side == "home", mins.home, mins.away), game_date=pd.to_datetime(mins.game_date))
    d["load"] = es.missing_load(toi, d)
    move = lambda q, v, away: es.past_moves(pd.concat([q[key], d[key]], ignore_index=True), np.r_[v, np.zeros(len(d))], away)[-len(d):]  # noqa: E731
    d["drift"] = move(old, (_logit(old.close) - _logit(old.open)).to_numpy(), -1)
    f = FROZEN["moneyline"]
    x = [k for k in f if k != "const"]
    d["p_close"] = es.predicted_close(d, x, np.array([f["const"], *(f[k] for k in x)]))
    # total
    t = et.clean(old[key + [f"{w}_{k}" for w in ("open", "close") for k in ("line", "over", "under")]])
    price = d.line.between(4.5, 8.5) & d.over.between(1.5, 2.8) & d.under.between(1.5, 2.8)
    d["goals_open"] = [et.implied_goals(n, o, u) if k else np.nan for n, o, u, k in zip(d.line, d.over, d.under, price)]
    log_open = np.log(d.goals_open.to_numpy())
    d["mkt_gap"] = np.nan_to_num(et.market_goals(d, t[key].assign(goals=t.close), all_tg) - log_open)
    d["gap"] = np.log(m.goals.to_numpy()) - log_open
    total = (done.goals_for + done.goals_against).astype(float)
    by = _last10(done, total)
    d["form"] = [_form(by, h, s, day, total.mean()) + _form(by, a, s, day, total.mean()) for h, a, s in zip(d.home, d.away, d.season)]
    d["tired"] = np.sum(et.tired(d, all_tg), axis=0)
    d["load"] = es.missing_load(toi, d, total=True)
    d["drift"] = move(t, np.log(t.close / t.open).to_numpy(), 1)
    f = FROZEN["totals"]
    d["goals_close"] = np.exp(log_open + f["const"] + sum(f[k] * d[k] for k in f if k != "const"))
    return d[["game_id", "p_close", "goals_close"]]


def totals_table(js) -> pd.DataFrame:
    """Every regulated US book's total from The Odds API's answer: home, away, commence_utc, book, side (over / under), line, american."""
    return pd.DataFrame([dict(home=full_name_to_code(e["home_team"]), away=full_name_to_code(e["away_team"]), commence_utc=e["commence_time"],
                              book=b["key"], side=o["name"].lower(), line=float(o["point"]), american=o["price"])
                         for e in js for b in e["bookmakers"] if b["key"] in US_BOOKS for m in b["markets"] if m["key"] == "totals"
                         for o in m["outcomes"] if o.get("point") is not None],
                        columns=PRICE_COLS)


def total_value(goals, line, side, dec) -> float:
    """Profit per unit staked on a total when the game's expected goals are `goals` (a push gives the stake back)."""
    p = [float(v[0]) for v in et.over_under(goals, line)]
    return p[side == "under"] * dec + (1 - sum(p)) - 1


def total_plays(priced, totals, taken_at, now) -> pd.DataFrame:
    """The best-value total per game, if it clears the bar. priced = games with goals_close."""
    rows = []
    for r in priced.dropna(subset=["goals_close"]).merge(totals, on=["home", "away"], suffixes=("_g", "")).itertuples():
        start = pd.Timestamp(r.commence_utc)
        if start <= now or start.tz_convert("America/Chicago").date() != pd.Timestamp(r.game_date).date():
            continue
        dec = american_to_decimal(r.american)
        rows.append(dict(date=pd.Timestamp(r.game_date).date(), game_id=r.game_id, commence_utc=r.commence_utc, home=r.home, away=r.away, side=r.side,
                         line=r.line, american=r.american, book=r.book, decimal=dec, goals=r.goals_close,
                         ev=total_value(r.goals_close, r.line, r.side, dec), bar=BAR, stake_flat=1.0, result="open", taken_at=taken_at, model=MODEL))
    out = pd.DataFrame(rows, columns=TOTAL_COLS).sort_values("ev", ascending=False, kind="stable").drop_duplicates("game_id")
    return out[out.ev > BAR].reset_index(drop=True)


def settle_totals(log, results, lines, today) -> pd.DataFrame:
    """Settle total bets dated before today, and fill in a closing value that was missing. results = game_id, home_goals, away_goals (the shootout winner's extra goal counts, as
    sportsbooks do). CLV = value of the price taken at ESPN's closing total; blank if that is missing. Open after 3 days = void."""
    log, res, cl = log.astype({"units": float, "clv": float}), results.drop_duplicates("game_id").set_index("game_id"), lines.drop_duplicates("game_id").set_index("game_id")
    for i, r in log[((log.result == "open") | log.clv.isna()) & (pd.to_datetime(log.date) < pd.Timestamp(today))].iterrows():
        if r.result == "open":
            g = res.home_goals.get(r.game_id, np.nan) + res.away_goals.get(r.game_id, np.nan)
            if pd.isna(g):
                if (pd.Timestamp(today) - pd.Timestamp(r.date)).days >= 3:
                    log.loc[i, ["result", "units"]] = ["void", 0.0]
                continue
            won = g > r.line if r.side == "over" else g < r.line
            log.loc[i, ["result", "units"]] = ["push", 0.0] if g == r.line else ["win", r.decimal - 1] if won else ["loss", -1.0]
        if r.game_id in cl.index:
            c = cl.loc[r.game_id, ["close_line", "close_over", "close_under"]].astype(float)
            if c.notna().all():
                log.loc[i, "clv"] = total_value(et.implied_goals(*c), r.line, r.side, r.decimal)
    return log
