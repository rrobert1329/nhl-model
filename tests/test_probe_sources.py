"""probe_sources writes probe.md even when one section fails (here: no network at all)."""
from scripts.studies import probe_sources, results_dir


def test_probe_writes_report_and_survives_failures(tmp_path, monkeypatch):
    from nhl import settings
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")

    def get(url, **kw):
        raise ConnectionError("no network")

    out = tmp_path / "results" / "probe"
    assert probe_sources.run(str(out), get=get, sleep=lambda s: None) == 0
    text = (out / "probe.md").read_text()
    assert text.count("FAILED:") >= 3 and "no network" in text
    assert results_dir(str(tmp_path / "a" / "b")).is_dir()


def test_probe_sections_work_on_small_data(tmp_path, monkeypatch):
    import pandas as pd
    from nhl import settings
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path)
    pd.DataFrame({"game_id": [1, 1], "season": 2019, "team": ["TOR", "BOS"], "is_home": [True, False], "goals_for": [3, 2],
                  "goals_against": [2, 3], "playoff": False, "game_date": "2019-11-08"}).to_parquet(tmp_path / "team_games.parquet")
    pd.DataFrame({"game_id": [1], "team": ["TOR"]}).to_parquet(tmp_path / "goalie_games.parquet")
    assert "1 regular-season team-games have no goalie row" in probe_sources.goalie_section()
    assert "BOS" in probe_sources.shootout_goals_section({"id": 1, "homeTeam": {"score": 3}, "awayTeam": {"score": 2}})
