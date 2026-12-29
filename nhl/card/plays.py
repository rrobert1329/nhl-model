"""Which games are plays (D44), the bet log, and settling yesterday's plays.
The betting chance is the market's, moved only part of the way to the model's (D56). A play needs expected value =
betting chance x decimal price - 1 above the bar, best EV first; an unconfirmed goalie's backup must also clear it.
Every play is a flat 1-unit paper bet (D44 amendment 3); quarter Kelly is logged only for later comparison.
"""
import numpy as np
import pandas as pd

from nhl.card.odds import fair_and_best
from nhl.engine.calibrate import _logit

KELLY_FRACTION, KELLY_CAP = 0.25, 0.01  # logged for comparison only; not used while paper (D44 amendment 3)
MODEL, OLD_MODEL = "score model, shrunk", "simulator"  # which model made a pick (D55); change MODEL whenever pricing changes
SHARE = 0.164    # D56: the part of our gap to the market we believe, measured against opening prices
EV_BAR = 0.0     # D56: with believed chances, any edge above zero is a play
CHECK_GAP = 0.05  # D56: a raw gap this big asks for an input check
LOG_COLS = ["date", "game_id", "game", "commence_utc", "home", "away", "side", "team", "american", "book", "decimal",
            "p_model", "p_fair", "ev", "bar", "stake_flat", "stake_kelly", "result", "units", "units_kelly",
            "p_fair_close", "clv", "taken_at", "close_source", "clv_note", "recheck_note", "goalie_close",
            "goalie_close_confirmed", "opp_goalie_close", "goalie_checked_at", "alert_sent", "model", "p_bet"]


def american_to_decimal(a: float) -> float:
    """+150 -> 2.5, -150 -> 1.667: what a 1-unit bet returns in total if it wins."""
    return 1 + a / 100 if a > 0 else 1 + 100 / -a


def believe(p_model, p_market, share=SHARE):
    """Our betting chance (D56): the market's, moved `share` of the way to the model's, on the log-odds scale."""
    m = _logit(np.asarray(p_market, float))
    return 1 / (1 + np.exp(-(m + share * (_logit(np.asarray(p_model, float)) - m))))


def plays(priced: pd.DataFrame, fair_best: pd.DataFrame, confirmed: pd.DataFrame) -> pd.DataFrame:
    """priced = price_slate output (with game_date, home, away); fair_best = odds.fair_and_best output;
    confirmed = DataFrame(game_id, team, confirmed). Returns every qualifying play (no daily cap, D44 amendment 3), highest EV first, in bet-log columns."""
    conf = {(g, t): bool(c) for g, t, c in zip(confirmed.game_id, confirmed.team, confirmed.confirmed)}
    rows = []
    for r in priced.merge(fair_best, on=["home", "away"]).itertuples():
        for side in ("home", "away"):
            price = getattr(r, f"best_{side}_price")
            if price is None or pd.isna(price) or pd.isna(r.fair_home):  # no fair price: nothing to shrink toward
                continue
            to_side = (lambda p: p) if side == "home" else (lambda p: 1 - p)
            dec, fair = american_to_decimal(price), to_side(r.fair_home)
            # D44: "that team's other goalie" = the team being bet on, only if its goalie is unconfirmed
            chances = [r.p_home] + ([getattr(r, f"p_home_alt_{side}_goalie")]
                                    if not conf.get((r.game_id, getattr(r, side)), False) else [])
            bet = [float(believe(to_side(p), fair)) for p in chances]
            evs = [b * dec - 1 for b in bet]
            if min(evs) <= EV_BAR:
                continue
            p = to_side(r.p_home)
            rows.append(dict(date=pd.Timestamp(r.game_date).date(), game_id=r.game_id, game=r.game,
                             commence_utc=r.commence_utc, home=r.home, away=r.away, side=side,
                             team=getattr(r, side), american=price, book=getattr(r, f"best_{side}_book"),
                             decimal=dec, p_model=p, p_fair=fair, p_bet=bet[0], ev=evs[0], bar=EV_BAR, stake_flat=1.0,
                             stake_kelly=min(KELLY_FRACTION * evs[0] / (dec - 1), KELLY_CAP), result="open",
                             taken_at=getattr(r, "taken_at", None), model=MODEL))
    out = pd.DataFrame(rows, columns=LOG_COLS)
    return out.sort_values("ev", ascending=False, kind="stable").reset_index(drop=True)


def cashed_out(log: pd.DataFrame) -> pd.Series:
    """True for each bet a goalie alert told Ryne to cash out (D52): it stays in the log but is off the record.
    alert_sent is only ever filled when such an alert is printed."""
    return log.alert_sent.notna() if "alert_sent" in log else pd.Series(False, index=log.index)


def append_day(log, new: pd.DataFrame, day, keep_ids=()) -> pd.DataFrame:
    """The log with `day`'s rows replaced by `new`, so re-running a morning never duplicates plays. Rows of games
    in `keep_ids` (already started, D44 amendment) and cashed-out bets (D52) are kept as they were."""
    if log is None or log.empty:
        return new.reset_index(drop=True)
    keep = log[(pd.to_datetime(log.date).dt.date != pd.Timestamp(day).date()) | log.game_id.isin(list(keep_ids))
               | cashed_out(log)]
    return pd.concat([keep, new], ignore_index=True) if len(new) else keep.reset_index(drop=True)


def _fair_close(odds_log: pd.DataFrame, game, commence_utc, bet_taken_at) -> tuple[float, str | None, str]:
    """(fair home chance, source, note) at the last snapshot taken before the start. D44 amendment: if that
    snapshot is not strictly later than the bet's own snapshot there is no close: (NaN, None, why)."""
    s = odds_log[odds_log.game == game]
    t = pd.to_datetime(s.taken_at, utc=True)
    if bet_taken_at is None or pd.isna(bet_taken_at):
        # shortcut: bets logged before taken_at existed use the game's first snapshot; fine once those are settled
        bet_taken_at = t.min()
    s = s[t < pd.to_datetime(commence_utc, utc=True)]
    if s.empty:
        return np.nan, None, "no odds snapshot before the start"
    s = s[s.taken_at == s.taken_at.max()]
    if pd.to_datetime(s.taken_at.iloc[0], utc=True) <= pd.to_datetime(bet_taken_at, utc=True):
        return np.nan, None, "close snapshot not later than the bet's snapshot"
    f = fair_and_best(s).iloc[0]
    return float(f.fair_home), f.fair_source, ""


VOID_AFTER_DAYS = 3


def settle(bet_log: pd.DataFrame, results: pd.DataFrame, odds_log: pd.DataFrame, today) -> pd.DataFrame:
    """Settle open plays dated before `today`. results = final scores (game_id, home_goals, away_goals) for those
    dates, optionally with schedule_state (NHL schedule). Void if the schedule says postponed/cancelled (not OK)
    or 3+ days passed with no final; otherwise the play stays open for the next morning. Units at the price taken.
    CLV = decimal price taken / fair decimal close - 1 (close = last snapshot before the start, Pinnacle no-vig);
    blank, with clv_note saying why, if that close is not later than the bet's own snapshot."""
    log = bet_log.reset_index(drop=True)
    for c in ("taken_at", "close_source", "clv_note"):  # older logs lack them; text columns
        log[c] = log[c].astype(object) if c in log else None
    res = results.drop_duplicates("game_id").set_index("game_id")
    final = res.index[res.home_goals.notna() & res.away_goals.notna()] if len(res) else res.index
    state = res.schedule_state if "schedule_state" in res else pd.Series(dtype=object)
    today = pd.Timestamp(today).date()
    due = (log.result == "open") & (pd.to_datetime(log.date).dt.date < today)
    for i in log.index[due]:
        r = log.loc[i]
        if r.game_id not in final:
            st = state.get(r.game_id)
            if (isinstance(st, str) and st != "OK") or (today - pd.Timestamp(r.date).date()).days >= VOID_AFTER_DAYS:
                log.loc[i, ["result", "units", "units_kelly"]] = ["void", 0.0, 0.0]
            continue
        hg, ag = res.loc[r.game_id, ["home_goals", "away_goals"]]
        won = hg > ag if r.side == "home" else ag > hg
        log.loc[i, "result"] = "win" if won else "loss"
        log.loc[i, "units"] = r.decimal - 1 if won else -1.0
        log.loc[i, "units_kelly"] = r.stake_kelly * (r.decimal - 1) if won else -r.stake_kelly
        fh, src, note = _fair_close(odds_log, r.game, r.commence_utc, r.get("taken_at"))
        p = fh if r.side == "home" else 1 - fh
        log.loc[i, ["p_fair_close", "clv"]] = [p, r.decimal * p - 1]   # clv = taken decimal / (1 / p) - 1
        log.loc[i, ["close_source", "clv_note"]] = [src, note]
    return log
