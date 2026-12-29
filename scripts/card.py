"""The daily card (D44). `morning`: settle yesterday's open plays, score yesterday's goalie projections, then
price tonight's games, take an odds snapshot, pick the plays and write cards/card_<date>.md. `close`: only add an
odds snapshot to work/odds_log.parquet (a game's closing line = the last snapshot before it starts). `recheck`: the goalie watch (D50): flag plays whose starting goalie changed and print ALERT lines.
`cashout`: save what a sportsbook paid on a bet that was cashed out after a goalie alert (D53).
Usage: python -m scripts.card morning|recheck|close [--date YYYY-MM-DD]   (date defaults to today in Central time)
       python -m scripts.card cashout --date YYYY-MM-DD --team DET --stake 50 --cash 46
Exit 1 if today's data report says BLOCK (no card is written).
"""
import argparse
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from nhl import settings
from nhl.card import opening
from nhl.card.cashouts import goalie_status, summary, table, with_cash_cols
from nhl.card.goalies import _starters, fetch_dailyfaceoff, parse_dailyfaceoff, project, score_projections
from nhl.card.odds import fair_and_best, fetch_odds, odds_table
from nhl.card.plays import LOG_COLS, OLD_MODEL, american_to_decimal, append_day, cashed_out, plays, settle
from nhl.card.slate import price_slate, slate, split_unknown_venues
from nhl.engine import scoretable
from nhl.engine.ratings import RatingParams, _norm_id
from nhl.ingest.nhl_api import fetch_json, parse_scores
from nhl.settings import season_of
from nhl.teams import UnknownTeam, normalize_column

CT = ZoneInfo("America/Chicago")
# per-play goalie columns the re-check keeps up to date (D50); the last check before the start is the close state
WATCH_COLS = ["recheck_note", "goalie_close", "goalie_close_confirmed", "opp_goalie_close", "goalie_checked_at",
              "alert_sent"]


def load_models():
    """The committed model (D55): ratings.json, sim.json with the score model's late-game rates, and score.json."""
    from scripts.studies.history_run import load_sim
    sp = scoretable.load_params()
    return RatingParams.load(), {**load_sim(), **sp["late"]}, sp


def fetch_results(day) -> pd.DataFrame:
    """One day's games: final scores (NaN if not final) and the schedule's state (OK, PPD, CNCL...)."""
    scores = parse_scores(fetch_json(f"/score/{day}"))[["game_id", "home_goals", "away_goals"]]
    js = fetch_json(f"/schedule/{day}")
    states = pd.DataFrame([dict(game_id=g["id"], schedule_state=g.get("gameScheduleState"))
                           for d in js.get("gameWeek", []) if str(d["date"]) == str(day) for g in d.get("games", [])],
                          columns=["game_id", "schedule_state"])
    return states.merge(scores, on="game_id", how="outer")


def last_night(day) -> pd.DataFrame:
    """Final games of the day before `day` from the NHL score feed (parse_scores columns)."""
    return parse_scores(fetch_json(f"/score/{day - timedelta(days=1)}"))


def box_starters(game_id) -> pd.DataFrame:
    """Starting goalies of one finished game from its NHL box score: game_id, team, starter_id."""
    d = fetch_json(f"/gamecenter/{game_id}/boxscore")
    rows = [dict(game_id=d["id"], team=d[side]["abbrev"], starter_id=g["playerId"])
            for side in ("homeTeam", "awayTeam") for g in d["playerByGameStats"][side]["goalies"] if g.get("starter")]
    out = pd.DataFrame(rows, columns=["game_id", "team", "starter_id"])
    out["team"] = normalize_column(out.team)
    return out


def _like(value, example):
    """A game date in the same type as the tables' (date, Timestamp or text), so the two can be mixed."""
    t = pd.Timestamp(value)
    return t.date() if type(example) is date else t if isinstance(example, pd.Timestamp) else str(t.date())


def fill_last_night(scores, team_games, goalie_games, starters_of) -> tuple[pd.DataFrame, pd.DataFrame, list]:
    """D49: the 5 a.m. tables can lack last night's games. Rows for each final game in `scores` that team_games does
    not hold yet (goals, no xG), plus its starting goalies from starters_of(game_id) for the goalie fallback.
    Returns (team rows, goalie rows, notes for the card)."""
    miss = scores[~scores.game_id.isin(team_games.game_id)]
    ex = team_games.game_date.iloc[0] if len(team_games) else ""
    t_rows, g_rows, notes = [], [], []
    for g in miss.itertuples():
        day, season = _like(g.game_date, ex), season_of(pd.Timestamp(g.game_date).date())
        sides = ((g.home, g.away, True, g.home_goals, g.away_goals), (g.away, g.home, False, g.away_goals, g.home_goals))
        t_rows += [dict(game_id=g.game_id, season=season, game_date=day, team=t, opponent=o, is_home=h,
                        goals_for=gf, goals_against=ga, playoff=False) for t, o, h, gf, ga in sides]
        try:
            st = starters_of(g.game_id)
        except Exception as e:
            notes.append(f"No box score for {g.away} @ {g.home} last night ({e}): the goalie fallback cannot see who "
                         "started there.")
            continue
        g_rows += [dict(game_id=g.game_id, season=season, game_date=day, team=r.team, goalie_id=r.starter_id,
                        ice_time_s=3600.0) for r in st.itertuples()]
    return (pd.DataFrame(t_rows).reindex(columns=team_games.columns),
            pd.DataFrame(g_rows).reindex(columns=goalie_games.columns), notes)


def _last_night(day, tg, gg, warns) -> tuple[pd.DataFrame, pd.DataFrame, bool]:
    """(team rows, goalie rows, hold) for last night's games missing from the tables; hold = feed unreadable."""
    try:
        scores = last_night(day)
    except Exception as e:
        warns.append(f"Could not read last night's games from the NHL feed ({e}): rest and last results may be "
                     "stale, so no plays today. Re-run the card once the feed is back.")
        return tg.iloc[:0], gg.iloc[:0], True
    extra_tg, extra_gg, notes = fill_last_night(scores, tg, gg, box_starters)
    if len(extra_tg):
        warns.append(f"Last night's games of {', '.join(sorted(set(extra_tg.team)))} were not in the data yet: filled "
                     "in from the NHL feed (rest, travel and last result). Their xG reaches the ratings tomorrow.")
    warns.extend(notes)
    return extra_tg, extra_gg, False


def _plus(a, b):
    return a if b.empty else pd.concat([a, b], ignore_index=True)


def _read(name):
    p = settings.WORK_DIR / name
    return pd.read_parquet(p) if p.exists() else None


def _write(df, name):
    settings.WORK_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(settings.WORK_DIR / name, index=False)


def _write_log(log):
    """Save the bet log and, next to it, the cash-out record made from it (D53). Rows without a model name are from
    before D55, when the simulator made the picks."""
    log = with_cash_cols(log)
    log["model"] = log.model.fillna(OLD_MODEL) if "model" in log else OLD_MODEL
    _write(log, "bet_log.parquet")
    table(log).to_csv(settings.WORK_DIR / "nhl_cashouts.csv", index=False)


def blocked(day) -> bool:
    """True if the data job's report for `day` says BLOCKED."""
    p = settings.REPORT_DIR / f"data_{day}.md"
    return p.exists() and "**BLOCKED" in p.read_text()


def model_status() -> str:
    """One truthful line about the model's grade (one-time result recorded in D54)."""
    return ("Opening-line formula, live on paper by Ryne's choice (D61). On past games it beat the closing line at DraftKings' "
            "opening prices, but it is NOT VERIFIED on new games, and at our own early-morning prices it showed no edge (19 test bets, -1.1%)")


def snapshot(warns: list):
    """Download odds and append them to odds_log. Returns (table, credits left); (None, None) if no odds."""
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        warns.append("No ODDS_API_KEY set: model prices only, no plays.")
        return None, None
    try:
        js, remaining = fetch_odds(key)
    except Exception as e:  # fetch_odds' message never contains the key
        warns.append(f"Odds download failed ({e}): model prices only, no plays.")
        return None, None
    taken = pd.Timestamp.now("UTC").isoformat()
    parts = []
    for ev in js:
        try:
            parts.append(odds_table([ev], taken))
        except UnknownTeam as e:
            warns.append(f"{e} in the odds feed: that game is skipped.")
    table = pd.concat(parts, ignore_index=True) if parts else odds_table([], taken)
    old = _read("odds_log.parquet")
    _write(pd.concat([old, table], ignore_index=True) if old is not None else table, "odds_log.parquet")
    return table, remaining


def _am(a) -> str:
    return "-" if a is None or pd.isna(a) else f"{int(a):+d}"


def _pct(p) -> str:
    return "-" if p is None or pd.isna(p) else f"{100 * p:.1f}%"


def card_md(day, games, starters, priced, fb, new, remaining, warns, yesterday_lines, names, totals=None) -> str:
    """The card in plain English."""
    L = [f"# NHL card for {pd.Timestamp(day):%A, %B %-d, %Y}", "",
         f"Model status: {model_status()}.", "",
         "**Paper only.** Plays are logged to measure the model, not bet (D44: real money only after the go-live "
         "test on closing-line value is passed).", "",
         f"Odds API credits left: {remaining if remaining is not None else 'not used today'}.", ""]
    if warns:
        L += ["## Warnings", ""] + [f"- WARN: {w}" for w in warns] + [""]
    L += ["## Yesterday", ""] + [f"- {x}" for x in yesterday_lines] + [""]
    if games is None or games.empty:
        return "\n".join(L + ["No NHL games today.", ""])
    name = lambda g: "unknown (counted as average)" if g is None or pd.isna(g) else names.get(_norm_id(g), f"id {g}")
    pr = priced.set_index("game_id")
    L += ["## Tonight's goalies", "",
          "Morning goalies are projections; only \"confirmed\" ones come from a team report.", "",
          "| Team | Projected goalie | From | Confirmed? | Other goalie (used for the backup check) |",
          "|---|---|---|---|---|"]
    for r in starters.itertuples():
        side = "home" if pr.loc[r.game_id, "home"] == r.team else "away"
        L.append(f"| {r.team} | {name(r.goalie_id)} | {r.source} | {'yes' if r.confirmed else 'no'} | "
                 f"{name(pr.loc[r.game_id, f'{side}_alt_goalie'])} |")
    for r in starters.itertuples():
        side = "home" if pr.loc[r.game_id, "home"] == r.team else "away"
        alt = pr.loc[r.game_id, f"{side}_alt_goalie"]
        if alt is None or pd.isna(alt):
            L.append(f"\nNote: {r.team} has used no other goalie this season, so its backup check uses a "
                     "league-average goalie.")
    fbi = fb.set_index(["home", "away"]) if fb is not None and len(fb) else None
    picked = set(zip(new.game_id, new.side))
    L += ["", "## Every game", "",
          "Model % = where the formula expects the home team's fair chance to close. Market % = the same chance from "
          "the betting market now, with the bookmaker's margin taken out. EV = expected profit per 1 unit "
          "bet at the best US price.", "",
          "| Start (Central) | Game (away @ home) | Model home % | Market home % | Best home price | Best away price "
          "| EV home / away | Play? |", "|---|---|---|---|---|---|---|---|"]
    for g in games.sort_values("start_utc").itertuples():
        p = pr.loc[g.game_id, "p_home"]
        o = fbi.loc[(g.home, g.away)] if fbi is not None and (g.home, g.away) in fbi.index else None
        hp, ap = (o.best_home_price, o.best_away_price) if o is not None else (None, None)
        ev = lambda price, q: "-" if price is None or pd.isna(price) or pd.isna(q) else f"{100 * (q * american_to_decimal(price) - 1):+.1f}%"
        play = [s for s in ("home", "away") if (g.game_id, s) in picked]
        L.append(f"| {g.start_utc.tz_convert(CT):%-I:%M %p} | {g.away} @ {g.home} | {_pct(p)} | "
                 f"{_pct(o.fair_home) if o is not None else '-'} | {_am(hp)} | {_am(ap)} | "
                 f"{ev(hp, p)} / {ev(ap, 1 - p)} | {('PLAY ' + getattr(g, play[0])) if play else 'no play'} |")
    L += ["", "## Plays", ""]
    if fb is None:
        L.append("No plays: there are no odds today (see the warning).")
    elif new.empty:
        L.append(f"No plays today: no game cleared the bar ({opening.BAR:.1%} EV).")
    for i, r in enumerate(new.itertuples(), 1):
        L.append(f"{i}. **{r.team} to win** ({r.away} @ {r.home}) at {_am(r.american)} ({r.book}). "
                 f"Model {_pct(r.p_model)}, market {_pct(r.p_fair)}, EV {100 * r.ev:+.1f}%. "
                 "Stake: 1 unit (paper, flat).")
    L += ["", "## Totals (over/under)", ""]
    if "goals_close" in pr:
        L += ["| Game | Expected closing total (goals) |", "|---|---|"]
        L += [f"| {r.away} @ {r.home} | {'-' if pd.isna(r.goals_close) else f'{r.goals_close:.2f}'} |" for r in pr.itertuples()] + [""]
    if totals is None or totals.empty:
        L.append("No totals plays today." if totals is not None else "No totals plays: no prices or no prediction (see the warnings).")
    for i, r in enumerate(() if totals is None else totals.itertuples(), 1):
        L.append(f"{i}. **{r.side.title()} {r.line:g}** ({r.away} @ {r.home}) at {_am(r.american)} ({r.book}). "
                 f"Expected closing total {r.goals:.2f} goals, EV {100 * r.ev:+.1f}%. Stake: 1 unit (paper, flat).")
    return "\n".join(L + [""])


def _formula(day, games, priced, now, tables, extra, models, warns) -> pd.DataFrame:
    """The opening-line formula's numbers (D61): game_id, p_close, goals_close. Blank, with a warning, if past prices are missing."""
    try:
        lines, mins = opening.update_history(day, _plus(tables[0], extra[0]), warns)
        return opening.predict(games, now, lines, mins, tables, extra, models)
    except Exception as e:
        warns.append(f"The opening-line formula could not run ({type(e).__name__}: {e}): no plays.")
        return pd.DataFrame(dict(game_id=priced.game_id, p_close=float("nan"), goals_close=float("nan")))


def _settle_totals(day, warns) -> list:
    """Settle earlier totals bets; returns the lines for the card."""
    log, hist = _read("totals_log.parquet"), _read("line_history.parquet")
    if log is None or log.empty:
        return []
    due = log[(log.result == "open") & (pd.to_datetime(log.date).dt.date < day)]
    try:
        res = [fetch_results(d) for d in sorted(pd.to_datetime(due.date).dt.date.unique())]
        res = pd.concat(res) if res else pd.DataFrame(columns=["game_id", "home_goals", "away_goals"])
        log = opening.settle_totals(log, res, pd.DataFrame(columns=["game_id"]) if hist is None else hist, day)
        _write(log, "totals_log.parquet")
    except Exception as e:
        warns.append(f"Could not settle earlier totals ({e}); they stay open.")
    out = [f"{r.side.title()} {r.line:g} {r.away} @ {r.home} at {_am(r.american)} ({r.date}): {r.result}"
           + ("." if r.result == "open" else f", {r.units:+.2f} units.") for r in log.loc[due.index].itertuples()]
    done = log[log.result.isin(["win", "loss", "push"])]
    c = done.clv.dropna()
    return out + ([f"All settled totals so far: {len(done)}, {done.units.sum():+.2f} units flat"
                   + (f", average closing-line value {c.mean():+.1%} on {len(c)}." if len(c) else ".")] if len(done) else [])


def clv_summary(done: pd.DataFrame, model: str = "") -> str:
    """Totals for settled plays. Plays with no closing-line value (blank) are left out of the CLV numbers."""
    c = done.clv.dropna()
    cl = (f"average closing-line value {100 * c.mean():+.1f}%, beat the close {100 * (c > 0).mean():.0f}% "
          f"({len(c)} of {len(done)} plays have a closing-line value)") if len(c) else "no closing-line value yet"
    return f"All settled plays so far{model and f' ({model})'}: {len(done)}, {done.units.sum():+.2f} units flat, {cl}."


def _yesterday(day, gg, warns) -> tuple[list, object]:
    """Settle open plays from earlier days and score yesterday's goalie projections. Returns (lines, bet log)."""
    lines, log = [], _read("bet_log.parquet")
    due = log[(log.result == "open") & (pd.to_datetime(log.date).dt.date < day)] if log is not None else []
    if len(due):
        try:
            res = pd.concat([fetch_results(d) for d in sorted(pd.to_datetime(due.date).dt.date.unique())])
            log = settle(log, res, _read("odds_log.parquet") if _read("odds_log.parquet") is not None
                         else pd.DataFrame(columns=["game", "taken_at"]), day)
            _write_log(log)
            for r in log.loc[due.index].itertuples():
                if r.result == "open":
                    lines.append(f"{r.team} at {_am(r.american)} ({r.date}): no final score yet, still open.")
                    continue
                if pd.notna(getattr(r, "alert_sent", None)):
                    lines.append(f"{r.team} at {_am(r.american)} ({r.date}): cashed out after a goalie alert, not "
                                 f"counted in the record (if held: {r.result}, {r.units:+.2f} units).")
                    continue
                clv = (f", no closing-line value ({r.clv_note})" if pd.isna(r.clv) else
                       f", closing-line value {100 * r.clv:+.1f}% (close from {r.close_source})")
                lines.append(f"{r.team} at {_am(r.american)} ({r.date}): {r.result}, {r.units:+.2f} units{clv}.")
        except Exception as e:
            warns.append(f"Could not settle earlier plays ({e}); they stay open.")
    done = log[log.result.isin(["win", "loss"]) & ~cashed_out(log)] if log is not None else []
    if len(done):  # one record per model (D55), oldest first
        by = done.model.fillna(OLD_MODEL) if "model" in done else pd.Series(OLD_MODEL, index=done.index)
        lines += [clv_summary(d, m) for m, d in done.groupby(by, sort=False)]
    cash = summary(table(with_cash_cols(log))) if log is not None else ""
    if cash:
        lines.append(cash)
    glog, yday = _read("goalie_log.parquet"), day - timedelta(days=1)
    if glog is not None and (pd.to_datetime(glog.date).dt.date == yday).any():
        actual = _starters(gg)
        actual = actual[pd.to_datetime(actual.game_date).dt.date == yday]
        if actual.empty:
            lines.append("Yesterday's goalie projections: real starters not in the data yet.")
        else:
            sc = score_projections(glog[pd.to_datetime(glog.date).dt.date == yday], actual)
            lines.append("Yesterday's goalie projections right: " + ", ".join(
                f"{r.source} {r.hits} of {r.n}" for r in sc.itertuples()) + ".")
    return lines or ["Nothing to settle."], log


def morning(day, now=None) -> int:
    """now (UTC) is injectable for tests; games that started at or before it are never priced or re-logged."""
    now = pd.Timestamp.now("UTC") if now is None else pd.Timestamp(now)
    if blocked(day):
        print(f"Data report for {day} says BLOCKED: no card.")
        return 1
    warns = []
    if not (settings.REPORT_DIR / f"data_{day}.md").exists():
        warns.append(f"No data report for {day} (reports/data_{day}.md): the morning data job may not have run, "
                     "so the tables may be a day old.")
    tg, gg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet"), pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    ylines, bet_log = _yesterday(day, gg, warns)
    extra_tg, extra_gg, hold = _last_night(day, tg, gg, warns)
    games, skipped = split_unknown_venues(slate(day))
    for g in skipped.itertuples():
        warns.append(f"{g.away} @ {g.home} is at a neutral site we have no location for ({g.venue}): "
                     "game skipped, add the venue to NEUTRAL_VENUES.")
    started = games[pd.to_datetime(games.start_utc, utc=True) <= now]
    games = games[pd.to_datetime(games.start_utc, utc=True) > now].reset_index(drop=True)
    if len(started):
        warns.append(f"{len(started)} game(s) already started ({', '.join(started.away + ' @ ' + started.home)}): "
                     "not priced; their logged goalies and plays are kept as they were.")
    keep = set(started.game_id)
    starters = priced = fb = remaining = totals = None
    new = pd.DataFrame(columns=LOG_COLS)
    if len(games):
        html = fetch_dailyfaceoff(day)
        if html:
            (settings.RAW_DIR / "dailyfaceoff").mkdir(parents=True, exist_ok=True)
            (settings.RAW_DIR / "dailyfaceoff" / f"{day}.html").write_text(html)
        if parse_dailyfaceoff(html).empty:
            warns.append("DailyFaceoff page unreadable: every goalie comes from the fallback rule.")
        starters = project(games, html, _plus(gg, extra_gg), _plus(tg, extra_tg), day)
        _write(append_day(_read("goalie_log.parquet"), starters.assign(date=day), day, keep), "goalie_log.parquet")
        params, sim, sp = load_models()
        priced = price_slate(games, starters, (tg, gg), params, sim, sp, extra_games=extra_tg)
        table, remaining = snapshot(warns)
        prices = pd.DataFrame(columns=opening.PRICE_COLS)
        if table is not None:
            try:
                prices = opening.fetch_totals(os.environ["ODDS_API_KEY"])
            except Exception as e:
                warns.append(f"Totals prices failed ({e}): no totals plays.")
        # D61: the formula's expected closing chance replaces the score model's; the latter is kept for the goalie watch
        offered = opening.current_prices(odds_table([], "") if table is None else table, prices)
        offered = offered[pd.to_datetime(offered.commence_utc, utc=True).dt.tz_convert(CT).dt.date == day].drop(columns="commence_utc")
        priced = priced.rename(columns={"p_home": "p_score"}).merge(
            _formula(day, games, priced, offered, (tg, gg), (extra_tg, extra_gg), (params, sim, sp), warns), on="game_id", how="left")
        for c in ("p_home", "p_home_alt_home_goalie", "p_home_alt_away_goalie"):
            priced[c] = priced.p_close
        ylines += _settle_totals(day, warns)
        if table is not None:
            if priced.goals_close.notna().any():
                totals = opening.total_plays(priced, prices, now.isoformat(), now)
                totals = totals.iloc[:0] if hold else totals
                _write(append_day(_read("totals_log.parquet"), totals, day, keep), "totals_log.parquet")
            fb = fair_and_best(table) if len(table) else pd.DataFrame(columns=["home", "away", "game", "commence_utc",
                                                                                 "fair_home"])
            # the feed also lists later days' games: keep tonight's only (Central day)
            start = pd.to_datetime(fb.commence_utc, utc=True)
            fb = fb[(start.dt.tz_convert(CT).dt.date == day) & (start > now)]  # never price a started game
            new = plays(priced, fb, starters, opening.BAR)
            if hold:
                new = new.iloc[:0]
            if bet_log is not None:  # D52: a bet cashed out today is not placed again
                out_ids = bet_log.game_id[cashed_out(bet_log) & (pd.to_datetime(bet_log.date).dt.date == day)]
                for r in new[new.game_id.isin(out_ids)].itertuples():
                    warns.append(f"{r.away} @ {r.home}: a bet here was cashed out earlier today, so no new play.")
                new = new[~new.game_id.isin(out_ids)].reset_index(drop=True)
        _write_log(append_day(bet_log, new, day, keep))
    names = {_norm_id(i): n for i, n in zip(gg.goalie_id, gg.goalie_name)}
    out = settings.DATA_DIR / "cards"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"card_{day}.md").write_text(card_md(day, games, starters, priced, fb, new, remaining, warns, ylines, names, totals))
    print(f"Card written: {out / f'card_{day}.md'}")
    return 0


def close(day) -> int:
    warns = []
    table, _ = snapshot(warns)
    for w in warns:
        print("WARN:", w)
    print(f"Odds snapshot for {day}: {0 if table is None else table.game.nunique()} games.")
    return 0


def recheck(day, now=None) -> int:
    """Goalie re-check (D44 amendment 4, D50), run by the goalie-watch job: compare today's projected starters with
    the morning card's, record each open play's goalies (the last check before the start = the state at close), flag
    each open play in a game whose starter changed, show its new price, and print an ALERT line when the change
    lowers our side's chance. The logged play and the morning goalie log
    are never rewritten (the goalie log is scored against the real starters). Writes cards/recheck_<day>.md."""
    now = pd.Timestamp.now("UTC") if now is None else pd.Timestamp(now)
    out = settings.DATA_DIR / "cards"
    out.mkdir(parents=True, exist_ok=True)
    lines, warns = [f"# NHL goalie re-check for {day:%A, %B %-d, %Y}", ""], []
    glog, log = _read("goalie_log.parquet"), _read("bet_log.parquet")
    am = glog[pd.to_datetime(glog.date).dt.date == day] if glog is not None else pd.DataFrame()
    if am.empty:
        (out / f"recheck_{day}.md").write_text("\n".join(lines + ["No morning card for today: nothing to re-check."]))
        if log is not None:  # days with no games still refresh the cash-out record (D53)
            _write_log(log)
        return 0
    tg, gg = pd.read_parquet(settings.WORK_DIR / "team_games.parquet"), pd.read_parquet(settings.WORK_DIR / "goalie_games.parquet")
    games, _ = split_unknown_venues(slate(day))
    games = games[(pd.to_datetime(games.start_utc, utc=True) > now) & games.game_id.isin(am.game_id)].reset_index(drop=True)
    extra_tg, extra_gg, _ = _last_night(day, tg, gg, warns)
    gg_x, tg_x = _plus(gg, extra_gg), _plus(tg, extra_tg)
    now_st = project(games, fetch_dailyfaceoff(day), gg_x, tg_x, day)
    cmp = am.merge(now_st, on=["game_id", "team"], suffixes=("_am", "_now"))
    cmp["changed"] = cmp.goalie_id_am.map(_norm_id) != cmp.goalie_id_now.map(_norm_id)
    names = {_norm_id(i): n for i, n in zip(gg.goalie_id, gg.goalie_name)}
    nm = lambda i: names.get(_norm_id(i), "unknown") if pd.notna(i) else "unknown"  # noqa: E731
    lines += ["| Team | Morning | Now | Now confirmed | Changed |", "|---|---|---|---|---|"]
    lines += [f"| {r.team} | {nm(r.goalie_id_am)} | {nm(r.goalie_id_now)} | {'yes' if r.confirmed_now else 'no'} | "
              f"{'**CHANGED**' if r.changed else ''} |" for r in cmp.itertuples()]
    changed = set(cmp.game_id[cmp.changed])
    lines.append("")
    if not changed:
        lines.append("No projected starter changed since the morning card.")
    alerts = []
    if log is not None:
        for c in WATCH_COLS:
            log[c] = log[c].astype(object) if c in log else None
        live = (pd.to_datetime(log.date).dt.date == day) & (log.result == "open") & log.game_id.isin(games.game_id)
        st = {(g, t): (i, c) for g, t, i, c in zip(now_st.game_id, now_st.team, now_st.goalie_id, now_st.confirmed)}
        checked = now.isoformat()
        for i, r in log[live].iterrows():  # goalie state at the last check before the start = the state at close
            opp = r.away if r.side == "home" else r.home
            (g_id, g_conf), (o_id, _) = st.get((r.game_id, r.team), (None, None)), st.get((r.game_id, opp), (None, None))
            log.loc[i, ["goalie_close", "goalie_close_confirmed", "opp_goalie_close", "goalie_checked_at"]] = \
                [_norm_id(g_id), None if g_conf is None else bool(g_conf), _norm_id(o_id), checked]
        todays = log[live & log.game_id.isin(changed)]
        log = with_cash_cols(log)
    if log is not None and len(todays):
        params, sim, sp = load_models()
        priced = price_slate(games[games.game_id.isin(changed)], now_st[now_st.game_id.isin(changed)], (tg, gg),
                             params, sim, sp, extra_games=extra_tg).set_index("game_id")
        lines += ["## Plays in games whose starter changed", ""]
        for i, r in todays.iterrows():
            ph = priced.loc[r.game_id, "p_home"]
            p_new = ph if r.side == "home" else 1 - ph
            if pd.notna(r.get("p_watch")):  # D61: the formula ignores tonight's goalie, so add the score model's change to it
                p_new += r.p_model - r.p_watch
            ev_new = p_new * r.decimal - 1
            ch = cmp[(cmp.game_id == r.game_id) & cmp.changed]
            who = "; ".join(f"{c.team} goalie changed: {nm(c.goalie_id_am)} -> {nm(c.goalie_id_now)}"
                            f" ({'confirmed' if c.confirmed_now else 'not confirmed yet'})" for c in ch.itertuples())
            note = (f"{who}. Model {r.p_model:.1%} -> {p_new:.1%}, EV {r.ev:+.1%} -> {ev_new:+.1%} at "
                    f"{_am(r.american)} ({'still clears' if ev_new >= r.bar else 'now below'} the {r.bar:.0%} bar)")
            log.loc[i, "recheck_note"] = note
            lines.append(f"- {r.team} ({r.away} @ {r.home}): {note}.")
            # D50: alert only when the change makes our side less likely to win, once per goalie state
            key = ";".join(f"{c.team}={_norm_id(c.goalie_id_now)}/{bool(c.confirmed_now)}" for c in ch.itertuples())
            if p_new < r.p_model and log.loc[i, "alert_sent"] != key:
                start = pd.Timestamp(r.commence_utc).tz_convert(CT) if pd.notna(r.commence_utc) else None
                alerts.append(f"ALERT: NHL goalie change hurts your {r.team} bet ({r.away} @ {r.home}"
                              f"{start.strftime(', %-I:%M %p CT') if start is not None else ''}). {who}. "
                              f"Model {r.p_model:.0%} -> {p_new:.0%}, EV {r.ev:+.0%} -> {ev_new:+.0%}. "
                              "Consider cashing out.")
                log.loc[i, "alert_sent"] = key
                if pd.isna(log.loc[i, "cash_alert_at"]):  # D53: the first alert is when Ryne would cash out
                    log.loc[i, ["cash_alert_at", "cash_alert_key", "cash_alert_who", "cash_p_new", "cash_ev_new"]] = \
                        [checked, key, who, p_new, ev_new]
    if log is not None:
        cur = {t: (_norm_id(g), bool(c)) for t, g, c in zip(cmp.team, cmp.goalie_id_now, cmp.confirmed_now)}
        was = {t: _norm_id(g) for t, g in zip(cmp.team, cmp.goalie_id_am)}
        for i in log.index[live.to_numpy() & log.cash_alert_key.notna()]:  # the last check before the start stays
            log.loc[i, "cash_status"] = goalie_status(log.cash_alert_key[i], cur, was)
        _write_log(log)
    lines += [""] + alerts + [f"WARN: {w}" for w in warns]
    (out / f"recheck_{day}.md").write_text("\n".join(lines))
    print("\n".join(lines))
    return 0


def cashout(day, team: str, stake: float, cash: float) -> int:
    """Save what the sportsbook paid (`cash`, for a bet of `stake`) on a bet that had a cash-out alert (D53)."""
    log = _read("bet_log.parquet")
    hit = (log.index[cashed_out(log) & (pd.to_datetime(log.date).dt.date == day) & (log.team == team.upper())]
           if log is not None else [])
    if len(hit) != 1 or not (stake > 0 and cash >= 0):
        print(f"Nothing saved: {len(hit)} cash-out alerts found for {team} on {day} (need 1), stake {stake} (above 0), "
              f"cash {cash} (0 or more).")
        return 1
    log = with_cash_cols(log)
    log.loc[hit[0], "cash_returned"] = cash / stake
    _write_log(log)
    print(f"Saved: {team.upper()} on {day} cashed out for {cash:.2f} on a {stake:.2f} bet ({cash / stake - 1:+.2f} units).")
    return 0


def run(mode: str, day, now=None) -> int:
    return morning(day, now) if mode == "morning" else recheck(day, now) if mode == "recheck" else close(day)


def main() -> None:
    p = argparse.ArgumentParser(description="NHL daily card (D44).")
    p.add_argument("mode", choices=["morning", "recheck", "close", "cashout"])
    p.add_argument("--date", type=date.fromisoformat, default=datetime.now(CT).date())
    p.add_argument("--team", help="cashout only: the team you bet on, like DET")
    p.add_argument("--stake", type=float, help="cashout only: what you bet")
    p.add_argument("--cash", type=float, help="cashout only: what the book paid you back in total")
    a = p.parse_args()
    if a.mode == "cashout":
        if None in (a.team, a.stake, a.cash):
            p.error("cashout needs --team, --stake and --cash")
        sys.exit(cashout(a.date, a.team, a.stake, a.cash))
    sys.exit(run(a.mode, a.date))


if __name__ == "__main__":
    main()
