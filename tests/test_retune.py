import hashlib
import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from nhl.engine.ratings import DEFAULT_PARAMS_PATH, RatingParams
from scripts.studies import retune as rt
from scripts.studies import tune_ratings as tr
from tests.test_ratings import synthetic_league

PARAMS = RatingParams.load(DEFAULT_PARAMS_PATH)
SIM = json.loads((DEFAULT_PARAMS_PATH.parent / "sim.json").read_text())


def fake_tables(seasons=range(2014, 2025), n=40, seed=0):
    """Plain tables: games with dates half in October, half in February; tg/gg only need a season column."""
    r = np.random.default_rng(seed)
    games = pd.concat([pd.DataFrame({
        "game_id": [s * 1000 + i for i in range(n)], "season": s,
        "game_date": [f"{s}-10-15" if i % 2 == 0 else f"{s + 1}-02-15" for i in range(n)],
        "home_win": r.random(n) < 0.54}) for s in seasons], ignore_index=True)
    side = pd.DataFrame({"season": list(seasons)})
    return games, side.copy(), side.copy()


def const_frame(p):
    """A fake sim_frame: every game of the asked seasons gets chance p."""
    def f(games, tg, gg, params, sim, seasons, n_sims, seed):
        g = games[games.season.isin(seasons)]
        return g[["game_id", "season", "game_date", "home_win"]].assign(p_home_win=p)
    return f


def params_digest():
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in DEFAULT_PARAMS_PATH.parent.glob("*.json")}


# ---------- tune_ratings.optimise: new optional arguments ----------

def test_optimise_only_moves_the_named_settings():
    games, tg, gg = synthetic_league(n_teams=6, seasons=(2014, 2015), days=10)
    games["home_win"] = games.home_goals > games.away_goals
    best, search, _ = tr.optimise(games, tg, gg, PARAMS, maxiter=4, only=("carryover", "prior_games"))
    others = [n for n, _ in tr.SETTINGS if n not in ("carryover", "prior_games")]
    assert all(row[n] == getattr(PARAMS, n) for row in search for n in others)
    assert any(row["carryover"] != PARAMS.carryover for row in search)
    with pytest.raises(ValueError):
        tr.optimise(games, tg, gg, PARAMS, maxiter=2, only=("nope",))


def test_optimise_last_limits_what_the_engine_sees(monkeypatch):
    games, tg, gg = synthetic_league(n_teams=6, seasons=(2014, 2015, 2016, 2017), days=8)
    games["home_win"] = games.home_goals > games.away_goals
    seen = []

    def spy(g, t, q, p, **kw):
        seen.append((g.season.max(), t.season.max(), q.season.max()))
        return g.assign(home_xg=3.0, away_xg=2.8)
    monkeypatch.setattr(tr, "expected_goals", spy)
    tr.optimise(games, tg, gg, PARAMS, maxiter=2, last=2016)
    assert seen and all(max(s) <= 2016 for s in seen)


# ---------- piece (a) ----------

def test_piece_a_wiring(monkeypatch):
    games, tg, gg = fake_tables()
    tune = {0.0: 0.700, 0.25: 0.690, 0.5: 0.680, 0.75: 0.690, 1.0: 0.700}
    check = {0.0: 0.71, 0.25: 0.71, 0.5: 0.7003, 0.75: 0.71, 1.0: 0.7000}
    calls, keeps = [], []

    def fake_ll(g, t, q, params, sim, seasons, n_sims, seed):
        calls.append((sim["ot_edge"], tuple(seasons), n_sims, seed))
        return (tune if min(seasons) == 2015 else check)[sim["ot_edge"]]
    monkeypatch.setattr(rt, "sim_ll", fake_ll)
    monkeypatch.setattr(rt, "keep_adjustment", lambda *a: keeps.append(a) or tr.keep_adjustment(*a))
    a = rt.piece_a(games, tg, gg, PARAMS, SIM, n_sims=2000, seed=7)
    assert keeps == [(0.680, 0.700, 0.7003, 0.7000)]
    assert a["kept"] and a["k"] == 0.5
    assert {c[2] for c in calls} == {2000} and {c[3] for c in calls} == {7}  # paired: same seed for every k
    assert {c[1] for c in calls} == {tuple(range(2015, 2023)), (2023, 2024)}
    assert sorted(c[0] for c in calls if c[1] == (2023, 2024)) == [0.5, 1.0]  # check only for best k and k = 1
    assert a["table"].check.isna().sum() == 3


def test_piece_a_dropped_keeps_k_1(monkeypatch):
    games, tg, gg = fake_tables()
    monkeypatch.setattr(rt, "sim_ll", lambda g, t, q, p, sim, s, n, seed: 0.69 + 0.0001 * (1 - sim["ot_edge"]))
    a = rt.piece_a(games, tg, gg, PARAMS, SIM, n_sims=10, seed=1)
    assert not a["kept"] and a["k"] == 1.0


# ---------- piece (b) ----------

def test_piece_b_wiring(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    starts, keeps = [], []

    def fake_opt(g, t, q, start, maxiter, deadline, log_path, only=None, **kw):
        starts.append(((start.carryover, start.prior_games), set(only)))
        return replace(start, carryover=start.carryover - 0.1), [{}] * 3, False

    def fake_score(g, t, q, p, first, last):
        base = 0.690 if first == 2015 else 0.700
        return base - (0.002 if abs(p.carryover - 0.6) < 1e-9 else 0.001 if abs(p.carryover - 0.8) < 1e-9 else 0)
    monkeypatch.setattr(rt, "optimise", fake_opt)
    monkeypatch.setattr(rt, "score", fake_score)
    monkeypatch.setattr(rt, "keep_adjustment", lambda *a: keeps.append(a) or tr.keep_adjustment(*a))
    b = rt.piece_b(games, tg, gg, PARAMS, (0.9, 50), maxiter=5, deadline=None, folder=tmp_path)
    assert starts == [((0.7, 50), {"carryover", "prior_games"}), ((0.9, 50), {"carryover", "prior_games"})]
    assert keeps == [(0.688, 0.690, 0.698, 0.700)]   # winner = start 0.7 (-> 0.6), vs today's pair
    assert b["kept"] and b["params"].carryover == pytest.approx(0.6)
    assert b["params"].half_life_games == PARAMS.half_life_games


def test_piece_b_dropped_leaves_params(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, *a, **k: (replace(s, carryover=0.5), [], False))
    monkeypatch.setattr(rt, "score", lambda *a: 0.69)
    b = rt.piece_b(games, tg, gg, PARAMS, (0.9, 50), maxiter=5, deadline=None, folder=tmp_path)
    assert not b["kept"] and b["params"] == PARAMS


# ---------- nested predictions ----------

def test_nested_tuning_only_sees_earlier_seasons(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    opt_seen, pred_seen = [], []

    def spy_opt(g, t, q, start, maxiter, deadline, log_path, last=None, **kw):
        opt_seen.append((last, g.season.max(), t.season.max(), q.season.max(), start))
        return start, [], False

    def spy_frame(g, t, q, params, sim, seasons, n_sims, seed):
        pred_seen.append((tuple(seasons), t.season.max(), q.season.max(), sim["ot_edge"]))
        return const_frame(0.55)(g, t, q, params, sim, seasons, n_sims, seed)
    monkeypatch.setattr(rt, "optimise", spy_opt)
    monkeypatch.setattr(rt, "sim_frame", spy_frame)
    sim = {**SIM, "ot_edge": 0.5}
    d, info, valid = rt.nested_predictions(games, tg, gg, PARAMS, sim, 2000, 3, maxiter=5, nested_min=1,
                                           deadline=None, folder=tmp_path)
    assert valid
    assert [o[0] for o in opt_seen] == [2017, 2018, 2019, 2020, 2021]
    assert all(o[0] == o[1] == o[2] == o[3] for o in opt_seen)        # every table handed in stops at S-1
    assert all(o[4] is PARAMS for o in opt_seen)                       # warm start = kept values
    assert pred_seen == [((s,), s, s, 0.5) for s in range(2018, 2023)]  # predicting S: history up to S only
    assert sorted(d.season.unique()) == list(range(2018, 2023))


# ---------- piece (c) ----------

def overconfident(seasons, n=3000, stretch=2.0, seed=0):
    r = np.random.default_rng(seed)
    q = r.uniform(0.35, 0.75, n)
    p = 1 / (1 + np.exp(-stretch * np.log(q / (1 - q))))
    return pd.DataFrame({"season": np.resize(list(seasons), n), "home_win": r.random(n) < q, "p_home_win": p,
                         "game_date": np.where(np.arange(n) % 2 == 0, "2020-11-01", "2021-01-15")})


def test_piece_c_kept_on_overconfident(monkeypatch):
    keeps = []
    monkeypatch.setattr(rt, "keep_adjustment", lambda *a: keeps.append(a) or tr.keep_adjustment(*a))
    nested, check = overconfident(range(2018, 2023)), overconfident((2023, 2024), seed=1)
    c = rt.piece_c(nested, check, home_rate=0.54)
    assert c["kept"] and c["s_early"] < 1 and c["s_late"] < 1
    tw, two, cw, cwo = keeps[0]
    assert two == pytest.approx(rt.log_loss(nested.p_home_win, nested.home_win))
    assert cwo == pytest.approx(rt.log_loss(check.p_home_win, check.home_win))
    assert tw < two and cw < cwo


def test_piece_c_uses_month_groups():
    nested = overconfident(range(2018, 2023))
    early = nested.game_date.str[5:7].isin(["10", "11"])
    nested.loc[~early, "p_home_win"] = 0.5 + (nested.loc[~early, "p_home_win"] - 0.5) * 0.3  # late: underconfident
    c = rt.piece_c(nested, overconfident((2023, 2024)), home_rate=0.54)
    assert c["s_early"] < 1 < c["s_late"]


def test_piece_c_dropped_when_nothing_to_fix():
    rate = 0.54
    nested = overconfident(range(2018, 2023)).assign(p_home_win=rate)
    c = rt.piece_c(nested, nested.copy(), home_rate=rate)
    assert not c["kept"]


# ---------- the whole run ----------

def run_with_fakes(monkeypatch, tmp_path, games, tg, gg, p=0.54):
    monkeypatch.setattr(rt, "load_inputs", lambda: (games, tg, gg))
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, *a, **k: (s, [], False))
    monkeypatch.setattr(rt, "score", lambda *a: 0.69)
    monkeypatch.setattr(rt, "sim_frame", const_frame(p))
    return rt.run(str(tmp_path / "out"))


def test_run_nothing_kept_writes_unchanged_proposals(monkeypatch, tmp_path):
    before = params_digest()
    games, tg, gg = fake_tables()
    rate = float(games[games.season.between(2015, 2022)].home_win.mean())
    assert run_with_fakes(monkeypatch, tmp_path, games, tg, gg, p=rate) == 0
    out = tmp_path / "out"
    assert json.loads((out / "ratings_proposed.json").read_text()) == PARAMS.to_dict()
    sim = json.loads((out / "sim_proposed.json").read_text())
    assert sim["ot_edge"] == 1.0 and "shrink" not in sim
    drop = ("ot_edge", "shrink")
    assert {k: v for k, v in sim.items() if k not in drop} == {k: v for k, v in SIM.items() if k not in drop}
    text = (out / "report.md").read_text()
    assert text.count("DROPPED") >= 3 and "KEPT" not in text
    assert params_digest() == before


def test_run_refuses_locked_rows(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    tg = pd.concat([tg, pd.DataFrame({"season": [2025]})])
    assert run_with_fakes(monkeypatch, tmp_path, games, tg, gg) == 1
    assert "FAILED" in (tmp_path / "out" / "report.md").read_text()
    assert not (tmp_path / "out" / "ratings_proposed.json").exists()


def test_sim_frame_real_code_path():
    games, tg, gg = synthetic_league(n_teams=6, seasons=(2014, 2015), days=10)
    games["home_win"] = games.home_goals > games.away_goals
    d = rt.sim_frame(games, tg, gg, PARAMS, SIM, [2015], n_sims=50, seed=1)
    assert len(d) == (games.season == 2015).sum() and d.p_home_win.between(0, 1).all()
    assert {"game_date", "home_win"} <= set(d.columns)


# ---------- nested validity and save-as-you-go ----------

def test_nested_invalid_when_a_search_stops_early(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    tried = {2018: 50, 2019: 50, 2020: 19, 2021: 50, 2022: 50}
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, last=None, **k: (s, [{}] * tried[last + 1], True))
    monkeypatch.setattr(rt, "sim_frame", const_frame(0.55))
    _, _, valid = rt.nested_predictions(games, tg, gg, PARAMS, SIM, 10, 1, 5, 1, None, tmp_path)
    assert not valid
    tried[2020] = 20
    assert rt.nested_predictions(games, tg, gg, PARAMS, SIM, 10, 1, 5, 1, None, tmp_path)[2]
    # finished by itself with few settings tried: fine
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, last=None, **k: (s, [{}] * 3, False))
    assert rt.nested_predictions(games, tg, gg, PARAMS, SIM, 10, 1, 5, 1, None, tmp_path)[2]


def test_nested_invalid_when_time_gone_at_start(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, **k: (s, [{}] * 50, False))
    monkeypatch.setattr(rt, "sim_frame", const_frame(0.55))
    now = rt.time.time()
    assert not rt.nested_predictions(games, tg, gg, PARAMS, SIM, 10, 1, 5, 1, now - 1, tmp_path)[2]
    # enough time for the searches but not for the simulations still to come (7 seasons x 100 s x 1.5)
    assert not rt.nested_predictions(games, tg, gg, PARAMS, SIM, 10, 1, 5, 1, now + 600, tmp_path,
                                     secs_per_season=100)[2]


def informative(games, tg, gg, params, sim, seasons, n_sims, seed):
    """Fake predictions that shrink would change a lot (so a valid piece (c) is kept)."""
    g = games[games.season.isin(seasons)]
    return g[["game_id", "season", "game_date", "home_win"]].assign(p_home_win=np.where(g.home_win, 0.7, 0.3))


def test_incomplete_nested_drops_shrink(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    monkeypatch.setattr(rt, "load_inputs", lambda: (games, tg, gg))
    monkeypatch.setattr(rt, "score", lambda *a: 0.69)
    monkeypatch.setattr(rt, "sim_frame", informative)
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, *a, **k: (s, [{}] * 50, False))
    assert rt.run(str(tmp_path / "ok")) == 0
    assert "shrink" in json.loads((tmp_path / "ok" / "sim_proposed.json").read_text())   # valid: kept
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, *a, **k: (s, [{}] * 5, True))
    assert rt.run(str(tmp_path / "bad")) == 0
    assert "shrink" not in json.loads((tmp_path / "bad" / "sim_proposed.json").read_text())
    text = (tmp_path / "bad" / "report.md").read_text()
    head = text.split("## Piece (a)")[0]
    assert "**WARNING: the nested run is incomplete" in head
    assert "NOT VALID (nested run incomplete)" in text and "Unfinished" not in text


def test_results_saved_after_each_step(monkeypatch, tmp_path):
    games, tg, gg = fake_tables()
    monkeypatch.setattr(rt, "load_inputs", lambda: (games, tg, gg))
    monkeypatch.setattr(rt, "score", lambda g, t, q, p, a, b: 0.69 - 0.002 * (p.carryover < 0.9))
    monkeypatch.setattr(rt, "optimise", lambda g, t, q, s, *a, **k: (replace(s, carryover=0.6), [], False))
    monkeypatch.setattr(rt, "sim_frame", const_frame(0.55))

    def killed(*a, **k):  # the job hits its time limit during the nested runs
        raise KeyboardInterrupt
    monkeypatch.setattr(rt, "nested_predictions", killed)
    with pytest.raises(KeyboardInterrupt):
        rt.run(str(tmp_path / "out"))
    out = tmp_path / "out"
    assert (out / "piece_a.csv").exists() and json.loads((out / "piece_b.json").read_text())["kept"]
    assert json.loads((out / "ratings_proposed.json").read_text())["carryover"] == 0.6  # (b) decided -> in proposal
    assert json.loads((out / "sim_proposed.json").read_text())["ot_edge"] == 1.0
    text = (out / "report.md").read_text()
    assert "## Piece (b)" in text and "Unfinished" in text and "## Piece (c)" not in text
    # an ordinary error keeps the saved sections and says FAILED at the top
    monkeypatch.setattr(rt, "nested_predictions", lambda *a, **k: 1 / 0)
    assert rt.run(str(tmp_path / "out2")) == 1
    text = (tmp_path / "out2" / "report.md").read_text()
    assert text.splitlines()[2].startswith("FAILED") and "## Piece (b)" in text
    assert (tmp_path / "out2" / "nested_predictions.parquet").exists() is False
