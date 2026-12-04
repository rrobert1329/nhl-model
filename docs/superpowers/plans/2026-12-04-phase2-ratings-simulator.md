# NHL Model Phase 2 — Ratings Engine, Game Simulator, History Run — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An engine that rates every team and goalie using only past games, simulates each game minute by minute
(score effects, pulled goalies, 3-on-3 overtime, shootout), and writes a prediction for every past regular-season
game from 2015-16 to 2024-25.

**Architecture:** New package `nhl/engine/` (one job per file: game table, ratings, simulator, late-game rates) plus
study scripts in `scripts/studies/`. Everything heavy runs in a new hand-started GitHub "study" job that pulls the
data from Drive, runs one named study, and pushes its report and small result tables to Drive `NHL_Data/results/`.
Code sessions only write code, start study jobs and read their reports.

**Tech Stack:** Python 3.12, pandas, numpy, scipy (optimizer), pyarrow, pytest, GitHub Actions, rclone.

**Spec:** `docs/superpowers/specs/2026-12-04-nhl-model-design.md` plus decisions **D20-D33** in
`docs/decisions_log.md` (the Phase 2 design). Where they differ, D20-D33 win.

## Global Constraints

- Betting lines are **never** model inputs (no odds code in this phase).
- **Walk-forward:** a prediction for a game uses only games with `game_date` strictly before that game's date.
- **Regular season only** (D32): every engine input and output drops `playoff == True` rows.
- Seasons (D21): warm-up 2008-2014 (start-year labels); **tune 2015-2022**; **check 2023-2024**; **2025 locked**.
  Code refuses to compute or write predictions for season 2025 or later unless called with `unlock_locked=True`,
  which no Phase 2 script does. Season labels are start years (2015 = 2015-16).
- Judging (D28): ratings by **log loss of the home-win chance** (win = after OT/shootout); simulator by realism (spread
  of total goals per game, share of games reaching OT) across many games. Average goal error is never used.
- Adjustment keep rule (D25), written before any results: an adjustment stays if it lowers tuning-season log loss by at
  least **0.0005** and does not raise check-season log loss by more than **0.0005**. [Claude's call: the threshold
  value; Ryne approves with this plan.]
- All runs in GitHub jobs (D30); study outputs go to Drive `NHL_Data/results/<study>_<YYYYMMDD_HHMM>/` only; nothing is
  committed by a job.
- Plain English for a beginner in every report, docstring and commit; each module starts with a 2-3 line docstring.
- Every new rule or chosen number gets a `docs/decisions_log.md` entry (D34 onward) in the task that sets it.

## Review Focus

1. **Peeking at the future** (a game's own result or later games leaking into its rating) — the most damaging silent
   bug. → Task 4 test `test_rating_ignores_same_day_and_later_games`.
2. **Locked season leaking** (2025-26 predicted or summarized by accident) → Task 4 and Task 6 tests.
3. **Team relocations / first seasons** (Seattle 2021-22 has no history; Arizona → Utah 2024-25 is the same franchise
   code `UTA`) → Task 4 test `test_new_team_starts_at_league_average`.
4. **Missing starting goalie or a goalie with no history** → Task 3/4 tests (falls back to league average, counted in
   the report, never crashes).
5. **Unusual schedules** (2020-21 56-game divisional season, neutral-site games abroad, back-to-backs across a date
   line) → Task 3 tests `test_neutral_site_has_no_home_ice` and `test_back_to_back_uses_local_dates`.

---

## File structure

```
nhl/engine/__init__.py
nhl/engine/games.py          one row per regular-season game with context (rest, travel, neutral, starters)
nhl/engine/arenas.py         team-season arena locations + time zones (small reference table, in code)
nhl/engine/ratings.py        walk-forward team attack/defense + goalie ratings -> expected goals per side
nhl/engine/winprob.py        fast win chance from two expected-goal rates (used for tuning only)
nhl/engine/latergame.py      fit late-game rates (pull timing, empty-net scoring, score effects) from shot data
nhl/engine/simulate.py       minute-by-minute game simulator
nhl/ingest/shots.py          download + slim MoneyPuck shot files (2015-16 onward)
scripts/studies/probe_sources.py       one-off: print real headers / API fields the later tasks rely on
scripts/studies/tune_ratings.py        tune rating settings + adjustment keep/drop
scripts/studies/fit_latergame.py       fit late-game rates, save sim_params.json
scripts/studies/history_run.py         walk-forward predictions 2015-2024 + realism report
.github/workflows/study.yml            hand-started job: pull data, run one study, push results to Drive
nhl/params/ratings.json  nhl/params/sim.json   chosen settings (committed after review)
tests/test_games.py tests/test_ratings.py tests/test_winprob.py tests/test_simulate.py tests/test_latergame.py tests/test_shots.py
```

---

### Task 1: Study job, source probe, goalie-gap check

**Files:** Create `.github/workflows/study.yml`, `scripts/studies/__init__.py`, `scripts/studies/probe_sources.py`;
Modify `scripts/drive_sync.sh` (new `pull-study` / `push-results` modes), `scripts/update_data.py` +
`nhl/checks.py` (goalie-gap check), `playbooks/deepdive/CHECKS.md`; Test `tests/test_workflows.py`,
`tests/test_update_data.py`.

**Interfaces:**
- Produces: workflow `study` with `workflow_dispatch` input `study` (choice of script names in `scripts/studies/`)
  and `args` (string); it runs `drive_sync.sh pull-study` (all of `work/`, `raw/shots/`, `raw/sizes.json`), then
  `python -m scripts.studies.<study> --out "$NHL_DATA_DIR/results/<study>_<stamp>" <args>`, then
  `drive_sync.sh push-results` with `if: always()`. Concurrency group `nhl-study`, timeout 120 min.
- Produces: `results_dir(out: str) -> Path` helper in `scripts/studies/__init__.py` (creates the folder, returns it).
- Produces: `nhl.checks.goalie_coverage(team_games, goalie_games, name) -> Check` — WARN (not BLOCK) listing
  regular-season team-games with no goalie row, count per season and up to 5 examples. Wired into `update_data.py`.

- [ ] **Step 1: Failing tests:** `test_study_workflow_parses` (yaml loads; input `study` exists; push step has
  `if: always()`; timeout-minutes 120); `test_goalie_coverage_warns_on_missing_rows` (one team-game without a goalie
  row → WARN naming the season and game id; full coverage → PASS).
- [ ] **Step 2: Run — expect FAIL.**
- [ ] **Step 3: Implement** the workflow (copy the secrets/rclone/Python steps from `daily-data.yml`), the two
  drive_sync modes (copy only, never delete), `goalie_coverage`, and `probe_sources.py`, which writes `probe.md`
  containing: the header and 3 rows of MoneyPuck `shots_2023.zip`; the shot data dictionary rows for columns whose
  names contain `goal`, `empty`, `time`, `period`, `home`, `team`, `goalie`; one `/v1/schedule/<date>` game object for
  a 2019-11-08 Prague game and one ordinary game (to see whether a neutral-site field and venue exist); the 87
  team-games without a goalie row from today's data (season, game, team).
- [ ] **Step 4: Run `pytest -q` — PASS.** Commit `"Study job, source probe, goalie coverage check"`.
- [ ] **Step 5: Hand-off check (controller, not the implementer):** after merge to the working branch, start
  *study → probe_sources*; read `probe.md` from Drive; write the confirmed shot column names and the neutral-site
  field into `docs/decisions_log.md` D34 and into the briefs of Tasks 2 and 3. If the 87 missing goalie rows are a
  pattern (one team/season), log it in `NOTES.md` and decide with Ryne before Task 4.

---

### Task 2: Shot files ingest (late-game data)

**Files:** Create `nhl/ingest/shots.py`; Modify `scripts/studies/` (a `fetch_shots` study); Test `tests/test_shots.py`.

**Interfaces:**
- Consumes: shot column names confirmed in D34 (Task 1 probe); `download` and `Check` from Phase 1.
- Produces: `slim_shots(zip_path: Path) -> pd.DataFrame` with columns `game_id, season, period, game_seconds,
  team, is_home, is_goal, home_empty_net, away_empty_net, home_goals_before, away_goals_before, goalie_id`
  (regular season only; `game_id` in the same 10-digit form as `team_games`).
- Produces: study `fetch_shots` — downloads `shots_<s>.zip` for 2015..2024 that are not already in `raw/shots/`,
  writes `raw/shots/shots_slim_<s>.parquet`; BLOCK-style failure (exit 1, nothing written for that season) if a
  season's shot goals disagree with `team_games` goals for more than 1% of games.

- [ ] **Step 1: Failing tests:** `test_slim_keeps_regular_season_only`; `test_game_id_matches_team_games_format`;
  `test_goal_count_check_blocks_when_off` (fixture with 2% of games mismatched → raises with the season named).
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Implement.**  - [ ] **Step 4: Run — PASS.** Commit
  `"Slim MoneyPuck shot files for late-game modelling"`.
- [ ] **Step 5 (controller):** run *study → fetch_shots*; confirm the report shows 10 seasons and the goal-count check
  passing.

---

### Task 3: Game table with context (rest, travel, neutral site, starters)

**Files:** Create `nhl/engine/__init__.py`, `nhl/engine/arenas.py`, `nhl/engine/games.py`; Test `tests/test_games.py`.

**Interfaces:**
- Consumes: `work/team_games.parquet`, `work/goalie_games.parquet` (Phase 1 columns), the neutral-site source named
  in D34, the slim shot tables from Task 2 (for starter detection).
- Produces: `ARENAS: dict[str, list[tuple[int, int, float, float, str]]]` — team → list of
  (first_season, last_season, lat, lon, IANA time zone); metro-level coordinates (moves inside a metro ignored).
- Produces: `build_games(team_games, goalie_games, neutral_games: pd.DataFrame, starters: pd.DataFrame) -> pd.DataFrame`
  with one row per **regular-season** game: `game_id, season, game_date, home, away, neutral (bool),
  home_goals, away_goals, went_ot (bool), home_rest_days, away_rest_days, home_b2b, away_b2b, home_travel_miles,
  away_travel_miles, home_tz_jump, away_tz_jump, home_starter_id, away_starter_id` (`*_tz_jump` = True when the time
  zone offset differs by ≥ 2 hours from the team's previous game; first game of a season: rest 7 days, no travel).
- Produces: `starters_from_shots(shots_slim) -> DataFrame[game_id, team, starter_id]` = the goalie facing the team's
  opponent's first shot of the game.

- [ ] **Step 1: Failing tests:** `test_back_to_back_uses_local_dates` (games on consecutive local dates → b2b True,
  even when the UTC timestamps are 2 days apart); `test_travel_miles_between_arenas` (BOS→LAK ≈ 2,600 miles ±50);
  `test_tz_jump_flag` (NYR→VGK True, NYR→PHI False); `test_neutral_site_has_no_home_ice` (row with `neutral=True`
  keeps both teams' travel to the venue coordinates); `test_playoffs_dropped`; `test_missing_starter_is_na_not_error`.
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Implement.** Neutral-site venue coordinates come from a small dict in
  `arenas.py` keyed by venue city (Stockholm, Helsinki, Prague, Tampere, Berlin, Gothenburg, outdoor-game cities);
  any neutral game whose venue is missing raises `ValueError` naming it. Starters: from Task 2's slim shots (2015+
  only, the only seasons predicted); earlier seasons leave starters NA. Rebuild `went_ot` from MoneyPuck goals plus
  `results` where available; if MoneyPuck lacks a period/OT signal, use the shot table's last period (D34 records which).
- [ ] **Step 4: Run — PASS.** Commit `"Game table with rest, travel, neutral sites and starting goalies"`.

### Task 4: Walk-forward ratings and the fast win chance

**Files:** Create `nhl/engine/ratings.py`, `nhl/engine/winprob.py`; Test `tests/test_ratings.py`, `tests/test_winprob.py`.

**Interfaces:**
- Consumes: `build_games` output, `team_games` (per-team xG and goals), `goalie_games`.
- Produces: `@dataclass RatingParams(half_life_games: float, carryover: float, prior_games: float, xg_weight: float,
  goalie_prior_shots: float, home_ice: float, b2b: float, travel_per_1000mi: float, tz_jump: float, use: frozenset[str])`
  (`use` ⊆ {"home","b2b","travel","tz"} = adjustments switched on; defaults in `nhl/params/ratings.json`).
- Produces: `expected_goals(games: pd.DataFrame, team_games, goalie_games, params: RatingParams,
  unlock_locked: bool = False) -> pd.DataFrame` adding `home_xg, away_xg` (expected goals per 60 minutes for each side)
  to every game row, using only games strictly before that game's date. Raises `ValueError` if any row is season ≥ 2025
  and `unlock_locked` is False.
- Produces: `home_win_prob(home_xg: np.ndarray, away_xg: np.ndarray) -> np.ndarray` — regulation goals as independent
  Poisson; a regulation tie is split by the two rates' share (tuning approximation, documented as such).
- Method (what the tests and signatures leave open): a team's attack = weighted average of
  `xg_weight·sva_xg_for + (1−xg_weight)·goals_for` per game with weight `0.5 ** (games_ago / half_life_games)`;
  defense likewise with the against columns; at a season's first game the prior is
  `carryover·last_season_final + (1−carryover)·league_average`, mixed in as `prior_games` pseudo-games. Goalie
  quality = shrunk goals saved above expected per shot (`goalie_prior_shots` pseudo-shots at 0); it scales the
  opponent's expected goals. A team or goalie with no history starts at league average.

- [ ] **Step 1: Failing tests:** `test_rating_ignores_same_day_and_later_games` (changing the result of the game
  itself and of every later game leaves its `home_xg`/`away_xg` unchanged); `test_locked_season_refused`
  (season 2025 row → ValueError; `unlock_locked=True` → no error); `test_new_team_starts_at_league_average`
  (SEA's first 2021 game xg = league average ± prior effects only); `test_carryover_pulls_toward_league_average`;
  `test_goalie_without_history_is_average`; `test_home_win_prob_symmetric` (equal rates, no home ice → 0.5);
  `test_home_win_prob_monotonic`.
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Implement** (vectorized per season; a loop over dates is fine if it runs
  under 2 minutes for 2008-2024 in CI — state the measured time in the report).
- [ ] **Step 4: Run — PASS.** Commit `"Walk-forward team and goalie ratings, fast win chance"`.

---

### Task 5: Late-game rates and the minute-by-minute simulator

**Files:** Create `nhl/engine/latergame.py`, `nhl/engine/simulate.py`, `scripts/studies/fit_latergame.py`,
`nhl/params/sim.json`; Test `tests/test_latergame.py`, `tests/test_simulate.py`.

**Interfaces:**
- Consumes: slim shots (Task 2), game table (Task 3).
- Produces: `fit_latergame(shots, games) -> dict` with: `pull_rate[deficit][minute_remaining]` (chance the trailing
  team has pulled its goalie, deficit 1-3, last 5 minutes), `en_goal_for_mult` and `en_goal_against_mult` (scoring
  rate multipliers while the goalie is pulled, relative to normal), `score_effect[lead]` (rate multiplier for the
  trailing and leading team, lead −3..+3), `ot_goal_rate` (3-on-3, goals per minute per team relative to regulation),
  `shootout_home_win` (share). Fit on **tuning seasons only** (2015-2022).
- Produces: `simulate(home_xg: np.ndarray, away_xg: np.ndarray, sim: dict, n_sims: int, seed: int)
  -> SimResult` where `SimResult` has `score_probs: np.ndarray[games, 11, 11]` (final score grid 0-10+),
  `p_home_win, p_ot, p_home_cover_minus_1_5, p_away_cover_plus_1_5` (arrays per game). Vectorized over games × sims
  with numpy; 60 one-minute steps (per-minute goal chance = rate/60 × score effect × empty-net state), then 5 minutes
  of 3-on-3 sudden death, then shootout. Same seed → identical output.

- [ ] **Step 1: Failing tests:** `test_same_seed_same_result`; `test_equal_teams_win_half` (±0.01 at 20,000 sims);
  `test_score_grid_sums_to_one`; `test_empty_net_raises_late_goals` (with pull rates set to 0 vs fitted, games
  decided by exactly 2 goals become more common with pulls on); `test_no_shootout_if_ot_goal`;
  `test_slate_speed` (16 games × 10,000 sims under 10 seconds); `test_fit_uses_tuning_seasons_only`.
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Implement.**  - [ ] **Step 4: Run — PASS.** Commit
  `"Late-game rate fit and minute-by-minute simulator"`.
- [ ] **Step 5 (controller):** run *study → fit_latergame*; commit the produced `nhl/params/sim.json` with a D35
  decisions-log entry summarizing the fitted values in plain English.

---

### Task 6: Tune ratings and keep/drop the adjustments

**Files:** Create `scripts/studies/tune_ratings.py`; Modify `nhl/params/ratings.json` (controller, after review);
Test `tests/test_tune_ratings.py`.

**Interfaces:**
- Consumes: `expected_goals`, `home_win_prob`, `RatingParams` (Task 4); game table (Task 3).
- Produces: study `tune_ratings` writing `report.md`, `search.csv` (every setting tried and its tuning log loss),
  `keep_drop.csv` (each adjustment: tuning and check log loss with and without it, verdict by the keep rule in Global
  Constraints), `best_params.json`.
- Method: `scipy.optimize.minimize` (Nelder-Mead) on tuning-season log loss over the continuous settings, starting from
  the defaults; then each adjustment in {home, b2b, travel, tz} is switched off one at a time from the best setting and
  judged by the keep rule. Check seasons are scored **once**, after the settings are chosen; season 2025 is never
  loaded (`team_games` filtered to season ≤ 2024 before anything else — assert it).

- [ ] **Step 1: Failing tests:** `test_locked_season_never_loaded` (a 2025 row in the input → assertion error before
  any fitting); `test_keep_rule` (improvement 0.0006 & check worse 0.0003 → keep; improvement 0.0004 → drop; check
  worse 0.0006 → drop); `test_check_seasons_scored_after_choice` (the optimizer's objective never sees 2023-2024 rows).
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Implement.**  - [ ] **Step 4: Run — PASS.** Commit
  `"Rating tuning study with pre-registered keep/drop rule"`.
- [ ] **Step 5 (controller):** run *study → tune_ratings*; bring Ryne the plain-English summary (chosen fade speed,
  carry-over, xG/goals mix, each adjustment kept or dropped and by how much); after his OK commit `ratings.json`
  and decision D36.

---

### Task 7: History run and realism report

**Files:** Create `scripts/studies/history_run.py`; Modify `playbooks/deepdive/PROCESS.md` (engine section),
`playbooks/deepdive/NOTES.md`; Test `tests/test_history_run.py`.

**Interfaces:**
- Consumes: everything above with committed `ratings.json` and `sim.json`.
- Produces: study `history_run` writing `history_predictions.parquet` (one row per regular-season game 2015-2024:
  `game_id, season, game_date, home, away, home_xg, away_xg, p_home_win, p_ot, p_home_cover_minus_1_5,
  p_away_cover_plus_1_5, score_probs` (flattened 11×11), `model_version`), and `report.md` with, separately for
  tuning and check seasons: log loss and a 10-bucket calibration table of `p_home_win`; real vs simulated share of
  games by total goals (0-10+); real vs simulated OT share. 10,000 sims per game. Copy of the parquet also written to
  Drive `work/history_predictions.parquet` for Phase 3.

- [ ] **Step 1: Failing tests:** `test_history_stops_at_2024` (no 2025 rows in output even if present in input);
  `test_realism_table_shapes` (total-goals table has 11 buckets for real and simulated; shares sum to 1).
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Implement.**  - [ ] **Step 4: Run — PASS.** Commit
  `"History run: walk-forward predictions 2015-2024 with realism report"`.
- [ ] **Step 5 (controller):** run *study → history_run*; summarize the report for Ryne in plain English; update
  `PROCESS.md` with how the engine works and `NOTES.md` (Phase 3 next).

## Done when

All tests pass; the history run's report exists on Drive with calibration and realism tables for tuning and check
seasons; `ratings.json`, `sim.json` and D34-D36 are committed; no file anywhere contains a 2025-26 prediction.
