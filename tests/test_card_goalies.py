import json
import pandas as pd
from nhl.card.goalies import (parse_dailyfaceoff, fetch_dailyfaceoff, name_to_id, fallback_starter, project,
                              score_projections)


def _page(games):
    return '<html><script id="__NEXT_DATA__" type="application/json">%s</script></html>' % json.dumps(
        {"props": {"pageProps": {"data": games}}})


GAMES = [{"homeTeamName": "Montréal Canadiens", "awayTeamName": "Toronto Maple Leafs",
          "homeGoalieName": "Jakub Dobeš", "awayGoalieName": "Joseph Woll",
          "homeNewsStrengthName": "Confirmed", "awayNewsStrengthName": "Likely",
          "homeStatus": "Confirmed", "awayStatus": "Likely"}]


def test_parse_embedded_json():
    df = parse_dailyfaceoff(_page(GAMES))
    d = df.set_index("team")
    assert d.loc["MTL", "goalie_name"] == "Jakub Dobeš" and "onfirm" in d.loc["MTL", "status"]
    assert d.loc["TOR", "goalie_name"] == "Joseph Woll" and "onfirm" not in d.loc["TOR", "status"]


def test_parse_nested_and_empty():
    nested = [{"home": {"team": {"name": "Utah Mammoth"}, "goalie": {"name": "Karel Vejmelka"}}}]
    for html in ["<html>nothing</html>", "", None, '<script id="__NEXT_DATA__">{bad json</script>']:
        assert parse_dailyfaceoff(html).empty
    assert list(parse_dailyfaceoff(_page(GAMES)).columns) == ["team", "goalie_name", "status"]
    # team and goalie on the same small object
    one = _page([{"teamName": "Nashville Predators", "goalieName": "Juuse Saros", "status": "Confirmed"}])
    assert parse_dailyfaceoff(one).iloc[0].team == "NSH"


def test_fetch_returns_empty_on_failure():
    def boom(*a, **k):
        raise RuntimeError("refused")
    assert fetch_dailyfaceoff("2026-12-09", get=boom) == ""


def _gg():
    # TOR: Woll started 10, Stolarz started the last 2 (one yesterday). MTL has 2 goalies; names with accents.
    rows = []
    d0 = pd.Timestamp("2026-11-20")
    for i in range(12):
        g, n = (2, "Anthony Stolarz") if i >= 10 else (1, "Joseph Woll")
        rows.append((100 + i, 2026, d0 + pd.Timedelta(days=i), "TOR", g, n, 3600))
        rows.append((100 + i, 2026, d0 + pd.Timedelta(days=i), "TOR", 3, "Backup X", 60))
    for gid, n, nm in [(7, "Ukko-Pekka Luukkonen", "BUF"), (8, "Juuse Saros", "NSH"), (9, "Joel Hofer", "STL")]:
        rows.append((300 + gid, 2026, d0, nm, gid, n, 3600))
    return pd.DataFrame(rows, columns=["game_id", "season", "game_date", "team", "goalie_id", "goalie_name",
                                       "ice_time_s"])


def test_name_matching_accents_and_lastname():
    gg = _gg()
    names = pd.DataFrame({"team": ["BUF", "NSH", "STL", "TOR", "TOR"],
                          "goalie_name": ["Ukko-Pekka Luukkonen", "JUUSE SAROS", "Joël Hofer", "A. Stolarz", "Nobody"]})
    assert list(name_to_id(names, gg)[:4]) == [7, 8, 9, 2]
    assert pd.isna(name_to_id(names, gg).iloc[4])


def test_fallback_rules():
    gg = _gg()
    tg = gg[["game_id", "team", "game_date"]].drop_duplicates()
    # last 10 games (i=2..11): Woll 8, Stolarz 2. Not a back-to-back -> Woll.
    assert fallback_starter("TOR", "2026-12-05", gg, tg) == 1
    # Day after i=11 (2026-12-01): last game 11/Dec? d0+11 = 2026-12-01 -> today 12-02, Woll not yesterday's starter.
    assert fallback_starter("TOR", "2026-12-02", gg, tg) == 1
    # Make yesterday's starter the most-used one -> pick the other.
    gg2 = gg.copy()
    late = (gg2.game_id >= 105) & (gg2.team == "TOR") & (gg2.ice_time_s == 3600)
    gg2.loc[late, "goalie_id"] = 2  # Stolarz: 7 of last 10, including yesterday -> other goalie (Woll)
    assert fallback_starter("TOR", "2026-12-02", gg2, tg) == 1
    assert fallback_starter("TOR", "2026-12-03", gg2, tg) == 2  # not a back-to-back any more
    assert fallback_starter("ZZZ", "2026-12-02", gg, tg) is None


def test_project_and_score():
    gg = _gg()
    tg = gg[["game_id", "team", "game_date"]].drop_duplicates()
    html = _page([{"homeTeamName": "Buffalo Sabres", "awayTeamName": "Nashville Predators",
                   "homeGoalieName": "Ukko-Pekka Luukkonen", "awayGoalieName": "Juuse Saros",
                   "homeStatus": "Confirmed", "awayStatus": "Unconfirmed"}])
    today = pd.DataFrame({"game_id": [1, 2], "home": ["BUF", "TOR"], "away": ["NSH", "STL"]})
    p = project(today, html, gg, tg, "2026-12-05").set_index(["game_id", "team"])
    assert p.loc[(1, "BUF")].goalie_id == 7 and p.loc[(1, "BUF")].confirmed
    assert p.loc[(1, "NSH")].goalie_id == 8 and not p.loc[(1, "NSH")].confirmed
    assert p.loc[(2, "TOR")].source == "fallback" and p.loc[(2, "TOR")].goalie_id == 1
    # empty page -> all fallback
    assert (project(today, "", gg, tg, "2026-12-05").source == "fallback").all()
    actual = pd.DataFrame({"game_id": [1, 1, 2], "team": ["BUF", "NSH", "TOR"], "starter_id": [7, 99, 1]})
    s = score_projections(p.reset_index(), actual).set_index("source")
    assert s.loc["dailyfaceoff", "hit_rate"] == 0.5 and s.loc["fallback", "hit_rate"] == 1.0


# Shaped like the real DailyFaceoff page: status only under *NewsStrengthName ("Confirmed" / "Likely" / null), no
# *Status keys, plus the slug/logo/id/headshot keys the real games carry.
REAL = [{"id": 1, "date": "2026-12-08", "time": "7:00 PM",
         "homeTeamId": 8, "homeTeamName": "Montreal Canadiens", "homeTeamSlug": "montreal-canadiens",
         "homeTeamLogo": "https://images.example/mtl.svg",
         "awayTeamId": 10, "awayTeamName": "Toronto Maple Leafs", "awayTeamSlug": "toronto-maple-leafs",
         "awayTeamLogo": "https://images.example/tor.svg",
         "homeGoalieId": 31, "homeGoalieName": "Jakub Dobes", "homeGoalieHeadshotUrl": "https://images.example/31.png",
         "awayGoalieId": 60, "awayGoalieName": "Joseph Woll", "awayGoalieHeadshotUrl": "https://images.example/60.png",
         "homeNewsStrengthName": "Confirmed", "awayNewsStrengthName": "Likely"},
        {"id": 2, "homeTeamName": "Nashville Predators", "homeTeamSlug": "nashville-predators",
         "awayTeamName": "Buffalo Sabres", "awayTeamSlug": "buffalo-sabres",
         "homeGoalieName": "Juuse Saros", "awayGoalieName": "Ukko-Pekka Luukkonen",
         "homeNewsStrengthName": None, "awayNewsStrengthName": "confirmed"}]


def test_real_page_shape_news_strength():
    d = parse_dailyfaceoff(_page(REAL)).set_index("team")
    assert d.loc["MTL", "goalie_name"] == "Jakub Dobes" and d.loc["MTL", "status"] == "Confirmed"
    assert d.loc["TOR", "goalie_name"] == "Joseph Woll" and d.loc["TOR", "status"] == "Likely"
    assert d.loc["NSH", "status"] == "" and d.loc["BUF", "status"] == "confirmed"
    gg = _gg()
    tg = gg[["game_id", "team", "game_date"]].drop_duplicates()
    today = pd.DataFrame({"game_id": [1], "home": ["NSH"], "away": ["BUF"]})
    p = project(today, _page(REAL), gg, tg, "2026-12-05").set_index("team")
    assert p.loc["BUF"].confirmed and p.loc["BUF"].source == "dailyfaceoff"
    assert not p.loc["NSH"].confirmed and p.loc["NSH"].source == "dailyfaceoff"


def test_real_page_fixture_confirmed_flags():
    """Trimmed copy of the real 2026-12-08 page: the status must come from *NewsStrengthName, not *NewsStrengthId."""
    from pathlib import Path
    d = parse_dailyfaceoff(Path(__file__).parent.joinpath("fixtures", "dailyfaceoff_2026-12-08.html").read_text(
        encoding="utf-8")).set_index("team")
    got = {t: (r.goalie_name, r.status) for t, r in d.iterrows()}
    assert got == {"OTT": ("Linus Ullmark", "Confirmed"), "ANA": ("Lukas Dostal", ""),
                   "FLA": ("Jacob Markstrom", "Confirmed"), "BOS": ("Jeremy Swayman", "Confirmed"),
                   "CAR": ("Pyotr Kochetkov", "Likely"), "NYR": ("Dylan Garand", "Confirmed")}
