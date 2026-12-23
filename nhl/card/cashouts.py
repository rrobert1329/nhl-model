"""The cash-out record (D53): bets a goalie alert told Ryne to cash out, and what each would have done if held.
The alert's details live on the bet's own row in the bet log (CASH_COLS); `table` turns them into a readable list,
which the card job saves as work/nhl_cashouts.csv. Nothing here counts in the main record (D52)."""
import numpy as np
import pandas as pd

from nhl.card.plays import cashed_out

# filled once, at the bet's FIRST alert (when Ryne would cash out); only cash_status is updated by later checks
CASH_COLS = ["cash_alert_at", "cash_alert_key", "cash_alert_who", "cash_p_new", "cash_ev_new", "cash_status",
             "cash_returned"]

# The four alerts sent before this record existed, read from the goalie-watch job logs. The logs printed whole
# percents, so p and EV are rounded here.
BACKFILL = {
    2026020587: ("2026-12-21T18:09:14+00:00", "CBJ=8475660/True",
                 "CBJ goalie changed: Jet Greaves -> Cam Talbot (confirmed)", 0.54, 0.05, "confirmed"),
    2026020590: ("2026-12-22T16:09:10+00:00", "TBL=8476883/False",
                 "TBL goalie changed: Dennis Hildeby -> Andrei Vasilevskiy (not confirmed yet)", 0.35, 0.04, "confirmed"),
    2026020595: ("2026-12-22T17:39:16+00:00", "DET=8480193/False",
                 "DET goalie changed: Michal Postava -> Daniil Tarasov (not confirmed yet)", 0.63, 0.05, "reversed"),
    2026020592: ("2026-12-22T17:39:16+00:00", "NYR=8482193/False",
                 "NYR goalie changed: Joonas Korpisalo -> Dylan Garand (not confirmed yet)", 0.64, 0.05, "reversed"),
}


def with_cash_cols(log: pd.DataFrame) -> pd.DataFrame:
    """The log with every cash-out column present, and the four early alerts filled in."""
    log = log.reset_index(drop=True)
    for c in CASH_COLS:
        log[c] = log[c].astype(object) if c in log else None
    for i in log.index[cashed_out(log) & log.cash_alert_at.isna() & log.game_id.isin(list(BACKFILL))]:
        log.loc[i, CASH_COLS[:6]] = list(BACKFILL[log.game_id[i]])
    for c in ("cash_p_new", "cash_ev_new", "cash_returned"):
        log[c] = pd.to_numeric(log[c])
    return log


def goalie_status(key: str, now: dict, morning: dict) -> str:
    """What became of the change in alert `key` ("DET=8480193/False;..."). now = {team: (goalie id, confirmed)},
    morning = {team: goalie id}."""
    alert = {k.split("=")[0]: k.split("=")[1].split("/")[0] for k in key.split(";")}
    if all(str(now[t][0]) == g for t, g in alert.items()):
        return "confirmed" if all(now[t][1] for t in alert) else "not confirmed"
    return "reversed" if all(now[t][0] == morning[t] for t in alert) else "changed again"


def table(log: pd.DataFrame) -> pd.DataFrame:
    """One row per cashed-out bet. hold_units = the bet's real result had it been held. cash_units = profit from
    cashing out: the price Ryne logged, else an estimate, the bet's fair value at the closing odds (the same number as
    CLV; a sportsbook usually pays less). saved_units = cash_units - hold_units, so above 0 means cashing out helped."""
    d = log[cashed_out(log)]
    done = d.result.isin(["win", "loss", "void"])
    hold = d.units.where(done).astype(float)
    logged = d.cash_returned.astype(float) - 1
    cash = logged.fillna(d.clv.where(done).astype(float))
    return pd.DataFrame(dict(
        date=d.date.astype(str), game=d.away + " @ " + d.home, team=d.team, american=d.american, book=d.book,
        alert_at=d.cash_alert_at, goalie_change=d.cash_alert_who,
        confirmed_at_alert=d.cash_alert_key.map(lambda k: "/False" not in k, na_action="ignore"),
        goalie_status=d.cash_status, p_before=d.p_model, p_after=d.cash_p_new, ev_before=d.ev, ev_after=d.cash_ev_new,
        result=d.result, hold_units=hold, cash_units=cash,
        cash_source=np.where(logged.notna(), "logged", np.where(cash.notna(), "estimate", "")),
        saved_units=cash - hold)).round(4).reset_index(drop=True)


def summary(t: pd.DataFrame) -> str:
    """One plain line on whether cashing out has helped so far; "" if nothing has settled."""
    s = t[t.hold_units.notna()]
    if s.empty:
        return ""
    line = (f"Goalie cash-outs so far (not in the record): {len(s)} settled. If held: {(s.result == 'win').sum()} won, "
            f"{(s.result == 'loss').sum()} lost, {s.hold_units.sum():+.2f} units.")
    k = s[s.saved_units.notna()]
    if len(k):
        v = k.saved_units.sum()
        line += (f" Cashing out {'saved' if v >= 0 else 'cost'} about {abs(v):.2f} units ({len(k)} of {len(s)} bets have "
                 f"a cash-out value: {(k.cash_source == 'logged').sum()} logged, the rest estimated from closing odds).")
    return line
