# NHL deep-dive playbook

This folder is the daily NHL card written down: the rules, the reusable templates, and the checks. It follows the AI
Delegation Loop playbook model (https://bradshaw.cloud/strategy/ai-delegation-loop/), the same way `nba-model` and
`cbb-model` do (`playbooks/deepdive/`). The chat closes, the folder keeps the lessons.

| File | Layer | What it holds |
|---|---|---|
| `PROCESS.md` | Process | Purpose, inputs, steps, play rules, goalie rule, stakes, definition of done, edge cases. **The one source of truth.** |
| `toolbox/` | Toolbox | Templates the daily card fills in (card, bet log, news rows) and the claude.ai project instructions. Empty until phase 5. |
| `CHECKS.md` | Proof | The checks a run or card must pass before it counts, and how to read the report. |
| `NOTES.md` | Loop | Open items and the lesson log: what went wrong, which layer failed, what changed here. |

Where the decisions behind these rules came from: `docs/decisions_log.md` (D1-D14, Dec 4, 2026).

## The loop

Run the card → it fails somewhere → decide which layer failed → fix that file here → note it in `NOTES.md` →
re-run from scratch. Don't leave the lesson in the chat.

| What failed | Layer | Where the fix goes |
|---|---|---|
| A step was missing or a rule was unclear | Process | `PROCESS.md` |
| A template or reference was stale or rebuilt by hand | Toolbox | `toolbox/` |
| A mistake got through that no check caught | Proof | `CHECKS.md` and `scripts/check_card.py` (+ a test) |
| The model itself is missing something measurable | Model | A version branch with its own study, never a hand fix on the card |

The test of whether this is working: **each run needs less of Ryne than the last one.**

## Where the chat reads it

Scheduled sessions read this folder from `main`. The claude.ai NHL Betting project reads the Drive copy
`NHL_Data/playbook/` (with a `VERSION.txt` naming the commit); that sync is built in a later phase. A fix only reaches
either once it is committed here.
