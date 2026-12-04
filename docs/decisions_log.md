# Decisions log

Every decision, numbered. Format: date - decision; options; why; how to undo.
Decisions marked "(Claude's call, not yet confirmed by Ryne)" were proposed by Claude; Ryne can overrule any of them.
Origin: `docs/superpowers/specs/2026-12-04-nhl-model-design.md`.

**D1. 2026-12-04 - Start from scratch; the old Oct 2026 notebooks (NHL_01 ... NHL_06) are abandoned.**
- Options: (a) fix the old notebooks; (b) start a new repo.
- Why (b): the old attempt stalled on running notebooks by hand and on a data gap that was never pinned down. Only the
  MoneyPuck history already in Drive and the 6 PM closing-line snapshot script carry over.
- Undo: the old notebooks are untouched in Drive.

**D2. 2026-12-04 - A GitHub repo worked in Claude Code sessions, with scheduled runs.**
- Options: (a) Colab notebooks run by hand; (b) repo + Claude Code + scheduled runs.
- Why (b): fixes the workflow problem. Scheduled data jobs run in GitHub Actions (the Claude Code container can only
  reach GitHub and package registries) and sync with Drive via rclone, as in `cbb-model`. The Actions part is
  Claude's call, not yet confirmed by Ryne.
- Undo: move the code back into notebooks.

**D3. 2026-12-04 - Approach A: team scoring rates from expected goals, then simulate the game thousands of times.**
- Options: (A) attack/defense ratings from expected goals, simulate incl. overtime, shootout and empty-net goals;
  (B) machine learning on game features; (C) start from the market line.
- Why A: interpretable, one engine prices moneyline, puck line and total. B overfits easily (~1,300 games a season)
  and is a black box.
- Undo: build B or C as a separate model version with its own study.

**D4. 2026-12-04 - Betting lines are never model inputs (approach C rejected by Ryne).**
- Options: (a) lines only for comparison and logging; (c) start from the market line and adjust.
- Why (a): a model anchored to the market cannot beat it, and (c) also needs scarce historical odds.
- Undo: only Ryne can reverse this.

**D5. 2026-12-04 - Goals: beat the market, and bet before the market moves. Closing-line value (CLV) is the main scorecard.**
- Options: judge by profit only; judge mainly by CLV.
- Why CLV: it shows skill over a much smaller sample than profit does.
- Undo: change the success measures in the playbook.

**D6. 2026-12-04 - Bet early morning on game day, at or near the opening lines; shift later if goalie/lineup projections prove unreliable.**
- Options: bet early; bet after lineups are confirmed.
- Why: early lines are where the edge is largest. The projection reliability is tracked (`goalie_log`), so the shift is
  data-driven, not by hand.
- Undo: move the card time later in the playbook.

**D7. 2026-12-04 - A few buybacks when a lineup changes dramatically are acceptable; each is logged as its own bet, linked to the original, with the reason.**
- Options: never buy back; allow it, logged.
- Why: lineup news can arrive after the morning bet; logging it as a linked bet keeps the record honest.
- Undo: remove the buyback rule from `PROCESS.md`.

**D8. 2026-12-04 - The starting goalie is a required input.**
- Options: ignore the goalie; use the team's average goalie; make tonight's starter required.
- Why: goalie quality swings a game more than any other single player. Each morning the projected starter and how
  sure the source is (confirmed / likely / unknown) are recorded.
- Undo: drop the goalie adjustment in the model.

**D9. 2026-12-04 - Data checks are Block or Warn (Claude's call, not yet confirmed by Ryne).**
- Options: warn on everything; block on everything; two levels.
- Why two levels: a short or gapped data pull must stop the card; a missing goalie should only flag it. Mirrors
  `cbb-model`. The list is in `playbooks/deepdive/CHECKS.md`.
- Undo: change the Block/Warn marks in `CHECKS.md`.

**D10. 2026-12-04 - Staking is a flat 1 unit per play (Claude's call, not yet confirmed by Ryne).**
- Options: flat; size by edge.
- Why: same as CBB, until a study shows bigger edges win more often.
- Undo: change section 5 of `PROCESS.md`.

**D11. 2026-12-04 - The engine prices moneyline, puck line and total from day one; moneyline goes live first, puck line and totals are shadow-tracked (Claude's call, not yet confirmed by Ryne).**
- Options: moneyline only; all three live; all three priced, one live.
- Why: the overtime and empty-net handling must be shown calibrated before real money goes on puck lines and totals.
- Undo: mark puck line / totals live in `PROCESS.md` once the backtest passes.

**D12. 2026-12-04 - Ryne bets at several books; the card compares the model's fair price with the best available line in the morning snapshot; CLV is measured against the close at the book bet (Claude's call, not yet confirmed by Ryne).**
- Options: one book; several books.
- Why: matches how Ryne bets (as in `nba-model` D19).
- Undo: pick one book in `PROCESS.md`.

**D13. 2026-12-04 - The playbook is the single source of truth.**
- Options: rules spread over chats, memory and docs; rules only in committed files.
- Why: the repo is the only memory, so no session depends on chat history. If the design doc and the playbook ever
  disagree, the playbook wins.
- Undo: not advised.

**D14. 2026-12-04 - New Drive folder `NHL_Data/`; MoneyPuck history downloaded fresh; season label = start year (all Claude's call, not yet confirmed by Ryne).**
- Options: reuse "Hockey Data"; new folder.
- Why: "Hockey Data" is left untouched. MoneyPuck's own files are the source (one all-seasons team file plus goalie
  zips). The season label (2026 = 2026-27) matches MoneyPuck's. The folder layout (`raw/`, `work/`, `reports/`,
  `playbook/`), the daily times (~4:30 AM data pull, ~5:30 AM goalies and odds, ~6:00 AM card, Central time) and the
  playbook copy to Drive `NHL_Data/playbook/` by a GitHub Action are also Claude's call.
- Undo: change the folder or times in `CLAUDE.md` and `PROCESS.md`.

**D15. 2026-12-04 - Date-gap rules for the data check (Claude's call, not yet confirmed by Ryne).**
- Options: one fixed gap limit; a limit with named exceptions.
- Why: a gap of more than 10 days between league game dates BLOCKs, because games are probably missing. Exceptions, so
  real breaks do not stop the run: a gap that starts Apr 15 - Oct 15 and ends by Oct 20 (summer); a Feb 1 - Mar 1 gap of
  21 days or less (Olympic / 4 Nations break); and three known pauses, 2020-03-12 to 2020-08-01 (COVID), 2012-06-12 to
  2013-01-19 (lockout) and 2020-09-28 to 2021-01-13 (delayed 2020-21 start). Built in `nhl/checks.py`.
- Undo: change `_gap_is_normal` and `KNOWN_PAUSES` in `nhl/checks.py`, and `CHECKS.md`.

**D16. 2026-12-04 - Downloads are staged and only replace the old files after every check passes (Claude's call, not yet confirmed by Ryne).**
- Options: overwrite files as they download; stage first.
- Why: a cut-short download must never destroy the last good copy. Downloads land in `raw/incoming`; they replace the
  old files only if every check passes. Any error counts as a BLOCK and nothing is replaced. The clean tables are
  written first and `sizes.json` last; if saving fails part-way, the report says "BLOCKED while saving: some files may
  be partly updated". Built in `scripts/update_data.py`.
- Undo: change `check_and_load` / `promote` in `scripts/update_data.py`.

**D17. 2026-12-04 - Opening-of-season exceptions go by the calendar, not by what the data looks like (Claude's call, not yet confirmed by Ryne).**
- Options: treat "no games this season in the file" as opening day; use the date.
- Why: judging by the data lets a December file that lost the whole current season pass. So: an empty current season is
  only a WARN before Oct 20 of that season; from Oct 20 it BLOCKs. A missing team is only a WARN for the first 14 days
  after the season's first game in the data. Also BLOCK if: a row's season label does not match its game date; any
  season from 2008-09 up to last season has no games; the goalie history lacks any season the team games have; a game
  does not have exactly one home row. Before Oct 20, a 404 on the new season's goalie zip is a WARN (MoneyPuck has not
  published it yet); any other download error BLOCKs. A first run with no earlier file size is a WARN, not a PASS.
  Built in `scripts/update_data.py` and `nhl/checks.py`.
- Undo: change `opening_window`, `this_season_teams_check` and the other `*_check` helpers in `scripts/update_data.py`,
  and `CHECKS.md`.

**D18. 2026-12-04 - MoneyPuck stays the only shot-quality source; our own play-by-play metrics come later (Ryne).**
- Options: (a) MoneyPuck only; (b) add a second source now as a backup (Natural Stat Trick, Evolving-Hockey, or our own
  numbers from NHL play-by-play); (c) MoneyPuck now, our own play-by-play metrics later.
- Why (c): no backup is needed at this time. Ryne wants to publish our own metrics built from NHL API play-by-play
  eventually (`NOTES.md` item 11).
- Undo: change this entry and `NOTES.md` item 11.

**D19. 2026-12-04 - Home/away for games MoneyPuck mislabels comes from the NHL schedule (Ryne approved the fix).**
- Found on the first real run: in 115 games, neither team is marked home in MoneyPuck's team file. All are Phoenix
  Coyotes home games (now Utah) in 2011-12 (50, incl. playoffs), 2012-13 (24) and 2013-14 (41). The NHL's own data
  confirms Phoenix hosted, e.g. game 2011020055 (WPG at PHX, 2011-10-15).
- Options: (a) drop those games; (b) guess the home team from MoneyPuck alone; (c) look up the home team in the NHL
  schedule (`/score/<date>`) for exactly the games that do not have one home row.
- Why (c): it uses the official record and keeps every game. Each game is looked up once and saved in
  `raw/home_fixes.json` (kept on Drive). Newly repaired games are a WARN; games already repaired by an earlier
  lookup (the known 115) are a PASS, so only new problems show as warnings (Ryne, 2026-12-04). More than 300 such games means
  MoneyPuck changed its format, so no repair is tried and the run BLOCKs; a game the NHL schedule cannot confirm also
  BLOCKs.
- Built in `scripts/update_data.py` (`repair_home_flags`), `scripts/drive_sync.sh`.
- Undo: remove `repair_home_flags` from `check_and_load`; the one-home-row check then BLOCKs those games again.

## Phase 2 design (2026-12-04, decided by Ryne in a question-by-question review)

**D20. Phase 2 = the engine plus a prediction for every past regular-season game.** Each prediction uses only data
from before that game ("walk-forward"). Phase 3 grades those predictions. Undo: change the Phase 2 plan.

**D21. Seasons.** 2008-09 to 2014-15 are rating history only (warm-up). Tune on 2015-16 to 2022-23 (3-on-3 overtime
began in 2015-16, so earlier seasons would teach the simulator the wrong overtime). Check on 2023-24 and 2024-25.
**2025-26 is locked** and scored once, at the end of Phase 3.

**D22. Team ratings blend shot quality with actual goals.** MoneyPuck's score- and venue-adjusted expected goals plus
actual goals; the tuning seasons choose the mix. Splitting even strength from special teams waits until it shows a
clear gain on the tuning seasons.

**D23. Older games fade smoothly.** The fade speed, how much of last season carries over, and how strongly early-season
ratings are pulled toward league average are all chosen by the tuning seasons.

**D24. The history run uses the goalie who actually started.** Live, the projected starter is used; Phase 4 measures
the cost of a wrong projection.

**D25. Adjustments: home ice, back-to-backs and travel.** Travel = straight-line miles from the last game's arena plus
a flag for crossing two or more time zones. Neutral-site games count the miles but get no home-ice boost. Each
adjustment stays only if it improves the tuning-season results.

**D26. The simulator plays each game minute by minute.** The trailing team pushes harder; late in close games the
trailing team may pull its goalie (goals at both ends become likelier); 3-on-3 overtime, then a shootout.

**D27. Outputs per game:** each team's expected goals, the full spread of final scores, win chances and puck line
(+/-1.5) chances. Totals are priced against the book's actual line at card time, from the stored score spread.

**D28. How "better" is judged while tuning (fixed before any numbers are seen).** Ratings: how well win chances match
results (a 60% call should win about 60% of the time). Simulator: whether its spread of total goals and its share of
games reaching overtime match real games across many games. Average goal error is not used (one blowout skews it).

**D29. Empty-net and late-game rates come from MoneyPuck's shot-by-shot files, 2015-16 onward**, downloaded once per
season by a GitHub job and kept on Drive.

**D30. All Phase 2 work runs in GitHub jobs** (no Drive access from code sessions). A hand-started "study" job runs one
named script and saves its report and small result tables to Drive only; nothing is committed automatically.

**D31. Daily predictions of today's games wait for Phase 4** (the goalie feed); no shadow predictions with guessed
goalies.

**D32. Playoffs are left out entirely.** Playoff games do not feed the ratings, tuning or checking, and last season's
carry-over uses regular-season games only. Playoff data stays saved for a separate playoff engine, designed later.

**D33. The old "Hockey Data" Drive folder is not used.** Its MoneyPuck goalie file duplicates what the daily job
downloads; its odds cover only ~100 games of 2026-27; its model outputs belong to the abandoned notebooks.
