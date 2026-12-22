"""Player knowledge for the engine (D47): one regressed rating per skater, a roster rating for a team's season start,
and tonight's lineup versus the team's usual lineup. Ratings are ratios to the league (1.00 = average; for = chances created, against = allowed).
Everything for a game uses seasons BEFORE that game's season, so nothing leaks forward.
"""
import numpy as np
import pandas as pd

FADE, BACK = 0.6, 3         # a season back counts 0.6x per year, three seasons at most (no age curve: a known shortcut)
USUAL_GAMES = 10            # "usual lineup" = the team's previous 10 games


def skater_rows(raw: pd.DataFrame) -> pd.DataFrame:
    """MoneyPuck season skater file -> 5-on-5 skaters: pid, ice seconds, on-ice expected goals for and against."""
    r = raw[(raw.situation == "5on5") & (raw.position != "G")]
    return pd.DataFrame({"pid": r.playerId.to_numpy(), "toi_s": r.icetime.to_numpy(float),
                         "xgf": r.OnIce_F_scoreVenueAdjustedxGoals.to_numpy(float),
                         "xga": r.OnIce_A_scoreVenueAdjustedxGoals.to_numpy(float)})


def league_rate(rows: pd.DataFrame) -> tuple[float, float]:
    """League on-ice expected goals for and against per second of skater ice time."""
    return rows.xgf.sum() / rows.toi_s.sum(), rows.xga.sum() / rows.toi_s.sum()


def player_ratings(by_season: dict, season: int, K: float, fade: float = FADE, back: int = BACK) -> pd.DataFrame:
    """Index pid; columns rf, ra (ratios), minutes (faded 5-on-5 minutes behind them), from seasons before `season`.
    rating = (M x observed + K x 1.00) / (M + K): M = faded minutes, K = minutes of "average" added."""
    acc = {}
    for s in range(season - back, season):
        if s not in by_season:
            continue
        r, (lf, la), w = by_season[s], league_rate(by_season[s]), fade ** (season - 1 - s)
        part = pd.DataFrame({"pid": r.pid, "f": w * r.xgf, "fe": w * lf * r.toi_s, "a": w * r.xga, "ae": w * la * r.toi_s,
                             "m": w * r.toi_s / 60}).groupby("pid").sum()
        acc = part if isinstance(acc, dict) else acc.add(part, fill_value=0.0)
    if isinstance(acc, dict):
        return pd.DataFrame(columns=["rf", "ra", "minutes"])
    m = acc.m
    return pd.DataFrame({"rf": (acc.f / acc.fe.where(acc.fe > 0, np.nan) * m + K) / (m + K),
                         "ra": (acc.a / acc.ae.where(acc.ae > 0, np.nan) * m + K) / (m + K), "minutes": m}).fillna(1.0)


def _mm_ss(t) -> int:
    m, s = str(t).split(":")
    return int(m) * 60 + int(s)


def parse_box(d: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One NHL box score -> (dressed skaters: game_id, date, team, pid, toi_s; starting goalies: game_id, team, starter_id)."""
    rows, starters = [], []
    for side, team in (("homeTeam", d["homeTeam"]["abbrev"]), ("awayTeam", d["awayTeam"]["abbrev"])):
        p = d["playerByGameStats"][side]
        rows += [dict(game_id=d["id"], date=d["gameDate"], team=team, pid=x["playerId"], toi_s=_mm_ss(x["toi"]))
                 for k in ("forwards", "defense") for x in p[k] if x.get("toi")]
        starters += [dict(game_id=d["id"], team=team, starter_id=g["playerId"]) for g in p["goalies"] if g.get("starter")]
    return pd.DataFrame(rows, columns=["game_id", "date", "team", "pid", "toi_s"]), pd.DataFrame(
        starters, columns=["game_id", "team", "starter_id"])


def _lookup(table: pd.DataFrame, pids, col: str) -> np.ndarray:
    """Rating column for each pid; a player with no history is exactly average (1.00)."""
    return table[col].reindex(pids).fillna(1.0).to_numpy()


def roster_prior(lineups: pd.DataFrame, ratings: dict, firsts: dict) -> dict:
    """{(team, season): (for ratio, against ratio)}: ice-time-weighted average of the skaters in that team's
    first game of the season (firsts = {(team, season): game_id}); ratings = {season: player_ratings table}."""
    out = {}
    for (team, season), gid in firsts.items():
        g = lineups[(lineups.game_id == gid) & (lineups.team == team)]
        if g.empty or g.toi_s.sum() <= 0 or season not in ratings:
            continue
        w = g.toi_s.to_numpy(float) / g.toi_s.sum()
        out[(team, season)] = (float(w @ _lookup(ratings[season], g.pid, "rf")), float(w @ _lookup(ratings[season], g.pid, "ra")))
    return out


def _value(g: pd.DataFrame, table: pd.DataFrame) -> float:
    """A lineup's worth: ice-time-weighted net rating (for ratio minus against ratio) of its skaters."""
    if g.empty or g.toi_s.sum() <= 0:
        return 0.0
    w = g.toi_s.to_numpy(float) / g.toi_s.sum()
    return float(w @ (_lookup(table, g.pid, "rf") - _lookup(table, g.pid, "ra")))


def lineup_c(lineups: pd.DataFrame, games: pd.DataFrame, ratings: dict, mode: str) -> pd.DataFrame:
    """Per game and team: value of tonight's lineup minus value of the team's usual lineup (previous 10 games).
    mode 'actual' = who really dressed; 'projected' = the previous game's lineup. 0 until the team has a past game.
    games = DataFrame(game_id, season)."""
    if mode not in ("actual", "projected"):
        raise ValueError(mode)
    season = games.set_index("game_id").season
    out = []
    for team, tl in lineups.sort_values(["date", "game_id"]).groupby("team"):
        by_game = {gid: g for gid, g in tl.groupby("game_id", sort=False)}
        order = list(by_game)
        for i, gid in enumerate(order):
            table = ratings.get(season.get(gid), pd.DataFrame(columns=["rf", "ra"]))
            prev = order[max(0, i - USUAL_GAMES):i]
            if not prev:
                out.append((gid, team, 0.0))
                continue
            usual = pd.concat([by_game[j] for j in prev]).groupby("pid").toi_s.sum().reset_index()
            today = by_game[gid] if mode == "actual" else by_game[prev[-1]]
            out.append((gid, team, _value(today, table) - _value(usual, table)))
    return pd.DataFrame(out, columns=["game_id", "team", "c"])


def absence_c(lineups: pd.DataFrame, games: pd.DataFrame, mode: str) -> pd.DataFrame:
    """D48, no ratings: minus the share of a team's usual top-10 skaters (most ice time over its previous 10 games)
    who are not in tonight's lineup ('actual') or in the previous game's ('projected'). 0 until 8 past games exist."""
    if mode not in ("actual", "projected"):
        raise ValueError(mode)
    out = []
    for team, tl in lineups.sort_values(["date", "game_id"]).groupby("team"):
        by_game = {gid: g.groupby("pid").toi_s.sum() for gid, g in tl.groupby("game_id", sort=False)}
        order = list(by_game)
        for i, gid in enumerate(order):
            prev = order[max(0, i - USUAL_GAMES):i]
            if len(prev) < 8:
                out.append((gid, team, 0.0))
                continue
            top = pd.concat([by_game[j] for j in prev]).groupby(level=0).sum().nlargest(10)
            here = set((by_game[gid] if mode == "actual" else by_game[prev[-1]]).index)
            out.append((gid, team, -float(top[~top.index.isin(here)].sum() / top.sum())))
    return pd.DataFrame(out, columns=["game_id", "team", "c"])
