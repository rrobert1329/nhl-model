"""Fits the late-game numbers the simulator needs from MoneyPuck shot data (tuning seasons 2015-2022 only):
score effects, how often a trailing team has its goalie pulled, empty-net scoring, 3-on-3 overtime, shootouts.
All rates are goals per minute, so every number sits on the same footing as the simulator's minutes.

Time in a game state is not recorded, only shots and goals with their times. So each gap between two shots is split
in half: the first half gets the empty-net state seen at the earlier shot, the second half the state at the later
shot (the score is known exactly: it only changes at goals). Regulation runs from 0 to 3600 seconds.
"""
import numpy as np
import pandas as pd

TUNE_FIRST, TUNE_LAST = 2015, 2022  # D21 tuning seasons; 2023+ is for checking and must never reach the fit
LATE = 3300                         # last 5 minutes of regulation start here (seconds)


def _ratio(goals: float, expected: float) -> float:
    # shortcut: an empty bucket means "no effect" (1.0); the study report shows sample sizes, so it is visible.
    return float(goals / expected) if expected > 0 else 1.0


def _half_intervals(reg: pd.DataFrame) -> pd.DataFrame:
    """Gaps between consecutive regulation shots, each split into two halves with one state each."""
    ev = reg.assign(
        h_after=reg.home_goals_before + (reg.is_goal & reg.is_home),
        a_after=reg.away_goals_before + (reg.is_goal & ~reg.is_home), order=1)
    keep = ["game_id", "game_seconds", "home_empty_net", "away_empty_net", "h_after", "a_after", "order"]
    ev = ev[keep]
    start = pd.DataFrame({"game_id": ev.game_id.unique()}).assign(
        game_seconds=0.0, home_empty_net=False, away_empty_net=False, h_after=0, a_after=0, order=0)
    end = ev.sort_values(["game_id", "game_seconds"], kind="stable").drop_duplicates("game_id", keep="last").assign(
        game_seconds=3600.0, order=2)  # the last shot's empty-net state is carried to the final horn
    ev = pd.concat([start, ev, end]).sort_values(["game_id", "game_seconds", "order"], kind="stable")
    nxt = ev.groupby("game_id").shift(-1)
    ok = nxt.game_seconds.notna().to_numpy()
    ev, nxt = ev[ok], nxt[ok]
    t0, t1 = ev.game_seconds.to_numpy(float), nxt.game_seconds.to_numpy(float)
    mid = (t0 + t1) / 2
    lead = (ev.h_after - ev.a_after).to_numpy()
    first = pd.DataFrame({"game_id": ev.game_id.to_numpy(), "t0": t0, "t1": mid, "home_lead": lead,
                          "hen": ev.home_empty_net.to_numpy(bool), "aen": ev.away_empty_net.to_numpy(bool)})
    second = first.assign(t0=mid, t1=t1, hen=nxt.home_empty_net.to_numpy(bool), aen=nxt.away_empty_net.to_numpy(bool))
    return pd.concat([first, second], ignore_index=True)


def _team_view(shots: pd.DataFrame):
    """Every half-interval seen from each team (lead, empty nets, minutes, the team's normal scoring rate) and every
    regulation goal in the same terms. Returns (tv, goals, normal rows of each = both nets in, league rate, reg shots)."""
    info = shots.drop_duplicates("game_id").set_index("game_id")[["season", "home", "away"]]
    reg = shots[(shots.period <= 3) & (shots.game_seconds <= 3600)]
    hi = _half_intervals(reg)
    hi["dur"] = (hi.t1 - hi.t0) / 60.0  # minutes
    windows = [(3600 - 60 * m, 3600 - 60 * (m - 1)) for m in range(1, 6)]  # minutes_left = 1..5
    ov = np.column_stack([np.clip(np.minimum(hi.t1, b) - np.maximum(hi.t0, a), 0, None) / 60.0 for a, b in windows])

    # Team view: one row per half-interval per team. lead > 0 = this team is ahead.
    sides = []
    for side, sign, own, opp in (("home", 1, "hen", "aen"), ("away", -1, "aen", "hen")):
        sides.append(pd.DataFrame({
            "team": hi.game_id.map(info[side]).to_numpy(), "season": hi.game_id.map(info.season).to_numpy(),
            "lead": sign * hi.home_lead.to_numpy(), "own_en": hi[own].to_numpy(), "opp_en": hi[opp].to_numpy(),
            "dur": hi.dur.to_numpy(), "t0": hi.t0.to_numpy(), "t1": hi.t1.to_numpy(), "late": ov.sum(axis=1), **{f"m{m}": ov[:, m - 1] for m in range(1, 6)}}))
    tv = pd.concat(sides, ignore_index=True)
    lead = np.where(reg.is_home, 1, -1) * (reg.home_goals_before - reg.away_goals_before)
    en = reg[reg.is_goal & reg.shot_on_empty_net & (reg.game_seconds >= LATE) & (lead >= 1) & (lead <= 3)]
    first_en = hi.game_id.map(en.groupby("game_id").game_seconds.min()).to_numpy(float)
    tv["after_en"] = np.tile(hi.t0.to_numpy() >= first_en, 2)  # NaN (no such goal) compares False
    gl = reg[reg.is_goal]
    goals = pd.DataFrame({
        "team": gl.team.to_numpy(), "season": gl.season.to_numpy(),
        "lead": np.where(gl.is_home, 1, -1) * (gl.home_goals_before - gl.away_goals_before).to_numpy(),
        "own_en": np.where(gl.is_home, gl.home_empty_net, gl.away_empty_net),
        "opp_en": np.where(gl.is_home, gl.away_empty_net, gl.home_empty_net),
        "seconds": gl.game_seconds.to_numpy(float), "late": gl.game_seconds.to_numpy() >= LATE})

    # Each team-season's normal scoring rate (both nets in): removes "good teams lead more and score more".
    normal, g_normal = ~tv.own_en & ~tv.opp_en, ~goals.own_en & ~goals.opp_en
    t_ts = tv[normal].groupby(["team", "season"]).dur.sum()
    g_ts = goals[g_normal].groupby(["team", "season"]).size().reindex(t_ts.index, fill_value=0)
    rate = (g_ts / t_ts).fillna(0.0)
    tv["rate"] = rate.reindex(pd.MultiIndex.from_frame(tv[["team", "season"]])).fillna(0.0).to_numpy()
    base_rate = float(g_ts.sum() / t_ts.sum())  # league goals per team-minute, both nets in
    return tv, goals, normal, g_normal, base_rate, reg


def fit_latergame(shots: pd.DataFrame, games: pd.DataFrame) -> dict:
    """Returns the simulator settings (score_effect, pull_share, en_goal_for_mult, en_goal_against_mult,
    ot_goal_rate, shootout_home_win, en_offset) plus `_samples` (sample sizes for the report). Refuses non-tuning seasons."""
    for name, df in (("shots", shots), ("games", games)):
        if len(df) and not df.season.between(TUNE_FIRST, TUNE_LAST).all():
            raise ValueError(f"{name} contain seasons outside the tuning seasons {TUNE_FIRST}-{TUNE_LAST} (D21)")

    tv, goals, normal, g_normal, base_rate, reg = _team_view(shots)

    # Score effects: goals in each lead state / goals expected there at the team's own normal rate,
    # then scaled so the time-weighted average is exactly 1.
    tv["lead3"], goals["lead3"] = tv.lead.clip(-3, 3), goals.lead.clip(-3, 3)
    leads = range(-3, 4)
    t_lead = tv[normal].groupby("lead3").dur.sum().reindex(leads, fill_value=0.0)
    e_lead = (tv.dur * tv.rate)[normal].groupby(tv.lead3[normal]).sum().reindex(leads, fill_value=0.0)
    g_lead = goals[g_normal].groupby("lead3").size().reindex(leads, fill_value=0)
    raw = pd.Series([_ratio(g_lead[k], e_lead[k]) for k in leads], index=leads)
    raw /= (t_lead * raw).sum() / t_lead.sum()
    score_effect = {str(k): float(raw[k]) for k in leads}

    # Pulled goalie: share of each late minute the trailing team (down 1-3) has its own net empty.
    pulled = tv.own_en & ~tv.opp_en
    pull_share, pull_minutes = {}, {}
    for d in (1, 2, 3):
        rows = tv.lead == -d
        pull_share[str(d)], pull_minutes[str(d)] = {}, {}
        for m in range(1, 6):
            tot = tv.loc[rows, f"m{m}"].sum()
            pull_share[str(d)][str(m)] = _ratio(tv.loc[rows & pulled, f"m{m}"].sum(), tot) if tot > 0 else 0.0
            pull_minutes[str(d)][str(m)] = round(float(tot), 1)

    # Empty-net scoring, last 5 minutes, deficit 1-3: goals / goals expected at normal rate x score effect.
    se_row = raw.to_numpy()[tv.lead3.to_numpy() + 3]  # raw is indexed -3..3
    exp_late = tv.late * tv.rate * se_row
    trail_out = tv.lead.between(-3, -1) & pulled
    lead_vs_out = tv.lead.between(1, 3) & tv.opp_en & ~tv.own_en
    g_for = int((goals.late & goals.lead.between(-3, -1) & goals.own_en & ~goals.opp_en).sum())
    g_against = int((goals.late & goals.lead.between(1, 3) & goals.opp_en & ~goals.own_en).sum())
    e_for, e_against = float(exp_late[trail_out].sum()), float(exp_late[lead_vs_out].sum())

    # Overtime (3-on-3, up to 5 minutes): OT-winning goals per team-minute, relative to the regulation base rate.
    ot_games = games[games.last_period == "OT"].game_id
    so_games = games[games.last_period == "SO"]
    p4 = shots[(shots.period == 4) & shots.is_goal & shots.game_id.isin(ot_games)]
    ot_end = p4.groupby("game_id").game_seconds.max()
    ot_minutes = float(((ot_end - 3600) / 60).clip(0, 5).sum() + 5 * len(so_games))
    ot_rate = len(ot_end) / (2 * ot_minutes) if ot_minutes > 0 else 0.0

    return {
        "score_effect": score_effect,
        "pull_share": pull_share,
        "en_goal_for_mult": _ratio(g_for, e_for),
        "en_goal_against_mult": _ratio(g_against, e_against),
        "ot_goal_rate": ot_rate / base_rate if base_rate > 0 else 1.0,
        "shootout_home_win": float(so_games.home_win.mean()) if len(so_games) else 0.5,
        # Empty-net goals per team per game (= per 60 min): the ratings include them, so Task 7 removes them.
        "en_offset": float((shots.is_goal & shots.shot_on_empty_net).sum() / (2 * shots.game_id.nunique())),
        "_samples": {
            "games": int(reg.game_id.nunique()), "base_rate_per_team_minute": base_rate,
            "score_minutes": {str(k): float(t_lead[k]) for k in leads},
            "score_goals": {str(k): int(g_lead[k]) for k in leads},
            "pull_minutes": pull_minutes,
            "en_for": {"goals": g_for, "expected": e_for}, "en_against": {"goals": g_against, "expected": e_against},
            "ot": {"ot_games_with_goal_found": int(len(ot_end)), "ot_games": int(len(ot_games)),
                   "shootout_games": int(len(so_games)), "ot_minutes": ot_minutes},
        },
    }


def fit_time_bands(shots: pd.DataFrame, bands) -> dict:
    """D54 piece A1: the score effects measured separately in each time band (`bands` = end minutes, e.g. 40, 55, 60),
    and the empty-net scoring rates measured separately for a deficit of 1, 2 and 3. Same method as fit_latergame."""
    if len(shots) and not shots.season.between(TUNE_FIRST, TUNE_LAST).all():
        raise ValueError(f"shots contain seasons outside the tuning seasons {TUNE_FIRST}-{TUNE_LAST} (D21)")
    tv, goals, normal, g_normal, _, _ = _team_view(shots)
    tv["lead3"], goals["lead3"] = tv.lead.clip(-3, 3), goals.lead.clip(-3, 3)
    leads, raw, minutes = range(-3, 4), [], []
    edges = [0, *(60 * b for b in bands)]
    for lo, hi in zip(edges, edges[1:]):
        dur = (np.minimum(tv.t1, hi) - np.maximum(tv.t0, lo)).clip(lower=0) / 60
        last = hi == edges[-1]
        in_band = goals.seconds.ge(lo) & (goals.seconds.le(hi) if last else goals.seconds.lt(hi))
        t = dur[normal].groupby(tv.lead3[normal]).sum().reindex(leads, fill_value=0.0)
        e = (dur * tv.rate)[normal].groupby(tv.lead3[normal]).sum().reindex(leads, fill_value=0.0)
        g = goals[g_normal & in_band].groupby("lead3").size().reindex(leads, fill_value=0)
        raw.append(pd.Series([_ratio(g[k], e[k]) for k in leads], index=leads))
        minutes.append(t)
    level = sum((t * r).sum() for t, r in zip(minutes, raw)) / sum(t.sum() for t in minutes)
    raw = [r / level for r in raw]

    pulled = tv.own_en & ~tv.opp_en
    exp_late = tv.late * tv.rate * raw[-1].to_numpy()[tv.lead3.to_numpy() + 3]
    en_for, en_against = {}, {}
    for d in (1, 2, 3):
        g_for = (goals.late & goals.lead.eq(-d) & goals.own_en & ~goals.opp_en).sum()
        g_against = (goals.late & goals.lead.eq(d) & goals.opp_en & ~goals.own_en).sum()
        en_for[str(d)] = _ratio(g_for, exp_late[tv.lead.eq(-d) & pulled].sum())
        en_against[str(d)] = _ratio(g_against, exp_late[tv.lead.eq(d) & tv.opp_en & ~tv.own_en].sum())
    return {"score_effect_bands": [{str(k): float(r[k]) for k in leads} for r in raw],
            "en_goal_for_mult": en_for, "en_goal_against_mult": en_against}


def fit_pulls_by_goal(shots: pd.DataFrame) -> dict:
    """D54 piece A3: pull shares as in fit_latergame, but separately for before and after the game's first late
    empty-net goal by the leading team."""
    if len(shots) and not shots.season.between(TUNE_FIRST, TUNE_LAST).all():
        raise ValueError(f"shots contain seasons outside the tuning seasons {TUNE_FIRST}-{TUNE_LAST} (D21)")
    tv = _team_view(shots)[0]
    pulled = tv.own_en & ~tv.opp_en
    out = {}
    for name, part in (("pull_share", ~tv.after_en), ("pull_share_after", tv.after_en)):
        out[name] = {}
        for d in (1, 2, 3):
            rows = part & (tv.lead == -d)
            tot = {m: tv.loc[rows, f"m{m}"].sum() for m in range(1, 6)}
            out[name][str(d)] = {str(m): float(tv.loc[rows & pulled, f"m{m}"].sum() / tot[m]) if tot[m] > 0 else 0.0
                                 for m in range(1, 6)}
    return out
