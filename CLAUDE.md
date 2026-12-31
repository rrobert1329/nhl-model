# nhl-model: guide for code sessions

NHL betting model for Ryne: predicts each game's final score, prices moneyline, puck line and total. This file is read
at the start of every Claude Code session in this repo. If anything here disagrees with another doc, a chat or
Claude's memory, **the playbook (`playbooks/deepdive/`) wins**.

## Who you are working for

- Ryne is a mechanical engineer, **not a programmer**. Explain code and results in plain English, beginner terms.
  Short sentences, no jargon without a one-line meaning. He wants to learn to read the code over time, so say *what a
  file or step does* in a sentence when you introduce it. Each module starts with a 2-3 line docstring.
- Every decision is **data-driven**. If a rule decides something, it is written down (and committed) **before** the
  numbers it judges are seen. Every decision goes in `docs/decisions_log.md`.
- Work only in the cloud (this environment, GitHub, Drive). Nothing that needs Ryne's own computer.

## Global constraints

- Betting lines were never model inputs until D61. Ryne then made the opening-line formula the live model; it uses past and current lines on
  purpose. The score model and the ratings (`nhl/engine/`) still never see a line.
- Data never goes in git: local data lives in `data/` (git-ignored); the real copy is Drive `NHL_Data/`.
- Seasons use MoneyPuck's label = the **start year** (2026 = 2026-27). `season_label(2026) == "2026-27"`.
- Team codes are the NHL API's 3-letter codes (`TBL`, `NJD`, `LAK`, `SJS`, `UTA`...); every source is mapped into them.
- Data checks: **Block** = exit code 1, no outputs replaced; **Warn** = run continues, warning written to the report.
- MoneyPuck: credited in the README; download only files listed on moneypuck.com/data.htm.

## Environment

- Install Python packages: `pip install -r requirements.txt` (add `--break-system-packages` if pip refuses).
- Run the tests: `pytest -q`.
- The Claude Code container can only reach GitHub and package registries. Scheduled data jobs run in GitHub Actions
  and sync with Drive via rclone (same pattern as `cbb-model`). If a host is refused, say so plainly; do not try
  another route around it.
- Data folder: `NHL_DATA_DIR` (default `<repo>/data`). Never commit it.

## Setup: scheduled jobs and Drive (hand-off checklist for Ryne, still open)

Two GitHub workflows live in `.github/workflows/`:

- **daily-data**: every morning it copies saved data from Drive, runs `scripts/update_data.py` (download, check, save,
  write the report), then copies the results and the report back to Drive. The copy back always runs, so a BLOCKED
  report still reaches Drive; the job then shows red. Time: 4:27 a.m. Central in winter, 5:27 a.m. during daylight time
  (it is fixed at 10:27 UTC).
- **playbook-sync**: when a change to `playbooks/deepdive/` lands on `main`, it copies the playbook to Drive
  `NHL_Data/playbook/` with a `VERSION.txt` saying which commit it is.

Both use rclone with a Drive remote named `gdrive:`. Seven repo secrets are needed (the six below, plus `ODDS_API_KEY` from The Odds API for the card) (Settings > Secrets and variables >
Actions; same values as `cbb-model`'s, except the folder id): `RCLONE_CONFIG_GDRIVE_TYPE`,
`RCLONE_CONFIG_GDRIVE_SCOPE`, `RCLONE_CONFIG_GDRIVE_TOKEN`, `RCLONE_CONFIG_GDRIVE_CLIENT_ID`,
`RCLONE_CONFIG_GDRIVE_CLIENT_SECRET`, and `RCLONE_CONFIG_GDRIVE_ROOT_FOLDER_ID` (the id of the new `NHL_Data` folder).

- **card**: started each morning by the Claude scheduled task "NHL morning card" (5:13 a.m. Central, right after it starts daily-data; GitHub's own schedule runs hours late, D44): runs `python -m scripts.card morning`, pushes the card and logs to Drive. Run by hand with a `date` to re-price after a goalie change.
- **close**: started by the Claude scheduled task "NHL closing-line snapshots" at 4:43, 6:43 and 8:43 p.m. Central: pulls only the odds log, runs `python -m scripts.card close`, saving an odds snapshot.
- **goalie-watch**: started by the Claude scheduled task "NHL goalie watch" every 30 minutes, 10:08 a.m. to 8:38 p.m. Central (D50): runs `python -m scripts.card recheck` (flags plays whose starting goalie changed since the morning, `cards/recheck_<date>.md`; logs each play's goalie at close). The task sends any `ALERT:` line in the job log to Ryne's phone through the Claude app. An alert needs our side's win chance to drop by 1 point or more (D63).

- **opener-log**: started by the morning card (GitHub's hourly schedule is a backup). Every 15 minutes it saves DraftKings' opening and current prices from ESPN's free feed to `work/opener_log.parquet` and, when a later game has a price for the first time, starts **card** in `open` mode (D62), until the next game day is fully priced. That run prices each game once and logs the paper bets: `cards/opening_<date>.md`, `work/opener_looks.parquet`. **No bets are added on game day.** At most 4 looks a day (`work/open_calls.txt`), 2 odds credits each.

- **cashout**: run by hand (or ask Claude): saves what the sportsbook paid on a bet cashed out after a goalie alert (D53), into the bet log and `work/nhl_cashouts.csv`.

Both use `ODDS_API_KEY` (repo secret) and share one concurrency group so they never write the logs together.

Checklist (needs Ryne; a code session cannot do it):
1. Create the Drive folder `NHL_Data`.
2. Add the seven secrets above to the repo.
3. Merge the branch to `main` when Ryne agrees.
4. Run it by hand the first time: Actions > daily-data > Run workflow, with **backfill** ticked.
5. Open `NHL_Data/reports/data_<date>.md` on Drive. Expect no BLOCK, team games from 2008 to yesterday, 32 teams this
   season. If the real data looked different from the test fixtures, fix the ingest code with trimmed real fixtures
   and log it in `playbooks/deepdive/NOTES.md`.

## Where things live

| What | Where |
|---|---|
| Design (origin only, not a living file) | `docs/superpowers/specs/2026-12-04-nhl-model-design.md` |
| Decisions D1-D14 and later | `docs/decisions_log.md` |
| The playbook: the one source of truth for the daily card | `playbooks/deepdive/` (`PROCESS.md`, `CHECKS.md`, `NOTES.md`, `toolbox/`) |
| Daily card | `scripts/card.py`; outputs on Drive: `cards/card_<date>.md`, `work/bet_log.parquet`, `work/goalie_log.parquet`, `work/odds_log.parquet`, `work/nhl_cashouts.csv` (cash-out record, D53), `raw/dailyfaceoff/<date>.html`; rules in D44; `model` in the bet log says which model made each pick (D55) |
| **Live model since D61: the opening-line formula**, moneylines and totals, paper | `nhl/card/opening.py`, frozen numbers `scripts/studies/edge_frozen.json`; Drive `work/totals_log.parquet` (totals bets), `work/line_history.parquet` and `work/skater_minutes.parquet` (saved downloads) |
| Code | `nhl/` (`settings.py` = paths, season naming, data-source addresses) |
| Score-first model (D54): set the card's win chance from D55 to D61; now one input of the formula, and what the goalie watch compares | `nhl/engine/scoretable.py` (one table of 60-minute scores prices every market), settings `nhl/params/score.json`, study `scripts/studies/score_model.py`, result `docs/score_model_report.md` |
| Tests | `tests/` |
| Data (never in git) | Drive `NHL_Data/`: `raw/` (downloads as received), `work/` (cleaned tables), `reports/` (check reports), `playbook/` (copy of the playbook, with `VERSION.txt`) |

## How to work

- Work on a branch, commit per task with clear plain-English messages. Never merge to `main` unless Ryne asks.
- Write the test first, watch it fail, then write the code.
- If a pre-written rule turns out to be impossible to apply, do not quietly change it: write down why, and flag it.
- When something fails, find which playbook layer failed and fix it there (`playbooks/deepdive/README.md`).
