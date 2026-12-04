# NHL Model Phase 1 — Repo, Playbook, Data Pipeline — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A repo whose playbook holds every decision so far, and a daily data job that downloads MoneyPuck and NHL
schedule/results, refuses to continue on any data gap, and stores clean tables on Drive.

**Architecture:** Python package `nhl/` (small modules, one job each) + thin scripts in `scripts/`. Downloads run in
GitHub Actions (the Claude Code container cannot reach moneypuck.com or api-web.nhle.com) and sync to Drive
`NHL_Data/` with rclone, as `cbb-model` does. Every pull goes through `nhl/checks.py`; any Block stops the run.

**Tech Stack:** Python 3.12, pandas, pyarrow, requests, pytest, rclone, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-04-nhl-model-design.md` (phases 2-6 get their own plans later).

## Global Constraints

- Betting lines are **never** model inputs. (No odds code in this phase at all.)
- Reports, docstrings and commit messages in plain English for a beginner reader; each module starts with a 2-3 line
  docstring saying what it does.
- Data never goes in git: local data lives in `data/` (git-ignored); the real copy is Drive `NHL_Data/`.
- Seasons use MoneyPuck's label = the **start year** (2026 = 2026-27). `season_label(2026) == "2026-27"`.
- Team codes are the NHL API's 3-letter codes (`TBL`, `NJD`, `LAK`, `SJS`, `UTA`…); every source is mapped into them.
- Data checks: **Block** = exit code 1, no outputs replaced; **Warn** = run continues, warning written to the report.
- MoneyPuck: credit MoneyPuck in the README; download only files listed on moneypuck.com/data.htm.
- Work on a branch; commit per task; never merge to `main` unless Ryne asks.

## Review Focus

1. **Truncated download** (the old notebooks' failure): a MoneyPuck file shorter than its last good size → Block, and
   the last good file stays in place. → Task 3 + Task 4 tests.
2. **Team code mismatch / relocated franchises** (MoneyPuck `T.B`, `N.J`, `L.A`, `S.J`; `ARI`→`UTA`, `ATL`→`WPG`)
   → any unmapped code is a Block, never silently dropped. → Task 2 tests.
3. **Postponed games** (NHL API `gameScheduleState` `PPD`/`CNCL`) → excluded from "expected games", not reported as
   missing. → Task 5 tests.
4. **MoneyPuck a day behind the NHL API** (yesterday's final game not yet in `all_teams.csv`) → Warn "MoneyPuck
   stale", not Block. → Task 6 test.
5. **Late west-coast games** whose UTC start is the next day → game date comes from the API's date field, never from
   the UTC timestamp. → Task 5 test.

---

## File structure

```
CLAUDE.md                         guide for every code session
README.md                         short description + MoneyPuck credit
requirements.txt  pytest.ini  .gitignore
docs/decisions_log.md             D1… (this phase writes D1-D14)
playbooks/deepdive/README.md PROCESS.md CHECKS.md NOTES.md toolbox/(empty .gitkeep)
nhl/__init__.py
nhl/settings.py                   paths, URLs, season helpers
nhl/teams.py                      team-code mapping
nhl/checks.py                     block/warn data checks
nhl/ingest/__init__.py
nhl/ingest/moneypuck.py           download + load MoneyPuck team and goalie games
nhl/ingest/nhl_api.py             schedule + final results from api-web.nhle.com
scripts/update_data.py            the daily data run (download → check → write → report)
scripts/drive_sync.sh             pull/push NHL_Data with rclone
scripts/playbook_sync.sh          copy committed playbook to Drive with VERSION.txt
.github/workflows/daily-data.yml  4:27 a.m. CT data run
.github/workflows/playbook.yml    playbook → Drive on push
tests/fixtures/                   tiny sample files
tests/test_*.py
```

---

### Task 1: Repo skeleton, session guide, decisions log, playbook skeleton

**Files:**
- Create: `CLAUDE.md`, `README.md`, `requirements.txt`, `pytest.ini`, `.gitignore`, `docs/decisions_log.md`,
  `playbooks/deepdive/{README,PROCESS,CHECKS,NOTES}.md`, `playbooks/deepdive/toolbox/.gitkeep`,
  `nhl/__init__.py`, `nhl/settings.py`
- Test: `tests/test_settings.py`, `tests/test_playbook.py`

**Interfaces:**
- Produces: `nhl.settings.DATA_DIR: Path` (env `NHL_DATA_DIR`, default `<repo>/data`), `RAW_DIR = DATA_DIR/"raw"`,
  `WORK_DIR = DATA_DIR/"work"`, `REPORT_DIR = DATA_DIR/"reports"`; `season_label(start_year: int) -> str`;
  `season_of(d: date) -> int` (season start year: Sep–Dec → same year, Jan–Aug → year − 1);
  URL constants `MP_TEAM_GAMES_URL`, `MP_GOALIE_GAMES_URL(season: int | str) -> str`, `NHL_API_BASE`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_settings.py
from datetime import date
from nhl.settings import season_label, season_of, MP_GOALIE_GAMES_URL
def test_season_label(): assert season_label(2026) == "2026-27"
def test_season_of():
    assert season_of(date(2026, 12, 4)) == 2026
    assert season_of(date(2027, 3, 1)) == 2026
def test_goalie_url():
    assert MP_GOALIE_GAMES_URL("2008_to_2024").endswith("seasonPlayersSummary/goalies/2008_to_2024.zip")

# tests/test_playbook.py
from pathlib import Path
PB = Path(__file__).parents[1] / "playbooks/deepdive"
def test_playbook_files_exist():
    for f in ["README.md", "PROCESS.md", "CHECKS.md", "NOTES.md"]: assert (PB / f).is_file()
def test_ground_rule_written():
    assert "never" in (PB / "PROCESS.md").read_text().lower() and "model input" in (PB / "PROCESS.md").read_text().lower()
```

- [ ] **Step 2: Run `pytest -q` — expect FAIL (no module `nhl`).**

- [ ] **Step 3: Write `nhl/settings.py` and the docs.**
  URLs (copy exactly): `MP_TEAM_GAMES_URL = "https://moneypuck.com/moneypuck/playerData/careers/gameByGame/all_teams.csv"`;
  goalies `f"https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary/goalies/{season}.zip"`;
  `NHL_API_BASE = "https://api-web.nhle.com/v1"`.
  - `CLAUDE.md`: same sections as `nba-model/CLAUDE.md` (who Ryne is / environment / where things live /
    conventions / how to work), with this repo's facts: Global Constraints above, Drive `NHL_Data/` layout
    (`raw/`, `work/`, `reports/`, `playbook/`), "playbook wins over any other doc, chat or memory".
  - `docs/decisions_log.md`: format "date - decision; options; why; how to undo". D1-D14 from the spec, all dated
    2026-12-04: D1 start from scratch (old notebooks abandoned); D2 repo + Claude Code + scheduled runs; D3 Approach A;
    D4 lines never model inputs (approach C rejected by Ryne); D5 goals: beat the market + bet before it moves, CLV main
    scorecard; D6 early-morning game-day betting, shifts later if goalie/lineup projections prove unreliable; D7
    buybacks allowed, logged as linked bets; D8 starting goalie required input; D9 block/warn data checks; D10 flat 1
    unit; D11 moneyline live first, puck line/totals shadow; D12 several books, CLV at the book bet; D13 playbook = single
    source of truth; D14 Drive `NHL_Data/`, fresh MoneyPuck download, season label = start year. Mark Claude's calls as
    such (D9-D12, D14 times/details).
  - `playbooks/deepdive/README.md`: copy the layer table and loop from `nba-model/playbooks/deepdive/README.md`,
    NHL names.
  - `PROCESS.md`: sections 1 Purpose, 2 Ground rules (D4 verbatim: "Betting lines are never model inputs…"), 3 Daily
    timeline (spec section 5), 4 Goalies and lineups (D6-D8), 5 Plays and stakes (D10-D12), 6-9 Inputs / Steps /
    Definition of done / Edge cases each marked "Not built yet (phase N)".
  - `CHECKS.md`: the block/warn list from spec section 5, with "built in phase 1" marks for the data checks of Task 3.
  - `NOTES.md`: open items = phases 2-6, goalie-source choice, empty-net rates, historical-odds backtest (credits).
  - `requirements.txt`: `pandas pyarrow requests pytest`. `.gitignore`: `data/ __pycache__/ .pytest_cache/`.
  - `README.md`: two lines + "Data: MoneyPuck.com (credited) and the NHL public API."

- [ ] **Step 4: Run `pytest -q` — expect 5 passed.**

- [ ] **Step 5: Commit** `git add -A && git commit -m "Repo skeleton: session guide, decisions D1-D14, playbook skeleton, settings"`

---

### Task 2: Team codes

**Files:** Create `nhl/teams.py`; Test `tests/test_teams.py`

**Interfaces:**
- Produces: `TEAM_CODES: frozenset[str]` (32 current NHL API codes); `to_nhl_code(code: str) -> str` raising
  `UnknownTeam(ValueError)` for anything unmapped; `normalize_column(s: pd.Series) -> pd.Series`.

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from nhl.teams import to_nhl_code, UnknownTeam, TEAM_CODES
@pytest.mark.parametrize("src,want", [("T.B","TBL"),("N.J","NJD"),("L.A","LAK"),("S.J","SJS"),
    ("TBL","TBL"),("ARI","UTA"),("PHX","UTA"),("ATL","WPG"),("UTA","UTA")])
def test_maps(src, want): assert to_nhl_code(src) == want
def test_unknown_raises():
    with pytest.raises(UnknownTeam): to_nhl_code("XYZ")
def test_32_teams(): assert len(TEAM_CODES) == 32
```

- [ ] **Step 2: Run `pytest tests/test_teams.py -q` — expect FAIL.**
- [ ] **Step 3: Implement.** Alias dict for MoneyPuck dotted codes and relocations (`ARI`/`PHX`→`UTA`, `ATL`→`WPG`);
  identity for the 32 codes. Franchise history maps to the current franchise (ratings follow the franchise).
- [ ] **Step 4: Run tests — expect PASS.**
- [ ] **Step 5: Commit** `"Team code mapping; unknown codes raise instead of being dropped"`

---

### Task 3: Data checks

**Files:** Create `nhl/checks.py`; Test `tests/test_checks.py`

**Interfaces:**
- Produces: `@dataclass Check(name: str, level: Literal["BLOCK","WARN","PASS"], detail: str)`;
  `min_rows(df, n, name) -> Check`; `no_date_gaps(dates: pd.Series, name, max_gap_days=10, season_breaks=True) -> Check`
  (gaps across the summer break and the Feb Olympic/4-Nations break ignored when `season_breaks`; the threshold is 10
  days in-season); `teams_present(codes: pd.Series, name, season: int) -> Check` (all 32 must appear for a
  season ≥ 2021, else BLOCK); `not_shrunk(path: Path, last_good_bytes: int | None, name, tolerance=0.98) -> Check`;
  `two_rows_per_game(df, name) -> Check`; `summarize(checks: list[Check]) -> tuple[bool, str]` → (any_block,
  markdown table).

- [ ] **Step 1: Write the failing tests** — one per check, each asserting BLOCK on the bad case and PASS on the good
  case, e.g.

```python
def test_not_shrunk_blocks_truncated(tmp_path):
    p = tmp_path/"f.csv"; p.write_bytes(b"x"*900)
    assert not_shrunk(p, 1000, "teams").level == "BLOCK"
    assert not_shrunk(p, 910, "teams").level == "PASS"
    assert not_shrunk(p, None, "teams").level == "PASS"   # first run: nothing to compare
def test_two_rows_per_game():
    df = pd.DataFrame({"game_id":[1,1,2]}); assert two_rows_per_game(df,"tg").level == "BLOCK"
def test_summary_flags_block():
    blocked, md = summarize([Check("a","PASS",""), Check("b","BLOCK","short")])
    assert blocked and "BLOCK" in md
```
  plus `min_rows`, `no_date_gaps` (15-day in-season gap → BLOCK; July gap → PASS), `teams_present` (31 teams → BLOCK).

- [ ] **Step 2: Run — expect FAIL.**  - [ ] **Step 3: Implement.**  - [ ] **Step 4: Run — expect PASS.**
- [ ] **Step 5: Commit** `"Block/warn data checks"`

---

### Task 4: MoneyPuck ingest

**Files:** Create `nhl/ingest/__init__.py`, `nhl/ingest/moneypuck.py`, `tests/fixtures/all_teams_sample.csv`,
`tests/fixtures/goalies_sample.csv`; Test `tests/test_moneypuck.py`

**Interfaces:**
- Consumes: `settings` URLs, `teams.normalize_column`, `checks.Check`.
- Produces: `download(url: str, dest: Path, timeout=300) -> Path` (writes to `dest.with_suffix(".part")`, renames
  only after a complete read; raises on HTTP error or if `Content-Length` disagrees with bytes written);
  `TEAM_REQUIRED: tuple[str, ...]`; `load_team_games(path: Path) -> pd.DataFrame` → one row per team per game,
  columns `game_id, season, game_date (date), team, opponent, is_home (bool), goals_for, goals_against, xg_for,
  xg_against, sva_xg_for, sva_xg_against, ice_time_s, playoff (bool)`, situation `all` only;
  `load_goalie_games(path: Path) -> pd.DataFrame` → `game_id, season, game_date, team, goalie_id, goalie_name,
  ice_time_s, xg_against, goals_against` (situation `all`).

- [ ] **Step 1: Confirm the real column names.** The plan assumes MoneyPuck columns `gameId, season, gameDate
  (YYYYMMDD), playerTeam, opposingTeam, home_or_away (HOME/AWAY), situation, goalsFor, goalsAgainst, xGoalsFor,
  xGoalsAgainst, scoreVenueAdjustedxGoalsFor, scoreVenueAdjustedxGoalsAgainst, iceTime, playoffGame` (team file) and
  `playerId, name, gameId, season, gameDate, playerTeam, situation, icetime, xGoals, goals` (goalie file). Check them
  against MoneyPuck's data dictionary (`https://peter-tanner.com/moneypuck/downloads/MoneyPuckDataDictionaryForPlayers.csv`,
  via WebFetch) and fix `TEAM_REQUIRED` / the fixtures before writing tests. The first Actions run (Task 7) also prints
  the real header; if it differs, `load_team_games` must BLOCK with the missing names (test below), then fix here.
- [ ] **Step 2: Write fixtures** (3 games × 2 teams × situations `all` and `5on5`, one MoneyPuck dotted code `T.B`)
  **and failing tests:** `test_keeps_all_situation_only` (6 rows), `test_codes_normalized` (`TBL` present, `T.B`
  absent), `test_home_flag`, `test_missing_column_raises` (drop `xGoalsFor` → `ValueError` naming it),
  `test_download_keeps_old_file_on_short_read` (monkeypatch `requests.get` to return fewer bytes than
  `Content-Length`; assert raises and the existing `dest` is unchanged).
- [ ] **Step 3: Run — expect FAIL.**  - [ ] **Step 4: Implement.**  - [ ] **Step 5: Run — expect PASS.**
- [ ] **Step 6: Commit** `"MoneyPuck ingest: safe download, team and goalie game tables"`

---

### Task 5: NHL API ingest

**Files:** Create `nhl/ingest/nhl_api.py`, `tests/fixtures/schedule_2026-12-04.json`,
`tests/fixtures/score_2026-12-03.json`; Test `tests/test_nhl_api.py`

**Interfaces:**
- Produces: `fetch_json(path: str, get=requests.get) -> dict` (GET `NHL_API_BASE + path`, 3 retries, timeout 30);
  `parse_schedule(js: dict) -> pd.DataFrame` → `game_id, game_date (date, from gameWeek[].date), start_utc
  (Timestamp UTC), home, away, game_type (2 = regular, 3 = playoff), schedule_state` — keeps game types 2 and 3,
  drops `schedule_state` in `{"PPD","CNCL"}`; `parse_scores(js: dict) -> pd.DataFrame` → `game_id, game_date, home,
  away, home_goals, away_goals, last_period ("REG"|"OT"|"SO")` for `gameState` in `{"FINAL","OFF"}` only.

- [ ] **Step 1: Write fixtures** from the community docs' response shape (`gameWeek[].games[]` with `id`,
  `startTimeUTC`, `gameType`, `gameScheduleState`, `homeTeam.abbrev`, `awayTeam.abbrev`; score: `games[]` with
  `gameState`, `homeTeam.score`, `awayTeam.score`, `gameOutcome.lastPeriodType`). Include: one `PPD` game, one
  preseason game (type 1), one game starting 2026-12-05T03:00Z listed under date 2026-12-04, one SO final.
  Note in the fixture folder's README that the first Actions run saves real responses to `data/raw/nhl_api/` and the
  fixtures must be replaced with trimmed real ones if the shape differs.
- [ ] **Step 2: Failing tests:** `test_drops_postponed`, `test_drops_preseason`, `test_late_game_keeps_local_date`
  (game_date == 2026-12-04), `test_shootout_flag`, `test_codes_are_nhl_codes` (all in `TEAM_CODES`).
- [ ] **Step 3: Run — FAIL.**  - [ ] **Step 4: Implement.**  - [ ] **Step 5: Run — PASS.**
- [ ] **Step 6: Commit** `"NHL API ingest: schedule and final results"`

---

### Task 6: The daily data run

**Files:** Create `scripts/update_data.py`; Test `tests/test_update_data.py`

**Interfaces:**
- Consumes: Tasks 3-5.
- Produces: `run(day: date, backfill: bool = False, get=requests.get) -> int` (exit code) and the CLI
  `python scripts/update_data.py [--date YYYY-MM-DD] [--backfill]`. Writes (only when no BLOCK):
  `WORK_DIR/team_games.parquet`, `WORK_DIR/goalie_games.parquet`, `WORK_DIR/results.parquet` (appended, deduped on
  `game_id`), `WORK_DIR/schedule_today.parquet`; always writes `REPORT_DIR/data_<date>.md` (check table, row counts,
  newest game date per source) and `RAW_DIR/sizes.json` (last good byte size per file, updated only on success).
  Steps: download team file + current-season goalie zip (`--backfill` also `2008_to_2024` and every season zip
  2025 → current) → `not_shrunk` → load → `min_rows` (team games ≥ 2 × 700 per completed season — the 2012-13 lockout season had 720 games, 2020-21 had 868), `two_rows_per_game`,
  `teams_present` (current season), `no_date_gaps` → fetch yesterday's scores and today's schedule → **Warn** if a
  game final in the NHL API yesterday is missing from MoneyPuck → **Block** if a team on today's schedule has no
  team-game rows this season.

- [ ] **Step 1: Failing tests** (all downloads monkeypatched to read `tests/fixtures/`, `NHL_DATA_DIR` = `tmp_path`):
  `test_clean_run_writes_outputs` (exit 0, four parquet files + report);
  `test_truncated_file_blocks_and_keeps_old_outputs` (seed `sizes.json` larger than fixture → exit 1, existing
  `team_games.parquet` byte-identical, report contains "BLOCK");
  `test_moneypuck_lag_is_warning` (score fixture has a final game absent from team fixture → exit 0, report "WARN");
  `test_team_without_games_blocks`.
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Implement.**  - [ ] **Step 4: Run full suite `pytest -q` — PASS.**
- [ ] **Step 5: Commit** `"Daily data run: download, check, write, report"`

---

### Task 7: Drive sync and scheduled jobs

**Files:** Create `scripts/drive_sync.sh`, `scripts/playbook_sync.sh`, `.github/workflows/daily-data.yml`,
`.github/workflows/playbook.yml`; Modify `CLAUDE.md` (setup section), `playbooks/deepdive/NOTES.md` (log the first
run); Test `tests/test_workflows.py`

**Interfaces:**
- Consumes: `scripts/update_data.py`.
- Produces: `drive_sync.sh pull|push` (`rclone copy gdrive: ↔ $NHL_DATA_DIR`, push only `work/ reports/ raw/sizes.json
  raw/nhl_api/`; never deletes on Drive); `playbook_sync.sh` (copy of `nba-model/scripts/playbook_sync.sh` with
  `gdrive:playbook`, refuses uncommitted playbook edits).
  - `daily-data.yml`: `cron: "27 10 * * *"` (4:27 a.m. CST; 5:27 a.m. during daylight time — note it in CLAUDE.md)
    + `workflow_dispatch` with a `backfill` boolean input; steps: checkout → Python 3.12 → `pip install -r
    requirements.txt` → install rclone v1.68.2 from GitHub releases (same step as cbb-model) → `drive_sync.sh pull` →
    `update_data.py` (job fails on exit 1) → `drive_sync.sh push` (`if: always()`, so a BLOCK report still reaches
    Drive). Secrets: `RCLONE_CONFIG_GDRIVE_TYPE/SCOPE/TOKEN/CLIENT_ID/CLIENT_SECRET` and
    `RCLONE_CONFIG_GDRIVE_ROOT_FOLDER_ID` = the `NHL_Data` folder id. Concurrency group `nhl-data`.
  - `playbook.yml`: on push to `main` touching `playbooks/deepdive/**` + `workflow_dispatch`; runs
    `playbook_sync.sh`.

- [ ] **Step 1: Failing test** `test_workflows_parse`: `yaml.safe_load` both files; assert the cron string is
  `"27 10 * * *"` and that `push` runs with `if: always()`. (Add `pyyaml` to requirements.)
- [ ] **Step 2: Run — FAIL.**  - [ ] **Step 3: Write the scripts and workflows.**  - [ ] **Step 4: Run — PASS.**
- [ ] **Step 5: Commit and push the branch.**
- [ ] **Step 6: Hand-off for Ryne (cannot be done from the session):** create Drive folder `NHL_Data`; add the six
  secrets to the repo (same values as cbb-model's, root folder id = the new folder); merge the branch; run
  *Actions → daily-data → Run workflow* with `backfill` ticked.
- [ ] **Step 7: Verify the first real run:** read `NHL_Data/reports/data_<date>.md` from Drive. Expected: no BLOCK;
  team games cover 2008 → yesterday; 32 teams this season. If the real MoneyPuck or NHL API shape differed from the
  fixtures, fix Task 4/5 with trimmed real fixtures and log it in `NOTES.md`.

---

## Done when

All tests pass from a clean checkout; the first scheduled run writes a report with no BLOCK; the playbook on Drive has
a `VERSION.txt` matching `main`; `NOTES.md` lists phase 2 (ratings + simulator) as the next item.
