"""Projected starting goalies for the daily card (rule D44). Reads DailyFaceoff's starting-goalies page once;
for any team missing there, falls back to the goalie with the most starts in the team's last 10 games
(the other goalie if the team played yesterday and he started). Every projection is scored next morning.
Nothing here ever raises on a bad page: it returns an empty table and the fallback covers every team.
"""
import json
import re
import unicodedata

import pandas as pd
import requests

from nhl.teams import TEAM_CODES, FULL_NAMES, full_name_to_code

URL = "https://www.dailyfaceoff.com/starting-goalies/{date}"
_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
_NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
# Nickname / city -> code, built from the full names ("Toronto Maple Leafs" -> "maple leafs", "toronto").
_ALT: dict[str, str] = {}
for _n, _c in FULL_NAMES.items():
    _w = _n.split()
    for _i in range(1, len(_w)):
        _ALT.setdefault(unicodedata.normalize("NFKD", " ".join(_w[_i:])).encode("ascii", "ignore").decode().lower(), _c)
    _ALT.setdefault(unicodedata.normalize("NFKD", _w[0]).encode("ascii", "ignore").decode().lower(), _c)
_ALT.pop("new york", None)  # ambiguous (Islanders / Rangers)
_ALT.pop("york islanders", None)


def fetch_dailyfaceoff(date, get=requests.get) -> str:
    """Download the day's page. Returns "" on any failure."""
    try:
        r = get(URL.format(date=pd.Timestamp(date).date()), headers=_UA, timeout=20)
        r.raise_for_status()
        return r.text
    except Exception:
        return ""


def _fold(s) -> str:
    """Lower-case, accent-free, single-spaced text."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def _team_code(name) -> str | None:
    if isinstance(name, str) and name.strip().upper() in TEAM_CODES:
        return name.strip().upper()
    try:
        return full_name_to_code(name)
    except Exception:
        return _ALT.get(_fold(name))


def _walk(o):
    """Yield every dict inside a JSON value."""
    if isinstance(o, dict):
        yield o
        o = o.values()
    if isinstance(o, list) or hasattr(o, "__iter__") and not isinstance(o, (str, bytes)):
        for v in o:
            yield from _walk(v)


def _text(v):
    """A string from a value that is a string or a dict holding a name."""
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return v.get("name") or v.get("fullName") or v.get("full_name") or next(
            (x for k, x in v.items() if "name" in k.lower() and isinstance(x, str)), None)
    return None


def parse_dailyfaceoff(html: str) -> pd.DataFrame:
    """Return DataFrame(team, goalie_name, status) from the page's embedded JSON. Empty if nothing parses."""
    rows = []
    try:
        m = _NEXT.search(html or "")
        for d in _walk(json.loads(m.group(1))) if m else []:
            gk = [k for k in d if "goalie" in k.lower() and _text(d[k])]
            tk = [k for k in d if "team" in k.lower() and _text(d[k])]
            # One object may carry both sides (homeGoalieName/awayGoalieName + homeTeamName/awayTeamName).
            for gkey in gk:
                side = "home" if "home" in gkey.lower() else "away" if "away" in gkey.lower() else ""
                cands = [k for k in tk if not side or side in k.lower()] or tk
                code = next((c for c in (_team_code(_text(d[k])) for k in cands) if c), None)
                name = _text(d[gkey])
                if code and name and "name" in gkey.lower() or code and name and isinstance(d[gkey], dict):
                    # the real page keeps it under homeNewsStrengthName / awayNewsStrengthName (or null)
                    news = [k for k in d if k.lower().endswith("newsstrengthname") and (not side or side in k.lower())]
                    stat = [k for k in d if "status" in k.lower() and
                            (not side or side in k.lower() or "goalie" in k.lower() or k.lower() == "status")]
                    st = next((str(d[k] or "") for k in news + stat), "")
                    rows.append((code, name, st))
    except Exception:
        rows = []
    df = pd.DataFrame(rows, columns=["team", "goalie_name", "status"]).drop_duplicates(["team", "goalie_name"])
    return df.drop_duplicates("team", keep="first").reset_index(drop=True)


def name_to_id(names: pd.DataFrame, goalie_games: pd.DataFrame) -> pd.Series:
    """Goalie id for each row of `names` (columns team, goalie_name); NA if no match. Exact accent/case-blind
    full-name match first, else last name among goalies who played for that team in the latest season."""
    g = goalie_games.assign(_f=goalie_games.goalie_name.map(_fold))
    cur = g[g.season == g.season.max()]
    out = []
    for team, nm in zip(names.team, names.goalie_name):
        f = _fold(nm)
        hit = g[g._f == f].goalie_id.unique()
        if len(hit) != 1:
            c = cur[(cur.team == team) & (cur._f.str.split().str[-1] == f.split()[-1])].goalie_id.unique() if f else []
            hit = c if len(c) == 1 else hit[:0]
        out.append(hit[0] if len(hit) else pd.NA)
    return pd.Series(out, index=names.index, dtype="object")


def _starters(goalie_games: pd.DataFrame) -> pd.DataFrame:
    """One row per team game: the goalie with the most ice time."""
    return (goalie_games.sort_values("ice_time_s", ascending=False, kind="stable")
            .drop_duplicates(["game_id", "team"])[["game_id", "team", "game_date", "goalie_id"]])


def fallback_starter(team: str, today, goalie_games: pd.DataFrame, team_games: pd.DataFrame):
    """D44 rule. team_games has columns game_id, team, game_date (played games). Returns goalie_id or None."""
    today = pd.Timestamp(today)
    s = _starters(goalie_games)
    s = s[(s.team == team) & (pd.to_datetime(s.game_date) < today) & s.game_id.isin(team_games[team_games.team == team].game_id)]
    s = s.assign(game_date=pd.to_datetime(s.game_date)).sort_values("game_date")
    last10 = s.tail(10)
    if last10.empty:
        return None
    counts = last10.goalie_id.value_counts()
    top = counts.index[0]
    last = last10.iloc[-1]
    if last.game_date == today - pd.Timedelta(days=1) and last.goalie_id == top and len(counts) > 1:
        return counts.index[1]
    return top


def _is_confirmed(status: str) -> bool:
    return status.strip().lower() == "confirmed"  # "Likely", "Unconfirmed" and blank are not


def project(today_games: pd.DataFrame, html: str, goalie_games: pd.DataFrame, team_games: pd.DataFrame,
            today) -> pd.DataFrame:
    """today_games has game_id, home, away. Returns DataFrame(game_id, team, goalie_id, source, confirmed);
    source is 'dailyfaceoff' or 'fallback'."""
    page = parse_dailyfaceoff(html)
    if len(page):
        page = page.assign(goalie_id=name_to_id(page, goalie_games)).dropna(subset=["goalie_id"]).set_index("team")
    rows = []
    for gid, home, away in zip(today_games.game_id, today_games.home, today_games.away):
        for team in (home, away):
            if len(page) and team in page.index:
                r = page.loc[team]
                rows.append((gid, team, r.goalie_id, "dailyfaceoff", _is_confirmed(r.status)))
            else:
                rows.append((gid, team, fallback_starter(team, today, goalie_games, team_games), "fallback", False))
    return pd.DataFrame(rows, columns=["game_id", "team", "goalie_id", "source", "confirmed"])


def score_projections(goalie_log: pd.DataFrame, actual_starters: pd.DataFrame) -> pd.DataFrame:
    """Hit rate by source. goalie_log = project() output (accumulated); actual_starters has game_id, team,
    goalie_id (or starter_id). Returns DataFrame(source, n, hits, hit_rate)."""
    a = actual_starters.rename(columns={"starter_id": "goalie_id"})[["game_id", "team", "goalie_id"]]
    m = goalie_log.merge(a, on=["game_id", "team"], suffixes=("", "_actual"))
    m["hit"] = m.goalie_id == m.goalie_id_actual
    out = m.groupby("source").hit.agg(n="size", hits="sum").reset_index()
    out["hit_rate"] = out.hits / out.n
    return out
