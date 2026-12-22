"""Player projections, second try (D51): a projection for each skater going into a season (even strength, power play,
penalty kill, finishing, with aging and a newcomer prior), and tonight's team attack and defence rates from a lineup.
Everything for season s uses only seasons before s. Ratios: 1.00 = league average.
"""
from collections import defaultdict, deque
from datetime import date

import numpy as np
import pandas as pd

WEIGHTS = (1.0, 0.6, 0.36, 0.22)      # last season first (D51)
SITS = {"5on5": "es", "5on4": "pp", "4on5": "pk", "all": "all"}
ON_ICE = {"es": 5, "pp": 5, "pk": 4}  # own skaters on the ice in each situation
AGE_MIN_MINUTES = 200                 # both seasons of an aging pair need this many 5-on-5 minutes
NEWCOMER_MINUTES = 100                # "newcomer" = under this many 5-on-5 minutes in the seasons behind him
FIN_K = 60.0                          # finishing: expected goals of "average" added
SHARE_K = 300.0                       # situation share: minutes of the position average added
USUAL_GAMES = 10                      # expected ice time = average of the last 10 games for the team
DEFAULT_TOI = {"F": 900.0, "D": 1200.0}  # seconds, only when nobody of that position in the lineup has a history


def sit_rows(raw: pd.DataFrame) -> pd.DataFrame:
    """MoneyPuck season skater file -> one row per player and situation: pid, pos (F/D), sit, toi (s), xgf, xga, ixg, g."""
    r = raw[raw.situation.isin(list(SITS)) & (raw.position != "G")]
    out = pd.DataFrame({"pid": r.playerId.to_numpy(), "pos": np.where(r.position.to_numpy() == "D", "D", "F"),
                        "sit": r.situation.map(SITS).to_numpy(), "toi": r.icetime.to_numpy(float),
                        "xgf": r.OnIce_F_scoreVenueAdjustedxGoals.to_numpy(float),
                        "xga": r.OnIce_A_scoreVenueAdjustedxGoals.to_numpy(float),
                        "ixg": r.I_F_xGoals.to_numpy(float), "g": r.I_F_goals.to_numpy(float)})
    return out.groupby(["pid", "pos", "sit"], as_index=False).sum()


def age_in(season: int, birth) -> float:
    """Age in whole years on Feb 1 of the season (mid-season); NaN if unknown."""
    if birth is None or pd.isna(birth):
        return np.nan
    b = pd.Timestamp(birth).date()
    return float(int((date(season + 1, 2, 1) - b).days // 365.25))


def _es_ratios(rows: pd.DataFrame) -> pd.DataFrame:
    """Index pid: 5-on-5 minutes and for/against ratios to the league for one season."""
    es = rows[rows.sit == "es"]
    lf, la = es.xgf.sum() / es.toi.sum(), es.xga.sum() / es.toi.sum()
    return pd.DataFrame({"min": es.toi.to_numpy() / 60, "rf": es.xgf.to_numpy() / (lf * es.toi.to_numpy()),
                         "ra": es.xga.to_numpy() / (la * es.toi.to_numpy())}, index=es.pid.to_numpy())


def fit_aging(by_season: dict, births: dict, last: int) -> dict:
    """{'f': (a, b, c), 'a': (a, b, c)}: yearly change in log ratio at age x = a + b x + c x^2, weighted least squares
    over pairs of seasons (t, t+1) with t+1 <= last, 200+ 5-on-5 minutes in both, weight = harmonic mean of minutes."""
    xs, ws, ys = [], [], {"f": [], "a": []}
    for t in sorted(by_season):
        if t + 1 > last or t + 1 not in by_season:
            continue
        a, b = _es_ratios(by_season[t]), _es_ratios(by_season[t + 1])
        j = a.join(b, lsuffix="0", rsuffix="1", how="inner")
        j = j[(j.min0 >= AGE_MIN_MINUTES) & (j.min1 >= AGE_MIN_MINUTES) & (j.rf0 > 0) & (j.rf1 > 0) & (j.ra0 > 0) & (j.ra1 > 0)]
        age = np.array([age_in(t, births.get(p)) for p in j.index])
        ok = ~np.isnan(age)
        j, age = j[ok], age[ok]
        xs.append(np.clip(age, 19, 37)); ws.append(2 / (1 / j.min0 + 1 / j.min1))
        ys["f"].append(np.log(j.rf1 / j.rf0)); ys["a"].append(np.log(j.ra1 / j.ra0))
    x, w = np.concatenate(xs), np.concatenate(ws)
    X = np.column_stack([np.ones_like(x), x, x * x]) * np.sqrt(w)[:, None]
    return {k: tuple(np.linalg.lstsq(X, np.concatenate(v) * np.sqrt(w), rcond=None)[0]) for k, v in ys.items()}


def age_shift(curve: tuple, age_from: float, age_to: float) -> float:
    """Total change in log ratio from age_from to age_to (sum of the yearly changes; 0 if an age is unknown)."""
    if np.isnan(age_from) or np.isnan(age_to) or age_to <= age_from:
        return 0.0
    a, b, c = curve
    ages = np.clip(np.arange(age_from, age_to), 19, 37)
    return float(np.sum(a + b * ages + c * ages * ages))


def _league(rows: pd.DataFrame) -> dict:
    """Per situation, league on-ice xG for and against per second of skater ice time."""
    g = rows.groupby("sit")[["toi", "xgf", "xga"]].sum()
    return {s: (g.xgf[s] / g.toi[s], g.xga[s] / g.toi[s]) for s in g.index if g.toi[s] > 0}


def newcomer_prior(by_season: dict, first: int, last: int) -> dict:
    """{(pos, sit): (for ratio, against ratio)} of skaters with under 100 5-on-5 minutes in the 4 seasons before."""
    acc = defaultdict(lambda: np.zeros(4))
    for s in range(first, last + 1):
        if s not in by_season:
            continue
        hist = pd.concat([by_season[t][by_season[t].sit == "es"] for t in range(s - len(WEIGHTS), s) if t in by_season])
        hmin = hist.groupby("pid").toi.sum() / 60 if len(hist) else pd.Series(dtype=float)
        rows, lg = by_season[s], _league(by_season[s])
        new = rows[rows.pid.map(hmin).fillna(0) < NEWCOMER_MINUTES]
        for (pos, sit), g in new.groupby(["pos", "sit"]):
            if sit in lg:
                acc[(pos, sit)] += [g.xgf.sum(), lg[sit][0] * g.toi.sum(), g.xga.sum(), lg[sit][1] * g.toi.sum()]
    return {k: (v[0] / v[1], v[2] / v[3]) for k, v in acc.items() if v[1] > 0 and v[3] > 0}


def project(by_season: dict, births: dict, season: int, K: float, aging: dict, prior: dict) -> dict:
    """{'players': DataFrame index pid, 'default': {pos: row}, 'weights': {...}} for season `season`.
    Player columns: pos, es_f, es_a, pp_f, pk_a (ratios), fin (finishing lift), sh_es, sh_pp, sh_pk (ice-time shares), ixg60."""
    parts, tot = [], defaultdict(float)
    for back, w in enumerate(WEIGHTS):
        t = season - 1 - back
        if t not in by_season:
            continue
        r, lg = by_season[t].copy(), _league(by_season[t])
        age_t = {p: age_in(t, births.get(p)) for p in r.pid.unique()}
        age_s = {p: age_in(season, births.get(p)) for p in r.pid.unique()}
        shift_f = r.pid.map(lambda p: age_shift(aging["f"], age_t[p], age_s[p]))
        shift_a = r.pid.map(lambda p: age_shift(aging["a"], age_t[p], age_s[p]))
        es = (r.sit == "es").to_numpy()
        mf = np.where(es, np.exp(shift_f), 1.0)     # aging on 5-on-5 only (D51)
        ma = np.where(es, np.exp(shift_a), 1.0)
        exp_f = r.sit.map(lambda s: lg.get(s, (np.nan, np.nan))[0]).to_numpy() * r.toi.to_numpy()
        exp_a = r.sit.map(lambda s: lg.get(s, (np.nan, np.nan))[1]).to_numpy() * r.toi.to_numpy()
        parts.append(pd.DataFrame({"pid": r.pid, "pos": r.pos, "sit": r.sit, "f": w * r.xgf * mf, "fe": w * exp_f,
                                   "a": w * r.xga * ma, "ae": w * exp_a, "m": w * r.toi / 60,
                                   "ixg": w * r.ixg, "g": w * r.g}))
        for sit in ("es", "pp", "pk", "all"):
            s = r[r.sit == sit]
            tot[f"{sit}_xgf"] += s.xgf.sum(); tot[f"{sit}_xga"] += s.xga.sum()
            for pos in ("F", "D"):
                tot[f"{pos}_{sit}_toi"] += s[s.pos == pos].toi.sum()
                tot[f"{pos}_{sit}_ixg"] += s[s.pos == pos].ixg.sum()
    if not parts:
        raise ValueError(f"no skater seasons before {season}")
    p = pd.concat(parts).groupby(["pid", "sit"]).agg(pos=("pos", "last"), f=("f", "sum"), fe=("fe", "sum"), a=("a", "sum"),
                                                      ae=("ae", "sum"), m=("m", "sum"), ixg=("ixg", "sum"), g=("g", "sum"))
    k_of = {"es": K, "pp": K / 3, "pk": K / 3}

    def shrunk(sit, side):
        d = p.xs(sit, level="sit")
        obs = d[side] / d[side + "e"].where(d[side + "e"] > 0, np.nan)
        pri = d.pos.map(lambda pos: prior.get((pos, sit), (1.0, 1.0))[0 if side == "f" else 1])
        return ((d.m * obs.fillna(1.0) + k_of[sit] * pri) / (d.m + k_of[sit]))

    al = p.xs("all", level="sit")
    pos = al.pos
    share = {}
    for sit in ("es", "pp", "pk"):
        mins = p.m.xs(sit, level="sit").reindex(al.index).fillna(0.0)
        pos_mean = pos.map(lambda q: tot[f"{q}_{sit}_toi"] / tot[f"{q}_all_toi"])
        share[sit] = (mins + SHARE_K * pos_mean) / (al.m + SHARE_K)
    players = pd.DataFrame({"pos": pos, "fin": (al.g - al.ixg) / (al.ixg + FIN_K),
                            "sh_es": share["es"], "sh_pp": share["pp"], "sh_pk": share["pk"],
                            "ixg60": (al.ixg / (al.m / 60)).where(al.m > 0, np.nan)})
    for sit, side, col in (("es", "f", "es_f"), ("es", "a", "es_a"), ("pp", "f", "pp_f"), ("pk", "a", "pk_a")):
        players[col] = shrunk(sit, side).reindex(players.index)
        players[col] = players[col].fillna(players.pos.map(lambda q: prior.get((q, sit), (1.0, 1.0))[0 if side == "f" else 1]))
    default = {}
    for q in ("F", "D"):
        default[q] = {"pos": q, "fin": 0.0, "es_f": prior.get((q, "es"), (1.0, 1.0))[0], "es_a": prior.get((q, "es"), (1.0, 1.0))[1],
                      "pp_f": prior.get((q, "pp"), (1.0, 1.0))[0], "pk_a": prior.get((q, "pk"), (1.0, 1.0))[1],
                      **{f"sh_{s}": tot[f"{q}_{s}_toi"] / tot[f"{q}_all_toi"] for s in ("es", "pp", "pk")},
                      "ixg60": tot[f"{q}_all_ixg"] / tot[f"{q}_all_toi"] * 3600}
    players["ixg60"] = players.ixg60.fillna(players.pos.map(lambda q: default[q]["ixg60"]))
    # how much of a team's chances come in each situation (team totals = on-ice sums / skaters on the ice)
    tf = {s: tot[f"{s}_xgf"] / ON_ICE[s] for s in ON_ICE}
    ta = {s: tot[f"{s}_xga"] / ON_ICE[s] for s in ON_ICE}
    other_f = max(tot["all_xgf"] - sum(tot[f"{s}_xgf"] for s in ON_ICE), 0.0) / 5
    other_a = max(tot["all_xga"] - sum(tot[f"{s}_xga"] for s in ON_ICE), 0.0) / 5
    TF, TA = sum(tf.values()) + other_f, sum(ta.values()) + other_a
    weights = {"f_es": tf["es"] / TF, "f_pp": tf["pp"] / TF, "a_es": ta["es"] / TA, "a_pk": ta["pk"] / TA}
    return {"players": players, "default": default, "weights": weights}


def team_rates(lineups: pd.DataFrame, season_of_game: dict, projections: dict, mode: str) -> pd.DataFrame:
    """Per game and team: patt, pdef (player-based attack and defence ratios to the league).
    lineups: game_id, date, team, pid, pos (F/D), toi_s. mode 'projected' = the team's previous game this season
    (season opener: its own lineup); 'actual' = who dressed. Expected ice time = the player's average over his
    last 10 games for the team before this game."""
    if mode not in ("actual", "projected"):
        raise ValueError(mode)
    rec = {s: (pr["players"].to_dict("index"), pr["default"], pr["weights"]) for s, pr in projections.items()}
    out = []
    for team, tl in lineups.sort_values(["date", "game_id"]).groupby("team", sort=False):
        hist = defaultdict(lambda: deque(maxlen=USUAL_GAMES))
        prev, prev_season = None, None
        for gid, g in tl.groupby("game_id", sort=False):
            season = season_of_game.get(gid)
            today = list(zip(g.pid, g.pos, g.toi_s))
            use = prev if (mode == "projected" and prev is not None and prev_season == season) else today
            if season in rec:
                out.append((gid, team, *_rate(use, hist, *rec[season])))
            for pid, _, toi in today:
                if toi > 0:
                    hist[pid].append(toi)
            prev, prev_season = today, season
    return pd.DataFrame(out, columns=["game_id", "team", "patt", "pdef"])


def _rate(lineup, hist, players, default, w):
    """(attack ratio, defence ratio) of one lineup."""
    exp_toi = {pid: np.mean(hist[pid]) if hist.get(pid) else np.nan for pid, _, _ in lineup}
    for q in ("F", "D"):
        known = [exp_toi[pid] for pid, pos, _ in lineup if pos == q and not np.isnan(exp_toi[pid])]
        fill = float(np.median(known)) if known else DEFAULT_TOI[q]
        for pid, pos, _ in lineup:
            if pos == q and np.isnan(exp_toi[pid]):
                exp_toi[pid] = fill
    s = defaultdict(float)
    for pid, pos, _ in lineup:
        r, e = players.get(pid) or default[pos], exp_toi[pid]
        for sit, cols in (("es", ("es_f", "es_a")), ("pp", ("pp_f",)), ("pk", ("pk_a",))):
            wt = e * r[f"sh_{sit}"]
            s[f"w_{sit}"] += wt
            for c in cols:
                s[c] += wt * r[c]
        s["x"] += e * r["ixg60"]
        s["xfin"] += e * r["ixg60"] * r["fin"]
    rt = lambda c, sit: s[c] / s[f"w_{sit}"] if s[f"w_{sit}"] > 0 else 1.0
    fin = 1.0 + (s["xfin"] / s["x"] if s["x"] > 0 else 0.0)
    patt = (w["f_es"] * rt("es_f", "es") + w["f_pp"] * rt("pp_f", "pp") + (1 - w["f_es"] - w["f_pp"])) * fin
    pdef = w["a_es"] * rt("es_a", "es") + w["a_pk"] * rt("pk_a", "pk") + (1 - w["a_es"] - w["a_pk"])
    return float(patt), float(pdef)


def parse_box(d: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One NHL box score -> (dressed skaters: game_id, date, team, pid, pos, toi_s; starting goalies: game_id, team, starter_id)."""
    rows, starters = [], []
    for side in ("homeTeam", "awayTeam"):
        team, p = d[side]["abbrev"], d["playerByGameStats"][side]
        for k, pos in (("forwards", "F"), ("defense", "D")):
            for x in p.get(k, []):
                if x.get("toi"):
                    m, sec = str(x["toi"]).split(":")
                    rows.append(dict(game_id=d["id"], date=d["gameDate"], team=team, pid=x["playerId"], pos=pos, toi_s=int(m) * 60 + int(sec)))
        starters += [dict(game_id=d["id"], team=team, starter_id=g["playerId"]) for g in p.get("goalies", []) if g.get("starter")]
    return (pd.DataFrame(rows, columns=["game_id", "date", "team", "pid", "pos", "toi_s"]),
            pd.DataFrame(starters, columns=["game_id", "team", "starter_id"]))
