import pandas as pd

from nhl.checks import Check, min_rows, no_date_gaps, not_shrunk, one_home_row, summarize, teams_present, two_rows_per_game
from nhl.teams import TEAM_CODES


def _dates(*ranges):
    return pd.Series(pd.concat([pd.Series(pd.date_range(a, b)) for a, b in ranges], ignore_index=True))


def test_not_shrunk_blocks_truncated(tmp_path):
    p = tmp_path / "f.csv"
    p.write_bytes(b"x" * 900)
    assert not_shrunk(p, 1000, "teams").level == "BLOCK"
    assert not_shrunk(p, 910, "teams").level == "PASS"
    first = not_shrunk(p, None, "teams")  # first run: nothing to compare against
    assert first.level == "WARN" and "no earlier size" in first.detail


def test_not_shrunk_blocks_missing_file(tmp_path):
    assert not_shrunk(tmp_path / "nope.csv", None, "teams").level == "BLOCK"


def test_two_rows_per_game():
    assert two_rows_per_game(pd.DataFrame({"game_id": [1, 1, 2]}), "tg").level == "BLOCK"
    assert two_rows_per_game(pd.DataFrame({"game_id": [1, 1, 2, 2]}), "tg").level == "PASS"


def test_summary_flags_block():
    blocked, md = summarize([Check("a", "PASS", ""), Check("b", "BLOCK", "short")])
    assert blocked and "BLOCK" in md and "| Check | Result | Detail |" in md


def test_summary_warn_is_not_block():
    blocked, _ = summarize([Check("a", "WARN", "hmm")])
    assert not blocked


def test_min_rows():
    df = pd.DataFrame({"a": range(5)})
    assert min_rows(df, 6, "x").level == "BLOCK"
    assert "5" in min_rows(df, 6, "x").detail and "6" in min_rows(df, 6, "x").detail
    assert min_rows(df, 5, "x").level == "PASS"


def test_teams_present():
    codes = pd.Series(sorted(TEAM_CODES))
    assert teams_present(codes, "t", 2024).level == "PASS"
    missing = teams_present(codes[codes != "UTA"], "t", 2024)
    assert missing.level == "BLOCK" and "UTA" in missing.detail
    assert teams_present(codes[:10], "t", 2015).level == "PASS"  # old season: not applicable


def test_gap_in_season_blocks():
    d = _dates(("2024-11-20", "2024-12-01"), ("2024-12-16", "2024-12-20"))
    c = no_date_gaps(d, "g")
    assert c.level == "BLOCK" and "2024-12-01" in c.detail and "2024-12-16" in c.detail


def test_small_gap_passes():
    assert no_date_gaps(_dates(("2024-11-20", "2024-12-01"), ("2024-12-10", "2024-12-20")), "g").level == "PASS"


def test_summer_gap_passes():
    assert no_date_gaps(_dates(("2024-04-10", "2024-04-16"), ("2024-10-04", "2024-10-10")), "g").level == "PASS"


def test_summer_gap_blocks_when_breaks_off():
    d = _dates(("2024-04-10", "2024-04-16"), ("2024-10-04", "2024-10-10"))
    assert no_date_gaps(d, "g", season_breaks=False).level == "BLOCK"


def test_olympic_break_passes():
    assert no_date_gaps(_dates(("2026-01-25", "2026-02-05"), ("2026-02-25", "2026-03-10")), "g").level == "PASS"


def test_covid_pause_passes():
    assert no_date_gaps(_dates(("2020-03-01", "2020-03-11"), ("2020-08-01", "2020-08-10")), "g").level == "PASS"


def test_two_rows_per_game_blocks_missing_ids():
    assert two_rows_per_game(pd.DataFrame({"game_id": [1, 1, None, None]}), "tg").level == "BLOCK"


def test_long_summer_gap_blocks():
    assert no_date_gaps(_dates(("2023-06-10", "2023-06-15"), ("2023-12-01", "2023-12-05")), "g").level == "BLOCK"


def test_normal_summer_gap_passes():
    assert no_date_gaps(_dates(("2023-06-10", "2023-06-20"), ("2023-10-08", "2023-10-15")), "g").level == "PASS"


def test_2012_lockout_passes():
    assert no_date_gaps(_dates(("2012-06-01", "2012-06-11"), ("2013-01-19", "2013-01-25")), "g").level == "PASS"


def test_2020_bubble_to_2021_passes():
    assert no_date_gaps(_dates(("2020-09-20", "2020-09-28"), ("2021-01-13", "2021-01-20")), "g").level == "PASS"


def test_one_home_row_per_game():
    ok = pd.DataFrame({"game_id": [1, 1, 2, 2], "is_home": [True, False, False, True]})
    assert one_home_row(ok, "home").level == "PASS"
    assert one_home_row(ok.assign(is_home=False), "home").level == "BLOCK"
    assert one_home_row(ok.assign(is_home=True), "home").level == "BLOCK"


def test_one_home_row_explains_what_is_wrong():
    df = pd.DataFrame({
        "game_id": [1, 1, 2, 2, 3, 3],
        "season": [2011, 2011, 2011, 2011, 2015, 2015],
        "team": ["TOR", "MTL", "BOS", "NYR", "DAL", "CHI"],
        "is_home": [True, True, False, False, True, False],
    })
    c = one_home_row(df, "home")
    assert c.level == "BLOCK"
    assert "2 games" in c.detail
    assert "both teams marked home: 1" in c.detail and "neither team marked home: 1" in c.detail
    assert "2011-12: 2" in c.detail
    assert "TOR/MTL" in c.detail


def test_goalie_coverage_warns_on_missing_rows():
    from nhl.checks import goalie_coverage
    tg = pd.DataFrame({"game_id": [1, 1, 2, 2], "season": 2019, "team": ["TOR", "BOS", "TOR", "BOS"], "playoff": False})
    gg = pd.DataFrame({"game_id": [1, 1, 2], "team": ["TOR", "BOS", "TOR"]})
    c = goalie_coverage(tg, gg, "Goalie coverage")
    assert c.level == "WARN" and "2019-20" in c.detail and "2" in c.detail and "BOS" in c.detail
    assert goalie_coverage(tg, pd.concat([gg, pd.DataFrame({"game_id": [2], "team": ["BOS"]})]), "x").level == "PASS"


def test_goalie_coverage_ignores_playoffs():
    from nhl.checks import goalie_coverage
    tg = pd.DataFrame({"game_id": [1], "season": 2019, "team": ["TOR"], "playoff": True})
    assert goalie_coverage(tg, pd.DataFrame({"game_id": [], "team": []}), "x").level == "PASS"
