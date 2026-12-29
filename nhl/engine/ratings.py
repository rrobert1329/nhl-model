"""Walk-forward team and goalie ratings, turned into each side's expected goals (per 60 minutes) for every game.
"Walk-forward" means a game's numbers use only games played on EARLIER dates, never the same day or later.

How it works, in plain words:
- Attack: each team-game counts as xg_weight x shot quality (MoneyPuck's score/venue-adjusted expected goals for)
  plus (1 - xg_weight) x actual goals for. A team's attack is the faded average of those numbers: the latest game
  counts 1, a game `half_life_games` games ago counts 1/2, twice that long ago 1/4, and so on.
- Defense: same idea with the "against" side, but the goals-against part has the goalies' luck taken out.
  Tonight's starting goalie is applied on his own, so the defense must not also carry last month's goalie saves
  (that would count the goalie twice). For each team-game we use the goals an AVERAGE goalie would have allowed
  behind that defense: actual goals against + (expected goals the team's goalies faced - goals they let in).
- Goalie quality: goals saved above expected per expected goal faced, faded the same way and shrunk toward 0 by
  `goalie_prior_xga` pseudo expected-goals. A starter of quality q cuts the opposing team's expected goals by
  (1 - q). An unknown or brand-new goalie counts as average (q = 0).
  Three switches (D57, off by default) change this: goalie_carry fades a goalie's record over each summer, goalie_new
  starts newcomers below average, goalie_half_life gives goalies a longer or shorter memory than teams.
- New season: each team starts from carryover x last season's final rating + (1 - carryover) x league average,
  counted as `prior_games` pseudo-games (they fade like real games). A team with no history starts at league average.
- League average: the same kind of faded average over every team-game in the league (fades about one half-life
  per `half_life_games` league rounds).
- Expected goals for a side = league goals x (attack / league attack) x (opponent defense / league defense)
  x opposing-goalie factor x adjustments (home ice, back-to-back, travel, time-zone jump), each multiplying the
  team's own expected goals by exp(c) and its opponent's by exp(-c).
All rates are per 60 minutes (each team-game is scaled by 3600 / its ice time, so overtime games are not inflated).
"""
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULT_PARAMS_PATH = Path(__file__).resolve().parents[1] / "params" / "ratings.json"
LOCKED_FROM = 2025      # D21: season 2025-26 is locked
ADJUSTMENTS = frozenset({"home", "b2b", "travel", "tz"})
# shortcut: the league average fades one half-life per half_life_games x 32 team-games (32 = today's team count);
# with 30-31 teams in early seasons it fades a few percent slower. Upgrade only if tuning shows it matters.
LEAGUE_TEAMS = 32
MAX_UNMATCHED_STARTERS = 0.05  # more unknown starters than this means the ids do not line up: stop, do not guess


def _norm_id(x):
    """Goalie ids as plain numbers where possible ("8", 8.0, 8 -> 8), so the two tables' ids match; missing -> None."""
    if x is None or pd.isna(x):
        return None
    try:
        f = float(x)
        return int(f) if f.is_integer() else x
    except (TypeError, ValueError):
        return x


@dataclass(frozen=True)
class RatingParams:
    """The knobs of the rating method. Defaults live in nhl/params/ratings.json; the tuning task chooses them."""
    half_life_games: float
    carryover: float
    prior_games: float
    xg_weight: float
    goalie_prior_xga: float
    home_ice: float
    b2b: float
    travel_per_1000mi: float
    tz_jump: float
    use: frozenset
    roster_lambda: float = 0.0   # D47 layer 1: share of the season-start rating that comes from the roster (0 = off)
    lineup_beta: float = 0.0     # D47 layer 2: weight on tonight's lineup versus the usual one (0 = off)
    player_w: float = 0.0        # D51: weight of the player-based rate (games' home/away_patt, _pdef) in each index (0 = off)
    player_k: float = 0.0        # D51: the weight fades as w x k / (k + games played this season); 0 = no fade

    goalie_carry: float = 1.0    # D57: share of a goalie's record kept over the summer (1 = all of it)
    goalie_new: float = 0.0      # D57: quality of a goalie with no history; fades to average as he faces shots (0 = average)
    goalie_half_life: float = 0.0  # D57: fade speed of a goalie's games (0 = the same as the teams')

    def __post_init__(self):
        object.__setattr__(self, "use", frozenset(self.use))
        if not self.use <= ADJUSTMENTS:
            raise ValueError(f"unknown adjustments in use: {sorted(self.use - ADJUSTMENTS)}")

    @classmethod
    def load(cls, path=DEFAULT_PARAMS_PATH) -> "RatingParams":
        return cls(**json.loads(Path(path).read_text()))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["use"] = sorted(self.use)
        return d


def _team_game_values(team_games: pd.DataFrame, goalie_games: pd.DataFrame, w: float):
    """Regular-season team-games with attack, defense and goals per 60 minutes, plus the regular-season goalie rows."""
    playoff = team_games.playoff.astype(bool)
    tg = team_games[~playoff]
    gg = goalie_games[~goalie_games.game_id.isin(team_games.game_id[playoff]) & goalie_games.goalie_id.notna()]
    luck = (gg.xg_against - gg.goals_against).groupby([gg.game_id, gg.team]).sum().rename("luck")
    tg = tg.join(luck, on=["game_id", "team"])
    ice = tg.ice_time_s.astype(float)
    per60 = 3600.0 / ice.where(ice > 0, 3600.0).fillna(3600.0)
    avg_goalie_ga = tg.goals_against + tg.luck.fillna(0.0)  # no goalie rows -> no correction
    return pd.DataFrame({
        "date": pd.to_datetime(tg.game_date).values, "season": tg.season.values, "team": tg.team.values,
        "att": ((w * tg.sva_xg_for + (1 - w) * tg.goals_for) * per60).values,
        "dfn": ((w * tg.sva_xg_against + (1 - w) * avg_goalie_ga) * per60).values,
        "gf": (tg.goals_for * per60).values,
    }), gg


def _adjustment(games: pd.DataFrame, side: str, p: RatingParams) -> np.ndarray:
    """The log-multiplier c each team earns from its own conditions (home ice, back-to-back, travel, time zones)."""
    flag = lambda col: games[col].fillna(False).astype(bool).to_numpy()
    c = np.zeros(len(games))
    if "home" in p.use and side == "home":
        c += np.where(flag("neutral"), 0.0, p.home_ice)
    if "b2b" in p.use:
        c += p.b2b * flag(f"{side}_b2b")
    if "travel" in p.use:
        c += p.travel_per_1000mi * games[f"{side}_travel_miles"].astype(float).fillna(0.0).to_numpy() / 1000
    if "tz" in p.use:
        c += p.tz_jump * flag(f"{side}_tz_jump")
    if p.lineup_beta:
        c += p.lineup_beta * games[f"{side}_lineup_c"].astype(float).fillna(0.0).to_numpy()
    return c


def goalie_sums(games: pd.DataFrame, goalie_games: pd.DataFrame, params: RatingParams) -> dict:
    """For each side's starter: his faded sums of saves above expected and expected goals faced, and the plain total he
    has ever faced, all from dates before the game. {"home": games x 3 array, "away": ...}; zeros = no history."""
    p = params
    decay = 0.5 ** (1.0 / (p.goalie_half_life or p.half_life_games))
    gg_id = [_norm_id(x) for x in goalie_games.goalie_id]
    faced = goalie_games.xg_against.to_numpy(float)
    saved = (goalie_games.xg_against - goalie_games.goals_against).to_numpy(float)
    seasons, g_seasons = goalie_games.season.to_numpy(), games.season.to_numpy()
    starters = {s: [_norm_id(x) for x in games[f"{s}_starter_id"]] for s in ("home", "away")}
    out = {s: np.zeros((len(games), 3)) for s in starters}
    state = {}                       # goalie id -> [season, saved sum, faced sum, faced in his career]

    def record(gid, season):
        st = state.setdefault(gid, [season, 0.0, 0.0, 0.0])
        if season > st[0]:           # a summer has passed
            st[0], st[1], st[2] = season, st[1] * p.goalie_carry, st[2] * p.goalie_carry
        return st

    by_date = lambda d: pd.Series(np.arange(len(d))).groupby(pd.to_datetime(d).values).indices if len(d) else {}
    g_idx, k_idx = by_date(games.game_date), by_date(goalie_games.game_date)
    for d in sorted(set(g_idx) | set(k_idx)):
        for i in g_idx.get(d, ()):
            for s in starters:
                if starters[s][i] in state:
                    out[s][i] = record(starters[s][i], g_seasons[i])[1:]
        for k in k_idx.get(d, ()):
            st = record(gg_id[k], seasons[k])
            st[1:] = [st[1] * decay + saved[k], st[2] * decay + faced[k], st[3] + faced[k]]
    return out


def goalie_factor(sums: np.ndarray, params: RatingParams) -> np.ndarray:
    """What each goalie does to the other team's expected goals: 1 - quality. Quality is pulled toward a starting level:
    goalie_new for a newcomer, fading to average the more expected goals he has ever faced."""
    saved, faced, career = sums.T
    k = params.goalie_prior_xga
    level = params.goalie_new * k / (k + career)
    return 1.0 - (saved + k * level) / (faced + k)


def expected_goals(games: pd.DataFrame, team_games: pd.DataFrame, goalie_games: pd.DataFrame,
                   params: RatingParams, unlock_locked: bool = False, roster: dict | None = None) -> pd.DataFrame:
    """Return `games` with `home_xg`, `away_xg` added: each side's expected goals per 60 minutes, built only from
    team and goalie games on dates strictly before the game's date. NaN only before any game has been played."""
    if not unlock_locked and (games.season >= LOCKED_FROM).any():
        raise ValueError(f"games from season {LOCKED_FROM} or later are locked (D21); pass unlock_locked=True")
    if "playoff" in games and games.playoff.fillna(False).astype(bool).any():
        raise ValueError("games contains playoff rows; the engine is regular season only (D32)")
    p = params
    tv, gg = _team_game_values(team_games, goalie_games, p.xg_weight)
    g_date = pd.to_datetime(games.game_date).values
    g_season, g_home, g_away = games.season.to_numpy(), games.home.to_numpy(), games.away.to_numpy()
    # plain lists: pandas would turn the None for "missing" back into NaN
    starters = {s: [_norm_id(x) for x in games[f"{s}_starter_id"]] for s in ("home", "away")}
    gg_id = [_norm_id(x) for x in gg.goalie_id]
    known = set(gg_id)
    named = [x for s in ("home", "away") for x in starters[s] if x is not None]
    unmatched = [x for x in named if x not in known]
    if named and len(unmatched) > MAX_UNMATCHED_STARTERS * len(named):
        raise ValueError(f"{len(unmatched)} of {len(named)} starter ids never found in goalie_games "
                         f"(e.g. {unmatched[:3]}); the two tables' goalie ids do not match")
    sums = goalie_sums(games, gg, p)
    factor = {s: goalie_factor(sums[s], p) for s in sums}

    decay = 0.5 ** (1.0 / p.half_life_games)   # one game older -> weight x decay
    league_decay = decay ** (1.0 / LEAGUE_TEAMS)
    teams = {}                       # team -> [season, attack sum, defense sum, weight sum]
    lg = np.zeros(4)                 # league: attack, defense, goals, weight sums

    def league():
        return lg[:3] / lg[3] if lg[3] > 0 else np.full(3, np.nan)

    def team_state(team, season):
        """The team's running sums, starting a new season from the carry-over prior when needed."""
        st = teams.get(team)
        if st is not None and st[0] == season:
            return st
        L_att, L_def, _ = league()
        if st is None or st[3] == 0:
            prior = (L_att, L_def)
        else:
            c = p.carryover
            prior = (c * st[1] / st[3] + (1 - c) * L_att, c * st[2] / st[3] + (1 - c) * L_def)
        r = roster.get((team, season)) if roster and p.roster_lambda else None
        if r is not None and not np.isnan(L_att):   # D47: blend in the roster-based start
            prior = tuple((1 - p.roster_lambda) * a + p.roster_lambda * L * x for a, L, x in zip(prior, (L_att, L_def), r))
        if np.isnan(L_att):          # before any league data there is nothing to lean on
            st = teams[team] = [season, 0.0, 0.0, 0.0, 0]
        else:
            st = teams[team] = [season, p.prior_games * prior[0], p.prior_games * prior[1], p.prior_games, 0]
        return st

    def rating(team, season):
        st = team_state(team, season)
        L = league()
        return (st[1] / st[3], st[2] / st[3]) if st[3] > 0 else (L[0], L[1])

    use_players = p.player_w > 0 and "home_patt" in games
    pl = {c: games[c].to_numpy(float) for c in ("home_patt", "home_pdef", "away_patt", "away_pdef")} if use_players else {}

    def indices(side, i, team):
        """(attack, defence) of one side relative to the league; with D51 on, blended with the player-based rate."""
        att, dfn = rating(team, g_season[i])
        L = league()
        a, d = att / L[0], dfn / L[1]
        pa, pd_ = (pl[f"{side}_patt"][i], pl[f"{side}_pdef"][i]) if use_players else (np.nan, np.nan)
        if use_players and pa > 0 and pd_ > 0:
            n = teams[team][4]
            w = p.player_w * (p.player_k / (p.player_k + n) if p.player_k > 0 else 1.0)
            a, d = a ** (1 - w) * pa ** w, d ** (1 - w) * pd_ ** w
        return a, d

    by_date = lambda d: pd.Series(np.arange(len(d))).groupby(d).indices if len(d) else {}
    g_idx, t_idx = by_date(g_date), by_date(tv.date.values)
    home_xg, away_xg = np.full(len(games), np.nan), np.full(len(games), np.nan)
    league_goals = np.full(len(games), np.nan)
    t_season, t_team = tv.season.to_numpy(), tv.team.to_numpy()
    t_att, t_dfn, t_gf = tv.att.to_numpy(float), tv.dfn.to_numpy(float), tv.gf.to_numpy(float)

    for d in sorted(set(g_idx) | set(t_idx)):
        # 1) predict today's games from everything before today
        for i in g_idx.get(d, ()):
            L_goals = league_goals[i] = league()[2]
            h_att, h_def = indices("home", i, g_home[i])
            a_att, a_def = indices("away", i, g_away[i])
            home_xg[i] = L_goals * h_att * a_def * factor["away"][i]
            away_xg[i] = L_goals * a_att * h_def * factor["home"][i]
        # 2) then learn from today's results
        for j in t_idx.get(d, ()):
            st = team_state(t_team[j], t_season[j])
            st[1] = st[1] * decay + t_att[j]
            st[2] = st[2] * decay + t_dfn[j]
            st[3] = st[3] * decay + 1.0
            st[4] += 1
        rows = t_idx.get(d, [])
        if len(rows):
            # today's team-games are equally old, so they count equally; older ones fade by today's league games
            lg[:] = lg * league_decay ** len(rows) + [t_att[rows].sum(), t_dfn[rows].sum(), t_gf[rows].sum(), len(rows)]

    c_home, c_away = _adjustment(games, "home", p), _adjustment(games, "away", p)
    out = games.copy()
    out["home_xg"] = home_xg * np.exp(c_home - c_away)
    out["away_xg"] = away_xg * np.exp(c_away - c_home)
    out["league_goals"] = league_goals  # the league's running goals per team per 60 that day (D54)
    return out
