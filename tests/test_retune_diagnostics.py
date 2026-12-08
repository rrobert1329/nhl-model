import numpy as np
import pandas as pd
import pytest

from nhl import settings
from scripts.studies import retune_diagnostics as rd
from scripts.studies import score_holdout as sh
from tests.test_history_run import league


def fake_pred(seasons, n=60, seed=0):
    r = np.random.default_rng(seed)
    rows = []
    for s in seasons:
        rows.append(pd.DataFrame({"game_id": [s * 1000 + i for i in range(n)], "season": s,
                                  "p_home_win": r.uniform(0.3, 0.7, n)}))
    return pd.concat(rows, ignore_index=True)


def fake_games(pred, seed=1):
    r = np.random.default_rng(seed)
    d = pred[["game_id", "season"]].copy()
    d["home_win"] = r.random(len(d)) < 0.5
    d["went_ot"] = pd.array(r.random(len(d)) < 0.25, dtype="boolean")
    # alternate Oct/Nov (months 10, 11) and Dec..Apr
    months = np.where(np.arange(len(d)) % 2 == 0, "10", "02")
    d["game_date"] = [f"2020-{m}-15" for m in months]
    return d


def test_2026_rows_dropped_before_use():
    hist, hold = fake_pred(range(2015, 2025)), fake_pred([2025, 2026])
    hold.loc[hold.season == 2026, "p_home_win"] = np.nan  # would poison any computation that touched it
    out = rd.predictions(hist, hold)
    assert out.season.max() == 2025 and out.p_home_win.notna().all()


def test_month_group():
    g = pd.Series(["2020-10-05", "2020-11-30", "2020-12-01", "2021-04-10"])
    assert list(rd.month_group(g)) == ["Oct-Nov", "Oct-Nov", "Dec-Apr", "Dec-Apr"]


def test_split_and_slope_tables():
    pred = fake_pred(range(2015, 2026), n=200)
    d = rd.frame(pred, fake_games(pred))
    ot = rd.ot_table(d)
    assert len(ot) == 11 and (ot.n_reg + ot.n_ot == 200).all()
    sl = rd.slope_tables(d)
    assert len(sl["season"]) == 11 and len(sl["pooled"]) == 4  # 2 periods x 2 month groups
    assert {"slope", "low", "high"} <= set(sl["season"].columns)


def test_grid_has_24_cells(monkeypatch):
    games, tg, gg = league(seasons=(2014, 2015, 2022))
    seen = []
    monkeypatch.setattr(rd, "score", lambda g, t, gg_, p, a, b: seen.append((p.carryover, p.prior_games)) or 0.69)
    cells = rd.grid(games, tg, gg, rd.RatingParams.load())
    assert len(cells) == 24 == len(set(seen))
    assert (0.9998, 50) in seen  # the 0.9998 row stands for today's carryover


def test_report_end_to_end(tmp_path, monkeypatch):
    games, tg, gg = league(seasons=(2014, 2015, 2022, 2023, 2024, 2025, 2026))
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    (tmp_path / "work").mkdir()
    ids = games[games.season.between(2015, 2024)].game_id
    h = games[games.season.between(2015, 2024)][["game_id", "season"]].assign(p_home_win=0.55)
    o = games[games.season >= 2025][["game_id", "season"]].assign(p_home_win=0.55)
    h.to_parquet(tmp_path / "work" / "history_predictions.parquet")
    o.to_parquet(tmp_path / "work" / "holdout_predictions.parquet")
    monkeypatch.setattr(sh, "load_holdout_inputs", lambda: (games, tg, gg, None))
    monkeypatch.setattr(rd, "score", lambda *a: 0.69)
    assert rd.run(str(tmp_path / "out")) == 0
    text = (tmp_path / "out" / "report.md").read_text()
    assert "information only (D43)" in text
    assert "2026-27" not in text


def test_missing_input_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "WORK_DIR", tmp_path / "work")
    assert rd.run(str(tmp_path / "out")) == 1
    assert "FAILED" in (tmp_path / "out" / "report.md").read_text()
