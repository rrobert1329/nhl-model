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

- Betting lines are **never** model inputs. Lines are only for comparison and logging. (No odds code in phase 1.)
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

## Where things live

| What | Where |
|---|---|
| Design (origin only, not a living file) | `docs/superpowers/specs/2026-12-04-nhl-model-design.md` |
| Decisions D1-D14 and later | `docs/decisions_log.md` |
| The playbook: the one source of truth for the daily card | `playbooks/deepdive/` (`PROCESS.md`, `CHECKS.md`, `NOTES.md`, `toolbox/`) |
| Code | `nhl/` (`settings.py` = paths, season naming, data-source addresses) |
| Tests | `tests/` |
| Data (never in git) | Drive `NHL_Data/`: `raw/` (downloads as received), `work/` (cleaned tables), `reports/` (check reports), `playbook/` (copy of the playbook, with `VERSION.txt`) |

## How to work

- Work on a branch, commit per task with clear plain-English messages. Never merge to `main` unless Ryne asks.
- Write the test first, watch it fail, then write the code.
- If a pre-written rule turns out to be impossible to apply, do not quietly change it: write down why, and flag it.
- When something fails, find which playbook layer failed and fix it there (`playbooks/deepdive/README.md`).
