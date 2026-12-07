# Phase 3: Grading the Win Chances, Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score the model's home-win chances against two simple baselines and a calibration test, using the rules
in D42, ending in one plain-English report with a PASS/FAIL verdict.

**Architecture:** Pure scoring math lives in a new module `nhl/grade.py` (tested on made-up data). Two existing fetch
studies get a `--holdout` switch to cache 2025-26 and 2026-27 shots and results. A new study
`scripts/studies/score_holdout.py` predicts 2025-26 and 2026-27 with the model, builds both baselines for 2023-2026,
and writes the report. A `--dry-run` scores 2023-24/2024-25 only and never loads 2025+.

**Tech Stack:** Python 3.12, pandas, numpy, pytest; GitHub Actions `study.yml` + rclone to Drive (unchanged pattern).

**Spec:** `docs/decisions_log.md` D42 (rules), D21 (seasons and lock), D41 (moneyline-only fallback); design doc
`docs/superpowers/specs/2026-12-04-nhl-model-design.md` section 7, Phase 3.

## Global Constraints

- The pass/fail rules are D42 verbatim: bootstrap 10,000 resamples, model better in >= 95% vs each baseline;
  calibration slope 95% interval contains 1 and |level z| <= 1.96; Rule 1 on 2025-26 alone; Rule 2 on 2023+2024+2025
  pooled.
- Seasons use the start year (2025 = 2025-26). Tuning 2015-2022, check 2023-2024, locked 2025 and later (D21).
- Nothing may load a 2025+ row unless the caller explicitly unlocks (`unlock_locked=True` / `--holdout`). The dry run
  must raise if any 2025+ row reaches it.
- Betting lines are never inputs. Regular season only.
- The Phase 2 file `work/history_predictions.parquet` is read, never overwritten. 2023-24/2024-25 model numbers come
  from it.
- Every module starts with a 2-3 line plain-English docstring. Tests first. `set -o pipefail` when piping pytest.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
  `Claude-Session: https://claude.ai/code/session_01EHCohk6ZGf5R1EjLqMS7vq`.

## Review Focus

- A 2025+ row leaking into the dry run or into any baseline's "earlier seasons" tables: test that the dry run raises
  on a 2025 row, and that the frozen baseline for season S never sees a row from season >= S.
- Bootstrap pairing: the model and baseline must be resampled on the same games each round (paired), else the
  share is meaningless. Test with a model that is identical to the baseline -> share near 0.5, never >= 0.95.
- A starter unknown to the frozen goalie table must not trip `expected_goals`' 5% unmatched-starter guard: test that
  unknown starters are set to missing before the call.
- 2026-27 to date with zero or few games (shots file not published yet): the report must say "not available" and the
  verdict must still be produced from 2025-26.
- Bins with very few games: the luck band must be shown, the bin never judged.

---

### Task 1: Scoring math (`nhl/grade.py`)

**Files:**
- Create: `nhl/grade.py`
- Modify: `scripts/studies/history_run.py` (import `log_loss` from `nhl.grade` instead of defining it)
- Test: `tests/test_grade.py`

**Interfaces:**
- Produces:
  - `log_loss(p, y) -> float` (moved unchanged from history_run; history_run keeps working).
  - `bootstrap_share_better(p_model, p_base, y, n=10_000, seed=20261207) -> float`: share of paired resamples where
    the model's log loss is lower.
  - `calibration_checks(p, y) -> dict` with keys `slope`, `slope_low`, `slope_high`, `level_z`, `slope_ok`,
    `level_ok`, `passed` (slope by Newton-Raphson logistic fit of y on [1, logit(p)], 95% interval = slope +- 1.96 se).
  - `bins_table(p, y, width=0.05) -> DataFrame` columns `low, high, games, avg_predicted, actual, gap, luck_band`
    (luck_band = 1.96 * sqrt(avg_predicted*(1-avg_predicted)/games)).

- [ ] **Step 1: Write the failing tests** in `tests/test_grade.py`:
  - `test_log_loss_known_value`: p=[0.5,0.5], y=[1,0] -> `log(2)`.
  - `test_bootstrap_identical_models_never_pass`: p_model == p_base -> share < 0.95 (ties count as not better).
  - `test_bootstrap_clearly_better_model_passes`: 3,000 synthetic games, y drawn from p_true, model = p_true,
    base = 0.545 constant -> share >= 0.99.
  - `test_calibration_perfect_model_usually_passes`: 200 synthetic seasons of 3,900 games, perfect model -> passes in
    >= 85% of them.
  - `test_calibration_catches_overconfident`: logit scaled x1.6 -> `passed` False in >= 90% of 200 runs.
  - `test_calibration_catches_level_shift`: everyone's p 5 points too high -> `level_ok` False.
  - `test_bins_table_luck_band`: one bin of 100 games at p=0.6 -> luck_band ~= 0.096.
- [ ] **Step 2:** `pytest tests/test_grade.py -q` -> FAIL (module missing).
- [ ] **Step 3:** Implement in `nhl/grade.py`; switch `history_run` to import `log_loss`.
- [ ] **Step 4:** `set -o pipefail; pytest -q | tail -3` -> all pass (163 old + new).
- [ ] **Step 5:** Commit "Phase 3: scoring math for log loss, bootstrap and calibration".

### Task 2: Fetch the holdout seasons (`--holdout`)

**Files:**
- Modify: `scripts/studies/fetch_shots.py`, `scripts/studies/fetch_results.py`, `nhl/engine/games.py`
- Test: `tests/test_shots.py` or a new `tests/test_fetch_holdout.py`, `tests/test_games.py`

**Interfaces:**
- `fetch_shots.run(out, get=..., holdout=False)`: with `holdout=True` the seasons are `[2025, 2026]` instead of
  2015-2024. 2026 is the season in progress: it is always re-downloaded (never "already saved"), and a 404 for 2026
  is a WARN line ("not published yet"), not a failure. Same goal check, same cache folder.
- `fetch_results.run(out, ..., holdout=False)`: with `holdout=True` the date window is 2025-07-01 to yesterday (UTC)
  instead of 2015-10-01..2025-06-30; same file, same missing-game check restricted to that window.
- CLI: both accept `--holdout`. The report's first line says "Holdout fetch (D42): lock lifted for fetching only."
- `build_games(team_games, goalie_games, results, starters, last_season=2024)`: the new keyword replaces the fixed
  `LAST_SEASON` in the season filter; default unchanged.

- [ ] **Step 1: Failing tests:** holdout seasons list; 2026 404 -> WARN and exit 0 when 2025 passed; 2026 is
  re-downloaded even if cached; results window dates; `build_games(..., last_season=2026)` keeps 2026 rows and the
  default still drops them.
- [ ] **Step 2:** run them -> FAIL.
- [ ] **Step 3:** implement.
- [ ] **Step 4:** full suite passes.
- [ ] **Step 5:** Commit "Phase 3: holdout switch for the shot and result fetches".

### Task 3: Scoring study (`scripts/studies/score_holdout.py`)

**Files:**
- Create: `scripts/studies/score_holdout.py`
- Modify: `scripts/studies/history_run.py` (`predict` gains `seasons` and `unlock` keywords; defaults = today's
  behaviour, 2015-2024 and locked), `.github/workflows/study.yml` (add `score_holdout` to the choice list),
  `scripts/drive_sync.sh` (`push-results` also copies `work/holdout_predictions.parquet`), `tests/test_workflows.py`
  if it checks the choice list.
- Test: `tests/test_score_holdout.py`

**Interfaces:**
- Consumes: Task 1 functions; Task 2 `build_games(last_season=...)`; `history_run.load_sim`, `predict`,
  `RatingParams.load`, `expected_goals(..., unlock_locked=True)`, `remove_en`, `simulate`.
- Produces:
  - `home_rate(games) -> float`: home win rate over seasons 2015-2022 (raises if the window is empty).
  - `frozen_predictions(games, tg, gg, params, sim, season, n_sims, seed) -> DataFrame` (`game_id, p_home_win`):
    `tg`/`gg` filtered to `season < S` before the call; starters not in that `gg` set to missing first; then
    `expected_goals(..., unlock_locked=True)` -> `remove_en` -> `simulate`.
  - `run(out, sims=10_000, seed=20261207, dry_run=False) -> int`. Dry run: seasons 2023-2024 only, loads inputs with
    the existing locked loaders, calls `refuse_locked` on every table it builds. Official: model for 2025 and 2026
    via `predict(..., seasons=[2025, 2026], unlock=True)`; 2023-2024 model numbers read from
    `work/history_predictions.parquet`; baselines for 2023-2026. Writes `holdout_predictions.parquet` (both folder
    and `work/`, official only) and `report.md`. Exit code 0 whether PASS or FAIL; 1 only on missing inputs/errors.
- Report sections (plain English, beginner terms): verdict line `PHASE 3: PASS` / `PHASE 3: FAIL (rule ...)`; Rule 1
  table (log loss model / home rate / frozen, bootstrap shares) for 2025-26, with 2023-24 and 2024-25 rows labelled
  "seen once (D25)" and 2026-27 to date labelled "information only" (or "not available"); Rule 2 (slope + interval,
  level z, pass/fail) and the 5-point bins table with luck bands; "Not graded, known biased (D41)": predicted vs real
  overtime share, home -1.5 cover share, average total goals, and the average predicted chance of the real final
  score. Dry-run report headline: `DRY RUN - 2023-24/2024-25 only, no verdict`.

- [ ] **Step 1: Failing tests** with small fake tables (reuse fixtures/helpers from `tests/test_history_run.py`):
  dry run raises if any 2025 row is present; `frozen_predictions` for S never passes a row with season >= S to
  `expected_goals` (spy); unknown starters become missing; `home_rate` uses 2015-2022 only; verdict FAIL when the
  model equals the frozen baseline; 2026 with no games -> "not available" and a verdict still written.
- [ ] **Step 2:** run -> FAIL.
- [ ] **Step 3:** implement; add the workflow option and drive_sync line.
- [ ] **Step 4:** full suite passes.
- [ ] **Step 5:** Commit "Phase 3: scoring study with baselines, dry run and verdict".

### Task 4: Playbook and runbook

**Files:**
- Modify: `playbooks/deepdive/PROCESS.md` (Phase 3 section: what is graded, the two rules, where the report lands),
  `playbooks/deepdive/NOTES.md` item 16 (steps below, then "outcome: pending"), `CLAUDE.md` only if a path changed.
- Test: `tests/test_playbook.py` keeps passing.

- [ ] **Step 1:** Write the run order into NOTES item 16: (1) `fetch_shots --holdout`, (2) `fetch_results --holdout`,
  (3) `score_holdout --dry-run`, read it, (4) `score_holdout` official, once, (5) record the outcome under D42.
- [ ] **Step 2:** full suite passes; commit "Phase 3: playbook steps".

### After the plan (controller, not a task)

Merge once tests pass (standing permission). Dispatch the four runs in order via the GitHub API; stop after any
failure. The official run happens once; its outcome is appended to D42 before anything else is changed.
