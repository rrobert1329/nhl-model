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

**D34. 2026-12-04 - What the source probe confirmed (study probe_sources, run on GitHub).**
- MoneyPuck shot files (`shots_<season>.zip` -> `shots_<season>.csv`, 124 columns). Columns used: `game_id` (5 digits,
  e.g. 20001; full id = season x 1,000,000 + game_id, e.g. 2023020001), `season`, `isPlayoffGame`, `period`, `time`
  (seconds into the game), `homeTeamCode`, `awayTeamCode`, `teamCode` (shooting team), `isHomeTeam`, `event`, `goal`,
  `shotOnEmptyNet`, `homeEmptyNet`, `awayEmptyNet`, `homeTeamGoals` / `awayTeamGoals` (score before the shot),
  `goalieIdForShot`, `homeTeamWon`.
- NHL schedule games carry `neutralSite` (true for e.g. the 2019-11-08 Stockholm game), `venue.default` and
  `venueTimezone`; `/score/<date>` games carry `gameOutcome.lastPeriodType` (REG/OT/SO).
- Goalie gap: only 18 regular-season team-games (9 games, 2009-2025) have no goalie row: scattered single games, no
  pattern. Those games use a league-average goalie (no BLOCK, D33's warning covers them).
- Not yet confirmed: whether MoneyPuck's team goals include the shootout-deciding goal (no shootout that day). The
  game table therefore takes final results and REG/OT/SO from the NHL schedule (`fetch_results` study).
- Answered 2026-12-04 by the history-run review: MoneyPuck team goals EXCLUDE the shootout goal. In all 903 shootout
  games 2015-2024 MoneyPuck's total is exactly 1 below the NHL feed; REG and OT games match. So the ratings never
  count shootout goals.
- Suspended game 2019020876 (ANA-STL): MoneyPuck holds only its first 20 minutes (1-1); the NHL feed has the replayed
  final, 2-4. Harmless: a single game.

**D35. 2026-12-04 - How the ratings are built (Claude's call, Task 4; the tuning task picks the numbers).**
- **Per 60 minutes.** Each team-game is scaled by 3600 / its ice time. Why: overtime games would otherwise look like
  extra scoring. Undo: drop the scaling in `nhl/engine/ratings.py`.
- **Season prior = `prior_games` pseudo-games that fade like real games.** At a team's first game of a season it starts
  from carryover x last season's final rating + (1 - carryover) x league average, counted as `prior_games` games. Why:
  one simple rule; the pull shrinks as real games pile up (after a full season about 4% of the weight is still the
  prior). Undo: keep the prior at a fixed weight instead.
- **League average fades by a fixed 32 team-games per half-life step.** Why: simple, and the league average moves
  slowly. In the 30- and 31-team years it fades slightly slower (marked as a shortcut in the code). Undo: use the
  number of teams in each season.
- **The first day of the data gets no prediction (NaN).** Why: there is no league average before any game is played,
  and making one up would be a guess. Only the opening day of 2008-09 (warm-up) is affected. Undo: use a fixed
  starting league average.
- **Goalies do not reset between seasons.** Why: a goalie's saving skill is his own and follows him; the carry-over
  rule is for teams, whose rosters change. Undo: give goalies the team season-start rule.
- **Goalies counted once.** Tonight's starter is rated separately: goalie quality = goals he saved above expected per
  expected goal faced, shrunk toward average by `goalie_prior_xga` expected goals; it cuts the other team's expected
  goals by that share. So the team's defense uses the goals an average goalie would have allowed behind it (actual
  goals against + expected goals its goalies faced - goals they let in). Why: otherwise a hot goalie would count twice,
  once in the defense and once as the starter. An unknown starter counts as average; if more than 5% of the named
  starters cannot be found in the goalie data, the run stops (the ids do not match). Undo: use plain goals against.
- **Adjustments multiply expected goals.** A team with a condition (home ice unless neutral site, back-to-back,
  travel miles, time-zone jump) gets its own expected goals x exp(c) and its opponent's x exp(-c). Why: keeps
  expected goals positive and lets each adjustment be switched on or off by itself. Undo: change `_adjustment`.

**D36. 2026-12-04 - Shot-file goal check allows up to 3% of games to disagree (Claude's call, not yet confirmed by Ryne).**
- Real run on 2015-2024: between 0.53% and 1.57% of games had shot-file goals that differ from the team-game goals,
  almost always by one goal. The 1% limit failed 8 of 10 seasons on normal data.
- Why 3%: a cut-short or broken file would disagree for far more games than that, so 3% still catches it. The source simply
  misses about one goal in 1% of games.
- Rule kept from the earlier fix: a game agrees if the goals match with periods 1-4 or with all periods (MoneyPuck may or may
  not count the shootout-deciding goal).
- The report now lists, for every season (passing too), the number of disagreeing games and the 5 largest per-team
  differences, so one badly wrong game stays visible.
- Undo: set `max_bad` back to 0.01 in `nhl/ingest/shots.py` (`check_goal_counts`).

**D37. 2026-12-04 - How the game table is built (Claude's call, Task 3).**
- Rows: every regular-season game of 2008-2024 (never 2025+). 2015-2024 take final score, REG/OT/SO and the neutral
  flag from the NHL score feed (a 2015+ game missing there stops the build). 2008-2014 are warm-up only: no OT flag,
  no starters, never neutral.
- Starter = the goalie who faced the opponent's first non-empty-net shot (slim shots, 2015+).
- Travel = straight-line miles from the team's previous game venue (home team's city, or the neutral venue). Time-zone
  jump = UTC offsets on the two game dates differ by 2 hours or more. First game of a season: rest 7, no travel.
- City-level coordinates in `nhl/engine/arenas.py`; an unknown neutral venue name stops the build, and we add it.
- Undo: change the rules in `nhl/engine/games.py`.

**D38. 2026-12-04 - How the simulator works and how its late-game numbers are measured (Claude's call, Task 5; the
fitted numbers come from the fit_latergame study and are logged when it runs).**
- **Minute by minute.** Each simulated game is 60 one-minute steps. A team's normal rate is its expected goals / 60
  per minute; each minute its goals are a random Poisson count whose average is rate x multipliers (usually 0,
  sometimes 1, rarely 2), and the score and pulled-goalie state update after the minute. Why: fast enough to run
  thousands of copies of every game at once, and no goals are lost (an earlier one-goal-per-minute cap dropped about
  2.5% of regulation goals and about 10% of empty-net goals). Undo: smaller steps in `nhl/engine/simulate.py`.
- **Score effects** multiply the rate by the team's own lead (-3..+3, bigger leads count as 3). Measured as goals in
  each lead state (both goalies in) / goals the same team would score in that time at its own season rate, then
  scaled so the time-weighted average is exactly 1. Why: comparing a team with itself removes "good teams lead more
  and also score more"; the scaling keeps a team's expected goals equal to its average rate over a full game, before
  empty-net goals.
- **Pulled goalie.** In each of the last 5 minutes a team trailing by 1-3 has its goalie out with chance
  `pull_share[deficit][minutes_left]`, drawn fresh each minute (an approximation: a real pull lasts until a goal or
  the end). Measured as the share of that minute the trailing team's net was empty. While out, the trailing team's
  rate is x `en_goal_for_mult` and the leader's x `en_goal_against_mult`, each measured as goals while the net was
  empty / goals expected at the normal rate x score effect. Down 4 or more: no pull.
- **Time in each state** is not recorded; only shots and goals are. Each gap between two shots is split in half:
  the first half takes the empty-net state seen at the earlier shot, the second half the state at the later shot.
  The score is exact (it changes only at goals). Why: no guess about when in the gap a goalie left.
- **Overtime and shootout.** Tied after 60: up to 5 one-minute steps of 3-on-3 at rate x `ot_goal_rate`; the first
  goal wins (when both could score in a minute, the goal goes to each team in proportion to its rate). Measured as
  OT-winning goals per team-minute of overtime / the regulation rate with both goalies in. Still tied: home wins the
  shootout with chance `shootout_home_win` (share of 2015-2022 shootouts won by home), and the winner gets +1 goal,
  as the NHL records it, so no final score is a tie.
- **Empty-net offset (controller ruling).** The ratings are built from goals that already include empty-net goals,
  and the simulator adds its own. So the fit also measures `en_offset` = empty-net goals per team per game (2015-2022
  shots), and Task 7 subtracts it from each team's expected goals before simulating (`remove_en`, never below 0.5
  goals per 60). `simulate()` itself does not use it.
- **Tuning seasons only.** The fit refuses any row outside 2015-2022 (D21); the study never loads 2023+.
- Key name: the plan's `pull_rate` is called `pull_share` (it is a share of time, not a rate).
- Undo: change the rules in `nhl/engine/latergame.py` / `nhl/engine/simulate.py`.

**D39. 2026-12-04 - Late-game settings fitted from real shot data (study fit_latergame, run on GitHub; Claude's call within D26/D29).**
- Fitted on tuning seasons 2015-16 to 2022-23 (9,575 games); saved in `nhl/params/sim.json`.
- Score effects: a team trailing by 1-3 scores 3-8% faster than its own normal rate, a tied or leading team 0-4% slower
  (scaled so the average is exactly normal).
- Pulled goalie, trailing by 1: net empty about 19% of the minute with 3 minutes left, 66% with 2 left, 88% in the last
  minute. Trailing by 2: pulls start earlier (54% with 3 left). While the net is empty the trailing team scores 2.1x
  faster and the leading team 6.0x faster than normal.
- 3-on-3 overtime: goals come 2.3x as fast as in regulation. Home teams win 51.3% of shootouts.
- Empty-net offset: 0.150 empty-net goals per team per game, taken off each side before simulating (D38).
- Sanity: real games reaching overtime 22.6%; rough equal-teams simulation 20.7%.
- Undo: rerun the study and replace `nhl/params/sim.json`.

**D40. 2026-12-04 - Tuned rating settings (study tune_ratings on GitHub; approved by Ryne).**
- Chosen on tuning seasons 2015-16 to 2022-23 by log loss; saved in `nhl/params/ratings.json`.
- Older games fade by half every 33 games; a new season starts from 100% of last season's final rating, counted like
  50 games; team strength = 52% shot quality + 48% real goals; goalie record shrunk by 91 expected goals.
- Home ice x1.033 (away x0.968) and back-to-back x0.941: KEPT by the D25 rule. Travel and time-zone jumps: DROPPED
  (switching them off changed tuning log loss by under 0.00001). Their code stays, switched off.
- Log loss: baseline 0.690; tuning 0.6696 -> 0.6654; check seasons 2023-24/2024-25 0.6610 (scored once, after choosing).
- Undo: rerun the study and replace `nhl/params/ratings.json`.
- Back-to-back works on both sides (D35 rule): the tired team's scoring x0.941 and its opponent's scoring x1.063.
- These log losses come from the fast Poisson formula used while tuning. The history-run report's numbers come from
  the full simulator (tuning seasons 0.6655, check seasons 0.6610 at 10,000 simulations). Phase 3 quotes the history
  report.
- The check seasons were used once, by the D25 keep/drop rule, so they are not fully untouched. Phase 3 must say so.

**D41. 2026-12-04 - Simulator realism fix and its pass/fail bar (Ryne chose "fix before Phase 3"; bar is Claude's call, written before any new results).**
- Problem (Phase 2 final review): on the tuning seasons the simulator reached overtime in 20.1% of games vs 22.6% real,
  and had a late empty-net goal in 24.9% of games vs 27.4% real (same definition). Win chance was fine; overtime
  chance, puck line and totals near a tie were biased.
- Change: once the trailing team pulls its goalie, the goalie stays out until the score changes (then the team may
  pull again). The fitted `pull_share` (share of each late minute the net is empty) is turned into a per-minute chance
  of *starting* a pull: start = (share this minute - share last minute) / (1 - share last minute), never below 0.
- Pass bar, judged once on the tuning seasons 2015-16 to 2022-23 in the official history run: games reaching overtime
  within 1.5 points of real, games with a late empty-net goal (same definition) within 1.5 points of real, and average
  total goals (10+ counted as 10) within 0.10 of real. Check seasons are reported, not judged.
- If the bar is missed: no further tuning on these numbers; the gap is recorded and Phase 3 grades moneylines only,
  with puck lines and totals marked as known-biased (Ryne's fallback option).
- Undo: revert the simulator change; D39 settings are unchanged either way.
- **Outcome 2026-12-04: bar MISSED; fallback applied.** With pulls kept until the score changes (branch `sim-realism`,
  commit a038e87, not merged), the tuning seasons gave overtime 20.0% (real 22.6%, miss), late empty-net goal 22.7%
  (real 27.4%, miss, and worse than before), average total 5.81 (real 5.89, pass). Judged on a 1,000-simulation run on
  the real data; the gaps are far larger than run-to-run noise, so the 10,000-simulation run would not change the
  verdict and was not run (it would also overwrite the Phase 2 predictions on Drive).
- Why it got worse (reasoning, not tuning): the start-a-pull chance was built from "share of the minute the net is
  empty", which assumes no goal happens in the last 5 minutes; after a goal, a newly trailing team almost never
  re-pulls, so fewer empty nets. The overtime gap barely moved, so it has another cause.
- In effect now: the Phase 2 simulator (independent pull each minute) stays. Phase 3 grades moneylines (win chance);
  overtime chance, puck lines and totals are marked known-biased (overtime ~2.5 points low, late empty-net games ~2.5
  points low on the tuning seasons). A redesign is a separate future decision with its own bar written in advance,
  and must say that the 2015-2022 realism numbers have already been seen.

**D42. 2026-12-07 - Phase 3 pass/fail rules (agreed with Ryne in a grilling session; written and committed before
any 2025-26 or 2026-27 number is seen).**
- What is graded: the home-team win chance (moneyline) only (D41 fallback). Overtime chance, puck line, totals and
  exact scores are shown in the report, labelled "not graded, known biased".
- Baselines: (a) **home rate** - every game gets the same home-win chance, the home win rate of the tuning seasons
  2015-16 to 2022-23; (b) **frozen ratings** - the same engine and settings, but each season uses only games from
  earlier seasons, so team and goalie ratings never update during the season (home ice and back-to-back stay on).
  A starter the frozen tables have never seen counts as a league-average goalie. Both go through the same simulator.
- Rule 1, beats the baselines: on **2025-26 alone**, the model's log loss is lower than each baseline's, and a paired
  bootstrap (10,000 resamples of the games) has the model better in **at least 95%** of resamples, against each
  baseline separately.
- Rule 2, calibrated: on **2023-24, 2024-25 and 2025-26 pooled** (about 3,900 games), both luck-aware checks pass:
  slope - fit "won" on the log-odds of the predicted chance; the 95% interval of the slope must contain 1;
  level - z = (actual home wins - predicted home wins) / sqrt(sum of p(1-p)); |z| must be at most 1.96.
  The report also shows 5-point bins with each bin's gap and its luck band (Ryne's 2-point target is read from that
  chart, not judged: one season cannot measure 2 points, simulation showed a perfect model would fail a 2-point bin
  rule ~98% of the time).
- 2023-24 and 2024-25 log losses are reported next to 2025-26, labelled "seen once (D25)". 2026-27 to date is
  information only.
- The lock (D21) is lifted for exactly this: fetching 2025-26 and 2026-27 shots and results, and one official scoring
  run. Before it, a dry run on 2023-24/2024-25 only (never loads 2025+) proves the code end to end.
- If 2025-26 fails either rule: **one retune** is allowed. It may change any setting or adjustment, but values are
  re-picked on 2015-2022 by the same D25 keep/drop rule; the idea and its reason are written here first. The retuned
  model is judged on **2026-27 games to date** (Ryne: go ahead with what is available, knowing it is small):
  lower log loss than both baselines plus the two calibration checks on those games; the 95% bootstrap is run and
  reported but does not decide (weaker test, said so). 2025-26 is re-scored and labelled "seen".
- If the retune fails too: stop. Phase 4's betting work does not start; anything further is a new decision.
- Undo: none for the result; a rule can only change by a new decision written before new numbers.
- Added 2026-12-07 before any run (data checks, not grading rules): the official run stops (exit 1, nothing scored)
  unless 2025-26 has exactly 1,312 games and at most 1% of them lack a known starter. A `--inputs-only` run proves the
  real 2025+ inputs load and pass that check without reading any outcome. Holdout fetches done 2026-12-07: 2025 shots
  1,312 games (goal check 0.53% disagree), 2026 shots 481 games so far; results fetched to two days ago.
- **Outcome 2026-12-07: PHASE 3 FAIL (rules 1 and 2).** Official run on GitHub (code c8ffc58, 10,000 simulations),
  report on Drive `results/score_holdout_20261207_1854/report.md`.
  - Rule 1, 2025-26 log loss: model 0.6889, home rate 0.6928, frozen 0.7052. Model better than frozen in 100.0% of
    resamples, but better than home rate in only 75.5% (needs 95%): **fail**.
  - Rule 2, 2023-2025 pooled (3,936 games): slope 0.814 (95% range 0.684-0.945, does not contain 1): **fail**;
    level z = 0.12: pass. The model's chances are too extreme (overconfident).
  - Seen-once seasons for comparison: 2023-24 0.6609, 2024-25 0.6611. 2026-27 to date (475 games, information only):
    model 0.6546, home rate 0.6938, frozen 0.6581 (better than frozen in 87.0%).
  - 2025-26 was a hard season for every method: the home-rate baseline's 0.6928 is almost a coin flip, so home teams
    won only about half their games, and the frozen ratings did worse than no ratings at all.
  - Checked after the run (data, not tuning): the NHL feed's home/away teams agree with MoneyPuck's for every game
    2015-2026 (new permanent check in `build_games`), so the result is not a swapped-teams data error.
  - Next under D42: one retune is allowed, with its idea and reason written here first, values picked on 2015-2022
    only, judged on 2026-27 to date. Phase 4's betting work waits. Awaiting Ryne's decision on the retune idea.

**D43. 2026-12-08 - The one retune (D42): plan, written before any retune number is run.** Agreed with Ryne.
- Readings of D42: the one retune may hold several pieces, each kept or dropped on its own by the D25 rule (gain >=
  0.0005 on tuning 2015-2022, check seasons 2023-2024 not worse by more than 0.0005), in the order below. For the
  shrink, "tuning log loss" means **nested** predictions: each of 2018-19..2022-23 predicted with settings tuned only
  on earlier seasons (from 2015), because predictions on seasons the settings were fitted to look calibrated by
  construction.
- Why a retune is needed: the 2025-26 grade failed on overconfidence (slope 0.81). Research (report "NHL model retune
  options", 2026-12-08) points to three causes a team model can fix: overtime/shootout games treated as decided by
  team strength; almost no regression to the mean between seasons (carryover 0.9998); and no shrink of the final
  chance. Re-picking the same settings on the same seasons would return the same values.
- Step 0, information only (decides nothing): log loss split by regulation vs OT/shootout games, calibration slope
  by season and by month (Oct-Nov vs later), and a carryover x prior grid of tuning log loss, all on seasons
  already seen (2015-2025). No 2026-27 game is used before the grade.
- Piece (a), overtime edge: in the simulator's overtime, each team's scoring rate is pulled toward the two teams'
  average: rate' = k x rate + (1 - k) x average (k = 1 is today's model). k picked from {0, 0.25, 0.5, 0.75, 1} by
  simulated log loss on 2015-2022 (2,000 simulations per game), then keep/drop against k = 1.
- Piece (b), carryover and prior: re-picked together (other settings fixed) by the same search as D40, started at
  carryover 0.7 and at the best grid point; keep/drop against today's pair.
- Piece (c), final shrink toward the home rate: p' = 1/(1+exp(-(h + s x (logit p - h)))), h = logit of the
  2015-2022 home win rate; s fitted by maximum likelihood on the nested predictions (built with (a) and (b) as
  kept); keep/drop on nested tuning log loss and on the check seasons.
- (c) comes after (b) because the shrink must be fitted to the final model's own predictions.
- The model with the kept pieces is graded per D42 on 2026-27 games to date; 2025-26 re-scored, labelled "seen".
- Whatever the grade says, this retuned model is the model the daily card uses (Ryne, Q3). The card says plainly
  whether it passed, and bets stay paper-only until the closing-line-value rule (to be set in D44) is met.
- D43 amendment, 2026-12-08, written after the step-0 diagnostics and before any retune piece is run: on the tuning
  seasons alone (2015-2022) the calibration slope is 0.73 for October-November games but 1.15 for December-April
  games. One shrink for the whole season would fix the early games and hurt the later ones. So piece (c) fits **two**
  shrink values on the nested predictions, s_early for games in October-November and s_late for December-April
  (same formula, same keep/drop: both values together vs no shrink). Everything else in D43 stands. Diagnostics
  report: Drive `results/retune_diagnostics_20261208_*`.

**D44. 2026-12-08 - Daily card rules (Phase 4-5), from research (reports in /home/claude/research_notes/"NHL goalie
source and bet rules"); Ryne asked that these be set by data or research.**
- Projected goalies: DailyFaceoff's starting-goalies page for the day (its robots.txt allows the page; never its
  /api/), read once at the card run. Fallback when a team is missing there: the goalie with the most starts in the
  team's last 10 games, except that if the team played yesterday and he started, the team's other most-used goalie.
  Every projection is logged and scored against the real starter the next morning (goalie reliability log).
  Morning projections are "unconfirmed"; the card says so.
- Odds: The Odds API (secret ODDS_API_KEY), sport icehockey_nhl, market h2h, regions us and eu (eu holds Pinnacle).
  Snapshots: morning (card run), and two close snapshots (about 5:47 p.m. and 8:47 p.m. Central); a game's close =
  the last snapshot before its start. All snapshots kept in odds_log.
- Fair market price: Pinnacle's no-vig line by the power method (Clarke, Kovalchik & Ingram 2017); if Pinnacle is
  missing, the median no-vig price across books. The bet is placed at the best price across US books.
- The model's chance is the retuned pure model (D43), never blended with the market (design: lines are never model
  inputs).
- A play needs expected value (model chance x decimal best price - 1) of at least 3% for favourites and lines
  between -110 and +110, and at least 5% for underdogs of +111 or longer (research: published NHL practice 1-4%,
  raised because the model is unproven and was overconfident). At most 3 plays a day, the highest EV first. If a
  team's goalie is unconfirmed, the play must also clear its bar with that team's other goalie in net.
- Stakes are logged two ways for comparison: flat 1 unit, and quarter Kelly capped at 1% of bankroll per bet and 3%
  per day (Baker & McHale 2013).
- Paper only to start. Go-live test (decided now, before any card exists): at least 250 paper plays over at least
  two months, average closing-line value against Pinnacle's no-vig close above +1% with p < 0.05, at least 55% of
  plays beating the close, and positive for both favourites and underdogs. Ryne decides to go live; if closing-line
  value is zero or below after 300 plays, the model is reworked.
- Times (Central, standard time; GitHub runs in UTC so they shift an hour in summer): data 4:27, card 6:07, closes
  5:47 p.m. and 8:47 p.m.; next morning's card run settles yesterday's plays and computes closing-line value.
- **D43 retune outcome, 2026-12-08** (study `retune`, 18 minutes, report on Drive `results/retune_20261208_*`):
  piece (a) overtime edge **dropped** (best k = 1, today's model); piece (b) carryover/prior **dropped** (the search
  returned today's values from both starts); piece (c) early/late shrink **kept**: s_early 0.809 (October-November
  games), s_late 1.151 (December-April), home rate 0.540. Nested tuning log loss 0.66263 -> 0.66203 (gain 0.0006);
  check seasons 0.66125 -> 0.66144 (worse by 0.0002, inside the 0.0005 bar). Every nested search tried about 600
  settings and none stopped on time, so the nested predictions are valid. `nhl/params/sim.json` now holds
  `ot_edge` 1.0 and the shrink. Next: the D42 retune grade on 2026-27 to date.
- **D42 retune grade, 2026-12-08: RETUNE: PASS** (report on Drive `results/score_holdout_20261208_*`). 2026-27 to
  date (481 games): model 0.6550, home rate 0.6935, frozen 0.6591 (lower than both); calibration slope 1.44
  (95% range 0.97-1.91) pass, level z = -0.95 pass. Bootstrap (reported only): better than home rate in 100%,
  frozen in 93.5%. 2025-26 re-scored, seen: 0.6898. The sample is small, so this is weak evidence; the daily card
  uses this model (D43) and stays paper-only until the D44 go-live test.
- D44 amendment, 2026-12-08, after the first card and before any closing-line value is read: (1) "US books" means
  regulated US sportsbooks Ryne can legally use (Louisiana): draftkings, fanduel, betmgm, williamhill_us (Caesars),
  betrivers, espnbet, fanatics, hardrockbet, ballybet; offshore books (lowvig, betonlineag, bovada, mybookieag,
  betus) no longer set the best price. (2) Close snapshots move to about 4:57 p.m., 6:37 p.m. and 8:27 p.m. Central
  so a snapshot lands before the 6:00, 7:00 and 9:00 p.m. starts; a close that is not later than the bet's own
  snapshot gives no closing-line value (left blank and flagged), and the card logs whether each close came from
  Pinnacle or the median fallback. (3) A hand re-run of the card never prices or re-logs games that have started.
- D44 amendment 2, 2026-12-08: GitHub's own schedule fires hours late in this repo (the 4:27 a.m. data job has run
  between 12:47 and 5:54 p.m.), so the card and close jobs are started by Claude scheduled tasks instead: "NHL morning
  card" at 5:13 a.m. Central (data job, then card job, then a phone summary) and "NHL closing-line snapshots" at
  4:43, 6:43 and 8:43 p.m. Central. The card and close workflows keep only manual starts; the data job keeps its
  GitHub schedule as a harmless backup.
- D44 amendment 3, 2026-12-08, Ryne, before any closing-line value exists: the 3-plays-a-day limit is removed.
  Reason: its only source was a researcher's opinion; on paper it throws away data the go-live test needs (250
  plays) and keeps the biggest disagreements with the market, which are the most likely model errors; daily money
  risk is a staking question, not a play-count one. Every play that clears its bar is logged. While paper logging,
  every play is a flat 1-unit bet (Ryne); quarter Kelly stays in the bet log for comparison only. Real-money
  staking is decided again when the go-live test is passed.
- **D45. 2026-12-18, Ryne - Calibration check before any favourite shrink (written before outcomes were looked at).**
  Question: when the model says 60%, does that side win about 60% of the time? Data: `holdout_predictions.parquet`
  (2025-26 and 2026-27 to date, the honest out-of-sample games) joined to final scores; the 2015-2024 history file is
  shown separately because the model was tuned on it. Method: take each game's favourite (the side the model gives
  more than 50%), bin its win chance into 50-55, 55-60, 60-65, 65-70, 70-75 and 75+ percent, and compare the average
  predicted chance with the real win rate (overtime and shootout wins count as wins). Rule: a bin is **off** if the gap
  is more than 2 standard errors; the model is **overconfident** if the slope from a logistic fit of results on the
  model's log-odds is below 0.85 (95% range entirely below 1), **underconfident** if above 1.15 (range entirely above 1),
  otherwise **calibrated**. Only an overconfident result opens a shrink study (where it starts and how hard); a
  calibrated or underconfident result means the big edges on the card come from somewhere else (book prices, goalie
  switch pricing) and the shrink is NOT added. Betting lines are not used here.
- **D45 result, 2026-12-18** (ad hoc check on the Drive holdout file and results history; games through 2026-12-06, no code
  committed). Out-of-sample 1,787 games: slope 0.78 (95% range 0.56-0.99) = **overconfident by the D45 rule**, but only
  just. Favourites the model gives 55-60% won 52.2% (-2.5 standard errors); 60-65% won 59.6% (pred 62.2%); 65-70% won
  61.7% (pred 67.1%); 70-75% won 77.6% (pred 72.5%); 75+ won 66.7% of 39 (pred 78%). Split by season: 2025-26 slope 0.59
  (0.33-0.85, clearly overconfident); 2026-27 to date slope 1.21 (0.80-1.62, fine, 475 games). History 2015-2024 (tuned
  on, so not a fair test): slope 1.00, every bin within 1.3 standard errors. Reading: the problem lives in one season,
  not in the heavy-favourite tail (the 75+ bin has only 39 games). A shrink is NOT added yet; next step is the
  where-and-how-hard study on heavy favourites with the 2026-27 games added as they finish, rule written first.
- **D46. 2026-12-18, Ryne - Does a lineup change explain why the market moves away from us? (rule written before any
  lineup data was pulled or compared).** Why: the engine rates teams, not skaters, so it cannot see injuries or
  scratches (D45 audit). Data limit: the card saved only DailyFaceoff's starting-goalie page, so no lineup was stored at
  bet time. So lineups are rebuilt after the fact from the NHL box scores (who dressed, ice time).
  **Absence load** for a team in a game = the share of its usual top-10 skaters' ice time that did not dress: usual =
  the 6 forwards and 4 defencemen with the most total ice time in that team's previous 10 games; each one's weight is
  their share of those ten players' total ice time; load = sum of the weights of those who did not dress.
  **Primary test (all games with a morning and a close snapshot in our odds log, Dec 8-16, expected 80+):** correlate
  (home load - away load) with the move in Pinnacle's no-vig home chance from the first snapshot of the day to the last
  snapshot before the start (Pearson r, 95% range by Fisher z). **Worth building a lineup adjustment:** r <= -0.25 with
  the 95% range below 0 (more home absences, home chance falls). **Not worth it now:** |r| < 0.15, or fewer than 60
  games. In between: keep logging and rerun in four weeks. **Secondary, report only (cannot decide anything, about 15
  plays):** average closing-line value for plays where our side had load above 0.05 versus the rest. Known limit: an
  absence known before the morning snapshot is already in that price, so it adds noise and makes the test conservative.
- **D46 result, 2026-12-18 (ad hoc check, no code committed; box scores from the NHL feed, odds log from Drive).**
  Primary test: 65 games (Dec 8-16) had two or more odds snapshots and a box-score lineup. r = -0.47, 95% range
  -0.64 to -0.25 (rule: worth building if r <= -0.25 and the range is below 0) = **PASS, worth building**. Size: each
  0.10 of extra home absence load (about one top-six forward or top-four defenceman) moved Pinnacle's home chance down
  about 1.5 points on average. Robustness (looked at after the main result, not a decision): Pinnacle at both ends only
  (35 games) r = -0.38 (-0.64 to -0.06); first price from the median of books (30 games) r = -0.53; dropping the three
  biggest absences r = -0.43. Caveats: 16 of the 81 games with two snapshots did not match a box score and were not
  chased; average gap between snapshots was 21 hours, so the move holds all news, not only lineups; 30 of the 65 starts
  came from the median of books because Pinnacle was missing that morning. Secondary (report only, 14 plays with a
  close): only 3 plays had our own side missing a top player (mean closing-line value -4.7%) against 11 without
  (-2.7%), so lineup news explains at most a small part of our negative closing-line value so far.
- **D47. 2026-12-18, Ryne - Player-based model: what counts as a pass (written before any backtest number was looked at).**
  Design: `docs/superpowers/specs/2026-12-18-player-model-design.md`. Ryne's choices: if it passes, the card switches to
  it (on the branch, not merged to main); same bar as before; 2015 to now; report both lineup versions.
  **What is compared:** the same engine with and without the new layers, same inputs (starters from box scores for both),
  all other settings fixed at `ratings.json`, log loss from the quick analytic win chance (as in D25/D40).
  **Searches (tuning seasons 2015-2022 only):** Layer 1 over K in {300, 900, 2700} minutes and lambda in {0, .25, .5, .75, 1};
  then Layer 2 on top of the kept Layer 1 over beta in {0, .5, 1, 2}, once for actual lineups and once for projected.
  Best = lowest tuning log loss. **Keep rule (D25, unchanged):** a layer is kept if it lowers tuning log loss by at least
  0.0005 AND does not raise log loss on the check seasons (2023-2024) by more than 0.0005, each against the model without that layer.
  **Report only (decides nothing):** log loss and calibration slope by Oct-Nov vs Dec-Apr, and by first 40 games of a season.
  **Final grade (once, after the keep decisions):** 2025-26 and 2026-27 to date, with the D43 shrink applied to both
  models alike. **Card switch rule:** Layer 1 kept AND graded log loss not worse than today's model by more than 0.0005.
  Layer 2 is never switched into the card (no live lineup feed); its result is reported either way. If nothing is
  kept, the card stays as it is and the report says so. Nothing is re-fitted after the grade.
- D47 amendment, 2026-12-18, before any backtest was run: the rule did not say what Layer 2 uses if Layer 1 is not kept.
  Then Layer 2 runs with lambda = 0 and K = 900 (the middle value). If Layer 1 is kept, Layer 2 uses Layer 1's winning K and lambda.
  Seasons whose box scores are missing for a game get lineup difference 0 for that game and the count is reported.
- **D47 result, 2026-12-18** (study `scripts/studies/player_model.py`, 6 minutes, all 14,062 box scores 2015-2026 and MoneyPuck
  skater files 2008-2026). Today's model reproduced the D43 tuning number (0.66541 vs 0.66539). **Layer 1 (roster-based
  season start): DROPPED**: best was K 300, lambda 0.25, tuning 0.66551 vs 0.66541 (worse by 0.0001); more roster weight
  only hurt (lambda 1: 0.6671 to 0.6687). **Layer 2 (lineup value from player ratings): DROPPED** both ways: actual lineups
  worse at every beta (0.66583 to 0.66779); projected lineups best beta 1: tuning +0.00011 (bar 0.0005), check +0.00061.
  Grade (1,793 games, D43 shrink on): today's 0.68020, layer 1 identical (off), projected lineups 0.67964, actual 0.68123.
  **Card switch: NO, the card stays as it is.** Why the actual-lineup version fails (found by a sanity check after the
  run, not tuned on): player value treats a replacement as league average, so a missing below-average depth skater looks
  like an improvement (correlation of lineup difference with home goal margin -0.058, wrong sign), while a rating-free
  share of a team's usual top-10 ice time that is missing has the right sign (-0.061; home depleted 0.06 goal margin,
  away depleted 0.46, neither 0.25).
- **D48. 2026-12-18 - Follow-up, EXPLORATORY, not part of D47 (written before this variant was run).** Disclosure: the
  direction of the rating-free absence measure over all of 2015-2024 was seen in the sanity check above; the size of any
  gain in log loss was not. Variant: `c = -load`, load = share (weighted by ice time) of the team's usual top-10 skaters
  (previous 10 games, as in D46) who are not in the lineup, tonight's (actual) or last game's (projected). Layer 1 off.
  beta in {0.1, 0.2, 0.4, 0.8} (smaller than D47's because load is already 0 to 0.2; D46 put 0.10 of load at about 1.5
  points of win chance). Same keep rule (tuning gain >= 0.0005 and check not worse by more than 0.0005, each vs beta 0),
  tuning 2015-2022, check 2023-2024, then the same grade on 2025-26 and 2026-27 to date with the D43 shrink on both.
  Whatever the result, it does not change the card (no live lineup feed); a kept result only says a lineup feed is worth building.
- **D48 result, 2026-12-18 (exploratory).** Absence load, actual lineups: best beta 0.2, tuning gain +0.00047 (bar 0.0005,
  missed by 0.00003), check change -0.00060 (better): **DROPPED by the rule**. Projected lineups: beta 0.2, tuning +0.00027,
  check +0.00038 worse-side but inside the bar: **DROPPED**. Grade (1,793 games, D43 shrink on): today's 0.68020, projected
  0.68031, actual 0.68026: no gain. The rule was not loosened after seeing the numbers. Card unchanged. Reports:
  `docs/player_model_report.md`.
- **D49. 2026-12-18, Ryne - Why is our closing-line value negative? (rules written and committed before any of these
  numbers was computed).** Known before writing: the 19 logged plays, mean CLV about -3.2% on the 14 with a close, and
  the model about 6.5 points above Pinnacle's no-vig price on plays (D46 and the coordinator's summary). Nothing below
  had been run. 14 plays cannot decide anything, so the tests use **every game** the card priced, not only plays.
  **Data.** Every regular-season game Dec 8-17 with a logged morning goalie projection (goalie_log, 73 games expected).
  Model price = the card's morning price rebuilt by the card's own code (`price_slate` pricing step, logged starters,
  only data dated before the game day, 10,000 sims, same seed), as `p_late` (today's model, s_late 1.151) and `p_raw`
  (same, but no Dec-Apr stretch: s_late 1.0). Sanity check before any test is read: rebuilt `p_late` within 0.02 of
  `p_model` for the logged plays; if not, stop and report. Market open = fair home chance (card's `fair_and_best`:
  Pinnacle power no-vig, else median of books) at the first snapshot on or after 10:00 UTC of the game's Central day;
  close = the last snapshot before the start (as `settle`). Games with no close later than the open are dropped.
  All slopes on the log-odds scale; 95% ranges by bootstrap over games (2,000 draws, seed 49).
  **Test A, primary: does the model know something the market does not?** Regress the market's move
  (close - open) on the model's gap (p_late - open). Slope b = the share of our gap the market moves toward us.
  b's range entirely above 0 = **model adds information** (and b is the most a blend should weight the model);
  range covering 0 = **no evidence the model adds anything beyond the morning price**; entirely below 0 = **worse than
  nothing**. Fewer than 50 games = no verdict.
  **Test B: is the model too spread out compared with the market (the Dec-Apr stretch lead)?** Regress the model's
  log-odds about the home rate on the close's (logit p - h, no intercept), once for p_late and once for p_raw. k > 1
  means the model calls favourites stronger than the market does. **Stretch is a cause** if k for p_late has its range
  entirely above 1. Report the s that would make k = 1 (information only).
  **Test C: December carryover.** Per team, form change = this season's xG share to date minus last season's (5-on-5
  not required; team_games xg_for / (xg_for + xg_against)), game value = home change - away change. Correlate it with
  the gap (p_late - close). **Carryover is a cause** if r <= -0.25 with the range below 0 (model leans on teams that
  were better last year than they are now). |r| < 0.15 = not a cause; between = unclear.
  **Test D, report only: selection.** Mean CLV and mean (close - open) toward our side for every game's model-preferred
  side, by size of the gap (p_late - open) in thirds. Under "the gap is mostly model error", the biggest-gap third has
  the worst CLV.
  **Test E, report only (Ryne's ask): favourites.** The 19 plays split by the bet side's price (favourite vs underdog)
  and model chance (<45, 45-55, 55-65, 65+%): count, won, units, mean CLV, mean gap. On all games: mean gap (p_late -
  close, toward the home side) by the market's home chance in bins (<40, 40-50, 50-60, 60+).
  **Card change rule.** Only one change may be made from this study: s_late 1.151 -> 1.0. It is made only if **all**
  hold: Test B says the stretch is a cause; k for p_raw is closer to 1 than for p_late; and on outcomes, Dec-Apr games of
  2023-24 (history file) and of 2025-26 + 2026-27 to date (holdout file) both have log loss with s_late 1.0 not worse
  than with 1.151 by more than 0.0005 (s_early unchanged). Blending toward the market is not made by this study: D44
  and the design forbid lines as model inputs, so a blend is a rule change for Ryne to decide; the report gives b.
  Post-hoc splits that are not listed here are labelled **exploratory** and decide nothing.
- D49 amendment, 2026-12-18, written after the sanity check failed and before any Test A-E number was computed: the
  rebuilt price missed the card by up to 0.08 on 4 of 18 plays (DET Dec 12, LAK Dec 12, CBJ Dec 13, BUF Dec 15), every
  one a team that played the night before. Rebuilding with the tables cut one day earlier (yesterday's games missing)
  matches every play from Dec 9 on within 0.012; Dec 8 (card run at 19:48 UTC, by hand) matches the full tables. So
  **the 5:13 a.m. card has been pricing with tables that do not yet hold last night's games** (the data job finishes
  before the card starts, so the source had not posted them yet): a team on a back-to-back is priced as rested, its
  last result is missing, and the goalie fallback cannot see who started last night. Changes to the plan: (1) "the
  card's price" in Tests A-E = the rebuild with the one-day lag for Dec 9-17 (as the card saw it) and full tables for
  Dec 8; (2) every test is also reported on the full-table price ("fresh"), report only; (3) new **Test F**: on games
  where either team played the day before, is the fresh price closer to the Pinnacle close than the card's price
  (mean absolute log-odds gap, card minus fresh, bootstrap range entirely above 0 = **the stale tables cost us**);
  (4) the card change rule is unchanged for s_late; a fix for the stale tables is a data bug fix, made with its own
  test, not a model change.
- **D49 result, 2026-12-18** (study `scripts/studies/clv_diagnosis.py`, 67 games Dec 8-17 with a model price, an open and
  a later close; 63 opens and 66 closes from Pinnacle). Sanity after the amendment: card price rebuilt within 0.011 on all
  18 plays. **Test A (primary): b = -0.14 (95% range -0.25 to -0.03) = worse than nothing**: when the model disagrees
  with Pinnacle's morning price, the close moves a little further away from the model, not toward it (fresh price, report
  only: -0.13). **Test B: stretch NOT a cause** on the card's price (k 1.08, range 0.97-1.19); on the fresh price (report
  only) k 1.13 (1.03-1.24). **Test C: carryover not a cause** (r 0.13, range -0.08 to 0.34). **Test D (report only):**
  mean CLV -2.8% / -3.9% / -5.1% for the small / middle / big gap thirds. **Test E (report only):** favourites 12 plays,
  6 won, -3.16 units, CLV -3.1%; underdogs 6 plays, 2 won, -1.68 units, CLV -3.0%: no favourite-specific CLV problem.
  **Test F: not shown** (15 back-to-back games; card 0.197 vs fresh 0.234 log-odds from the close, range of the
  difference -0.150 to 0.077). **Card change rule: NO** (Test B failed on the card's price), even though s_late 1.0 had
  lower log loss on outcomes in both checks (2023-24 Dec-Apr -0.0011, 2025-27 holdout Dec-Apr -0.0020); the rule is not
  loosened after the fact. Exploratory (decides nothing): betting **every** side at the best US price at the open gives
  CLV -3.4% (134 sides), the same as our plays (-3.2%): the plays do no better than picking sides at random, and the
  -3% is mostly the US books' margin over Pinnacle's no-vig price. Goalie projections right 93 of 146 (DailyFaceoff
  unconfirmed 59 of 100, confirmed 18 of 20, fallback 16 of 26). The data bug fix for the missing last-night games is in its
  own pull request (card change, not a model change).
  Report: `docs/clv_diagnosis_report.md`.
- D44 amendment 4, 2026-12-18, Ryne (keep the early card, skip no games; found in the D49 study on the study branch):
  the 5:13 a.m. tables do not yet hold last night's games, so a back-to-back team was priced as rested. (1) Before
  pricing, the card reads last night's final scores from the NHL feed and fills in any game the tables lack (goals,
  rest, travel, last result; its xG reaches the ratings the next day), with that game's starting goalies from the box
  score for the goalie fallback. Every game is still priced; the card says which games were filled. Plays are held
  only if the NHL feed for last night cannot be read at all. (2) Goalie re-check: each close job (4:43, 6:43, 8:43 p.m.)
  also re-reads DailyFaceoff, compares the starters with the morning card's, and for each open play whose game's
  starter changed writes the new model chance and EV at the logged price (`recheck_note` in the bet log,
  `cards/recheck_<date>.md`). The logged play, its CLV and the morning goalie log are never rewritten. The model is
  unchanged.
- D50, 2026-12-21, Ryne (goalie-change alerts; written before any alert was sent): "I need a push notification to my
  phone if the goalie assignments are different from what we projected and if it will negatively affect a bet. If I
  bet against a goalie that wasn't projected that is ok, but if I bet on a projected goalie and the backup is playing,
  I will cash that bet out." Rule: (1) the goalie re-check moves out of the close job into its own `goalie-watch`
  job, started every 30 minutes from 10:08 a.m. to 8:38 p.m. Central by the Claude scheduled task "NHL goalie watch",
  so games before the first close snapshot (afternoon starts) are covered too. (2) For each open play in a game that
  has not started whose projected starter (either team) differs from the morning card, the play is re-priced at its
  logged price. An alert is sent when the new model chance for our side is lower than the logged one: our team's
  starter out for a weaker goalie alerts; the other team's starter out does not. One alert per play per goalie state
  (who starts, confirmed or not), so an unconfirmed change and its later confirmation can each alert once. Alerts go
  through the Claude app (Ryne, 2026-12-21: "Just alert through the claude app"): the job prints `ALERT:` lines and
  the scheduled task posts them with a phone push. (3) Goalie state at close: every check writes each open play's own
  and opposing goalie, whether its own is confirmed and when it was checked (`goalie_close`, `opp_goalie_close`,
  `goalie_close_confirmed`, `goalie_checked_at` in the bet log); the last check before the start is the close state.
  The logged play, its CLV and the morning goalie log are never rewritten. The model is unchanged.
- **D51. 2026-12-18, Ryne - Player model, second try: better player projections (written before any code was run or
  any number seen).** Why: D47 rated each skater once (5-on-5 only, three seasons, rookies = average) and did not beat
  team carryover; Ryne thinks better projections can. Design: `docs/superpowers/specs/2026-12-18-player-projections-v2.md`.
  **Projection for each skater going into a season** (MoneyPuck season files, seasons before it only):
  per situation (5-on-5, power play 5-on-4, penalty kill 4-on-5) an attack ratio and a defence ratio (on-ice expected
  goals for / against versus the league, in logs), four seasons weighted 1, 0.6, 0.36, 0.22; each past season first
  moved by an **aging curve** (yearly change by age, a weighted quadratic fitted on 5-on-5 pairs of seasons that both end
  by 2022, both seasons 200+ minutes); then **shrunk by minutes** toward a **newcomer prior** (minutes-weighted average
  of skaters with under 100 minutes of history, by forward/defence, seasons 2011-2022), K = searched for 5-on-5,
  K/3 for power play and penalty kill. **Finishing**: goals minus expected goals per expected goal, shrunk by 60
  expected goals of "average". A skater with no history gets the newcomer prior (not league average).
  **Team rate for a game**: tonight's skaters weighted by expected ice time (their average over their last 10 games for
  the team; none yet = median of their position in that lineup), split into situations by their past share of ice time
  in each (shrunk toward the position average with 300 minutes). Situations are weighted by the league's share of
  on-ice expected goals in each; the rest of the game counts as average. Attack also gets the lineup's finishing lift.
  **Lineups**: *projected* = the team's previous game this season (season opener: its own lineup, rosters are public);
  *actual* = who dressed. Projected is the honest, usable one and decides; actual is report only.
  **Into the goal model**: each team's attack and defence index = team rating^(1-w) x player rate^w, with
  w = w0 x k / (k + games played this season) (k = 0 means w0 all season). Goalie, home ice and rest unchanged.
  **Search (tuning 2015-2022)**: K in {500, 1500} minutes, w0 in {0.25, 0.5, 0.75, 1}, k in {0, 10, 30}; w0 = 0 is
  today's model. **Keep rule (D25, unchanged)**: best projected setting lowers tuning log loss by at least 0.0005 AND
  check seasons 2023-2024 are not worse by more than 0.0005, both against today's model. **Grade (once, nothing re-fitted
  after)**: 2025-26 and 2026-27 to the last saved result, D43 shrink on both. **Card switch**: kept AND graded log loss
  not worse than today's by more than 0.0005; the card would then use the projected lineup (needs the previous game's
  box score fetched each morning, built only after a pass). Report only: actual lineups, Oct-Nov vs Dec-Apr, calibration
  slope. If the player-bio file (birth dates) cannot be downloaded the study stops; it does not run without aging.
- D51 amendment, 2026-12-18, before any number was seen (the first run stopped while loading data): moneypuck.com
  answers scripts with a "data license" page instead of the file. Skater data now comes from MoneyPuck's download host
  (the skater twin of the goalie files the daily job already uses, game-by-game, summed to season totals per situation),
  and birth dates come from the NHL's player pages instead of MoneyPuck's bio file. Rule otherwise unchanged: if under
  90% of skaters have a birth date, the study stops.
- D51 amendment 2, 2026-12-18, before any number was seen (the second run stopped at the birth-date check, as the rule
  says): the NHL feed turned away most of the thousands of one-player requests. Birth dates now come first from the
  NHL stats site's season skater lists (one request per season), then the player page for the few left; box scores
  are fetched more gently and failures retried one at a time. The 90% stop rule is unchanged.

### D51 amendment 3 (2026-12-18, before any result was seen)

The third run fetched every box score, then stopped when the NHL stats site answered the first season's skater list
with "400 Bad Request" (the query spelling it would not accept). No model numbers were computed. Change: each season's
list is now asked for in the spellings nhl.com itself uses (spaces as %20, a sort order, the seasonId range form);
if all fail, the run prints the reply and goes on, and the NHL player page fills the gap one player at a time, with
retries and a 1-second gap. The 90% birth-date rule and everything else in D51 are unchanged.

### D51 result (2026-12-19)

Run 50411956624. Best projected-lineup setting K 500, w0 0.25, k 10: tuning gain +0.00010 (needed 0.0005), check
-0.00023 (better). Keep rule: **dropped**. Graded once on 2025-26 and 2026-27 to date (1793 games, D43 shrink):
0.67995 vs today's model 0.68020. Card switch rule: **do not switch**. Player weights stay off (player_w = 0).
Report: `docs/player_projections_report.md`.
Numbering note (2026-12-22): this rule was D49 on its branch; renamed D51 when merged, because D49 (CLV study) and D50
(goalie alerts) were already on main. Nothing else changed.

- D52, 2026-12-22, Ryne (cashed-out bets leave the record): "if an alert suggests a cashout, remove that bet from the
  betting dashboard and do not count it on the record." Rule: a bet whose goalie watch alert was sent (`alert_sent`
  filled in the bet log; D50 fills it only when it prints "Consider cashing out") counts as cashed out, for good, even
  if the goalie news later reverses. The row stays in the bet log and is still graded, for auditing, but it is left out
  of every record: win/loss, units, CLV and the go-live test. The dashboard skips it too (betting-dashboard D40). A
  re-run of the morning card keeps the row and does not bet that game again that day. It applies to alerts already sent:
  PHI 12-21, and STL, DET and NJD 12-22. Caveat: the record leaves out what a cashout cost, and drops bets only after
  news hurt them, so average CLV reads a little better than the picks as made. Undo: remove `cashed_out` from
  `nhl/card/plays.py`.

- D53, 2026-12-23, Ryne (cash-out record): "I'd like to keep a record of the cash outs due to different goalie projections
  to see if the cashouts are saving me." Every bet with a goalie cash-out alert (D52's `cashed_out`) goes in a separate
  record, `work/nhl_cashouts.csv`, rebuilt from the bet log each time the log is saved. Rule: (1) the cash-out moment is
  the FIRST alert; its time, goalie change, new model chance and EV are saved then and never rewritten. Every later
  check before the start updates only `cash_status`: confirmed, not confirmed, reversed (the morning goalie is back) or
  changed again. (2) Held result = the bet's own settled units, 1 unit flat at the logged price. (3) Cash-out profit =
  what the book paid / stake - 1 when Ryne logs it (`cashout` workflow); otherwise an estimate, the bet's fair value at
  the close (price taken x no-vig closing chance - 1, the same number as CLV). A book usually pays less, and the close
  is later than the alert, so the estimate leans toward cashing out. Neither known = blank, not guessed.
  (4) saved = cash-out profit - held profit. Every alerted bet is assumed cashed out. The main record, CLV and the
  go-live test are unchanged (D52), and this record decides nothing by itself: one bet swings it by a unit or more, so
  it needs many bets before it says anything. The four alerts already sent (PHI 12-21; STL, DET, NJD 12-22) are filled
  in from the goalie-watch job logs, whole percents only; all four had already settled when this was written.

- **D54. 2026-12-28, Ryne - Score-first model: one score grid prices moneyline, puck line and total (rules written and
  committed before any of its numbers was computed).** Ryne: "build the score model", "let the last full season be the
  holdout season for the score build", and carry rating uncertainty into the simulation.
  **What it is.** The model's product is one table per game: the chance of every final score. Every market is a sum of
  cells of that table, so the prices can never disagree. The table comes from the simulator's own rules (60 one-minute
  steps, score effects, pulled goalies, 3-on-3, shootout), added up exactly instead of played out with random numbers,
  because random noise at 10,000 copies is bigger than the gains being judged. A test must show it equals `simulate()`.
  Betting lines are never an input; the market is a yardstick only.
  **Seasons.** Fit on 2015-2022 (tuning), check on 2023-2024. **2025-26 is the holdout: never fitted on, scored once,
  after every keep/drop choice is committed.** 2026-27 to date is reported next to it and decides nothing.
  **Already seen, so not fully fresh:** 2025-26 win chances were graded in D42/D43 and used again in D45, D49 and the
  2026-12-28 calibration check (which found the December stretch s_late hurt there). That finding is not acted on here:
  the shrink may change only on tuning and check seasons. The 2015-2022 overtime, empty-net and average-total gaps (D41)
  are also known. Not looked at by this build before writing: 2025-26 score or total results. A separate thread is
  measuring today's model's score accuracy, 2025-26 included; its report is read only after the holdout is scored.
  **Main score.** Score log loss = average of -ln(chance the table gave the real final score), 10+ goals counted as 10,
  shootout winner +1. Lower is better. Not the share of exact scores hit.
  **Pieces, in this order, each judged on top of those kept before it:**
  (A1) *late-game rates by time*: score effects measured as in D38 but in three time bands (first 40 minutes, minutes
  40-55, last 5), and empty-net scoring measured separately for a deficit of 1, 2 and 3. Measured, not tuned.
  (A2) *ties*: only if regulation ties are still more than 0.5 points below real on the tuning seasons: one factor on the
  chance of being tied after 60 minutes, fitted by maximum likelihood on the tuning seasons.
  (B) *goal level and total*: total expected goals T becomes c x L x (T / L)^t, L = the league's running average total
  that day; c and t fitted by score log loss on the tuning seasons; each side keeps its share of T.
  (C) *rating uncertainty*: each team's attack and each team's defence gets a random error (on the log scale, average
  goals unchanged) with spread s0 x sqrt(k / (k + games played this season)); s0 in {0, .05, .10, .15, .20, .25, .30},
  k in {10, 20, 40, 80}; best score log loss on the tuning seasons.
  (D) *one win chance*: the D43 shrink is applied to the table itself: every home-win cell is multiplied by one number and
  every away-win cell by another, so the table's home-win chance equals the shrunk chance exactly. This is always on
  (Ryne's requirement), not up for a drop. If C is kept, s_early and s_late are refitted on the tuning seasons (C already
  pulls early chances in, so using both as they are would count it twice) and the refit replaces D43's two values only
  if it passes the keep rule on moneyline log loss.
  **Keep rule (D25's numbers):** a piece is kept if tuning score log loss drops by at least 0.0005, AND check-season score
  log loss is not worse by more than 0.0005, AND moneyline log loss is not worse by more than 0.0005 on either.
  Realism is reported against D41's bar (overtime and empty-net shares within 1.5 points, average total within 0.10).
  **Holdout verdict, 2025-26, once. PASS needs all of:** (1) score log loss lower than today's simulator table and lower
  than a table that gives every game the tuning seasons' average score frequencies; (2) totals honest: for over 5.5 and
  over 6.5, |z| <= 1.96 between real and predicted overs, and the calibration slope's 95% range contains 1;
  (3) moneyline log loss not worse than the live card's chance by more than 0.0005. The bootstrap share of resamples
  where the new table beats today's is reported and called "clear" at 95% or more, "weak" below; it does not decide.
  **Yardstick, decides nothing:** the closing line's implied score table on the games that have one.
  **The card.** Nothing the card bets on changes in this build, pass or fail. A pass is a proposal for Ryne; totals and
  puck lines would start as paper only. A fail is recorded and nothing is refitted on 2025-26.
- **D54 amendment 1, 2026-12-28, Ryne, before any number was computed: regulation only.** Ryne: "Continue on with just the
  regulation, and we'll build the overtime models separately." So:
  (1) The table is the score after 60 minutes, ties included. It is judged on the real 60-minute score (a game that went to
  overtime was tied at the loser's goals). Everything above that says "score log loss" means this.
  (2) Overtime and shootout are a separate piece, added later: chance to win = chance ahead after 60 + chance tied x
  chance to win after that. Until that model exists the second part is today's rule (D38), used only as a stand-in.
  A book's total needs no overtime model: a tied game always ends with exactly one more goal, so the full-game total
  follows from the 60-minute score. Verdict test 2 stays on full-game over 5.5 and 6.5, worked out that way.
  (3) Piece (D) becomes the same idea inside the goals: the gap between the two sides' expected goals (log scale) is pulled
  toward the average home edge by d_early (October-November) and d_late (December on), fitted by score log loss on the
  tuning seasons after C, kept or dropped by the keep rule. It takes the place of D43's shrink in this model, so there
  is no patch after the table and nothing to disagree with it. The order is A1, A2, B, C, D.
  (4) The guard in the keep rule is the log loss of the three-way regulation result (home / tie / away) instead of the
  moneyline. Verdict test 3 (moneyline, stand-in overtime, vs the live card's D43 chance) stays. Added verdict test
  (4): regulation ties, |z| <= 1.96 between real and predicted.
  (5) Seen since D54 was written: the coordinator passed on the headline of the score-accuracy report, which covers
  recent seasons (totals lean about twice as hard as they should, suggested keeping about 70% of the lean on totals and
  90% on goal difference; empty-net goals and ties too few). B and D are still fitted on 2015-2022 only, not set to those numbers. The report's own
  2025-26 rows are not read until the holdout is scored.
- **D54 first fit, 2026-12-28 (2025-26 not loaded).** Tuning score log loss 3.73510 -> 3.72671, check 3.80741 -> 3.79753.
  A1 kept, A2 kept (tie weight 1.089), B kept (keep 58% of the lean on totals), C rating uncertainty dropped (every spread
  above 0 was worse, more so the bigger it was), D kept (gap keeps 69% in October-November, 95% after). Games with a
  late empty-net goal stayed too rare (24.6% vs 27.4%) and one-goal regulation wins too common (22.0% vs 20.0%).
- **D54 amendment 2, 2026-12-28, written after seeing those tuning and check numbers and before the holdout.** Why the
  empty-net gap survives, found on the tuning seasons: the model has the score at 55:00 right and about the right
  *number* of late empty-net goals (0.306 a game vs 0.295 real), but bunches them: 1.24 per game that has one, against
  1.08 real. Two causes: the model can score several in one minute, and it keeps the goalie out as if no empty-net goal had just
  gone in. New measured piece **(A3)**, no knob to tune: at most one empty-net goal a minute, and separate measured
  pull shares for before and after the game's first late empty-net goal. Order: A1, A3, A2, B, C, D, same keep rule, every later piece
  refitted. Nothing else is added before the holdout is scored.
- **D54 final fit, 2026-12-28, committed before the holdout is scored** (`nhl/params/score.json`). Tuning score log loss
  3.73510 -> 3.72600, check 3.80741 -> 3.79801. Kept: A1; A3; A2 (tie weight 1.088); B (level 1.008, keep 0.588); D (gap
  0.701 in October-November, 0.972 after). Dropped: C, rating uncertainty (best spread is 0). Realism bar (D41) on the tuning
  seasons: ties 22.6% vs 22.6% real, pass; average total 5.72 vs 5.72, pass; games with a late empty-net goal 24.3% vs
  27.4%, **miss**: A3 improved the scores but did not close this gap, so its explanation was at best partly right.
- **D54 holdout result, 2026-12-28, scored once: FAIL (test 4, regulation ties).** 2025-26, 1,312 games: (1) score log loss
  3.7604 vs today 3.7692 and average table 3.7871, pass, better in 99.2% of resamples (clear); (2) totals pass (over 5.5
  z 1.08, slope 1.30, 0.54-2.06; over 6.5 z 0.96, slope 1.21, 0.46-1.96); (3) moneyline 0.6870 vs live card 0.6897, pass;
  (4) ties after 60 minutes 24.8% real vs 22.2%, z 2.30, **fail**. 2026-27 to Dec 6 (information only, 481 games): slightly
  worse than today, 3.7935 vs 3.7890, moneyline 0.6580 vs 0.6552. Yardstick, 4,417 games: new 3.7864, today 3.7941,
  closing line 3.7822. The rule is not loosened: the model is not proposed for the card, the card is unchanged, and
  nothing is refitted on 2025-26. Also seen before the holdout was scored: the score-accuracy check had scored today's
  model and two similar fixes on 2025-26 before Ryne named it the holdout. Report: `docs/score_model_report.md`.
- **D55. 2026-12-29, Ryne - The score model goes live on the daily card (paper bets), overriding D54's fail.** Ryne, on
  the one failed test (too few games tied after 60 minutes): "Ok well leave it alone." And: "I don't see the point in
  running along side. I'm paper trading anyway so we can take this one live. We've established we're trying to beat the
  opener not the close." D54's verdict stays a FAIL; this is a choice made knowing it, not a new grade.
  (1) The home-win chance on the card now comes from the score table (`nhl/params/score.json` as fitted, nothing refitted):
  ahead after 60 minutes + tied x today's simple overtime rule. The same calculation prices the backup-goalie check and
  the goalie watch. D43's shrink is no longer applied; the score model has its own pull toward average.
  (2) Moneyline plays only. Totals and the puck line are not bet or shown (empty-net goals are still too rare).
  (3) The bet log's `model` column says who made each pick: "score model" from now on, "simulator" for every earlier row. The
  card shows a separate record for each.
  (4) Claude's call, Ryne can change it: the go-live test (D44) and the 300-play rework rule count only the live model's own
  plays, so they start again at zero.
  (5) The EV bars, stakes, goalie rules and alerts are unchanged. Known at the time: on 481 games of 2026-27 the score model was
  slightly worse than the simulator (D54). Before going live, 131 card games of Dec 8-27 were priced both ways: the two differ by
  1.7 points on average and 4.7 at most, and the new chances sit closer to 50% (10.0 points away on average, was 11.6).
- **D56. 2026-12-28, Ryne - Shrink our edges against the opening price, and limit gaps that are too big (rule written and
  committed before any of its numbers was computed).** Ryne: "We've established we're trying to beat the opener not the
  close. Start with step 2" (shrink the edges before betting). He is paper trading.
  **Already seen, so not fully fresh:** on 7,196 games of 2019-2024 today's model kept about 0 to 19% of its gap to the
  *close* (project note nhl_edge_size_benchmark); D49's slope against our morning price; D54's log losses for the score
  model. Not looked at before writing: any gap, slope or bet result against an *opening* price, for any model. Looked at:
  coverage and size of the price moves only (no model number): the opener to the close moves about 3 points (sd), and
  on Dec 8-28 about half of that had already happened by our 5 a.m. snapshot.
  **Data.** ESPN's archive has opening and closing moneylines from 2023-24 on (none before): about 4,500 regular-season
  games to 2026-12-27 with both from one book (ESPN BET, then DraftKings). No-vig by the power method. The hour of the opener is not
  recorded; tomorrow's games have a price the evening before. Our own odds log (first snapshot, and the 5 a.m. one the card
  bets at) covers about 140 games from Dec 8.
  **Model.** The D54 score table's moneyline with the committed settings, nothing refitted. The main version uses the
  goalies the D44 fallback rule would have projected, because the real starter was not known when the opener came out;
  the real-starter version is reported beside it, as the most a perfect goalie guess could give.
  **Fit.** gap g = logit(model) - logit(open). Two slopes, each with an intercept, all seasons together:
  *w_move* = slope of logit(close) - logit(open) on g; *w_result* = coefficient on g in a logistic regression of the
  winner with logit(open) as a fixed offset. 95% ranges by bootstrap over game days (2,000 draws, seed 56).
  Using 2025-26 here does not refit the score model on it; it is the one full season that model was never fitted or
  chosen on. Every season is also reported alone.
  **Choice of w** (the share of a gap we believe): (1) if w_move's range is not entirely above 0, w = 0: no evidence that
  we beat the opener. (2) Otherwise w = w_move, or w_result if that is smaller and w_move is outside w_result's range.
  (3) "Stable" needs w_move above 0 in every full season (2023, 2024, 2025); if not, Ryne is told before anything goes on
  the card.
  **On the card.** Believed chance = logit(market) + w x (logit(model) - logit(market)), turned back into a chance. EV, the
  ranking of plays and the Kelly stake all use the believed chance; the model's own chance is still shown and logged. The
  market is used only here, never inside the model, so the ratings and scores stay market-free (a change to D44's "never
  blended with the market", limited to the betting step).
  **Limits, on the raw gap in points of win chance:** over 5 = the card asks for an input check (goalies, injuries, stale
  price); over 8 = no bet. The 8-point limit is dropped only if the data says big gaps are as good: w_move fitted on gaps over
  8 alone is at least the w_move of the gaps up to 8, with a range above 0.
  **Trade-off for Ryne, shown before it goes on the card.** Bets at the opening price, w fitted on the other seasons, at
  most 3 a day, limits on: plays per season, average closing-line value against the no-vig close, share beating the close,
  and return, for EV bars of 0%, 1%, 2% and today's (3%, or 5% for +111 and longer). The bar stays at today's
  unless Ryne picks another from that table. Also shown: the same at today's w = 1.
  **Reported, decides nothing:** the slopes against our own first and 5 a.m. snapshots; the version whose ratings miss the
  last day's games (what a bet placed the day before would know).
- **D56 result, 2026-12-29.** 4,510 games with an opening price (2023-24: 1,268; 2024-25: 1,312; 2025-26: 1,312; 2026-27 to
  Dec 27: 618). w_move 0.16 (0.14 to 0.19), above 0 in every season (0.18, 0.13, 0.19, 0.12); w_result 0.27 (-0.05 to 0.60),
  in agreement. By the rule **w = 0.164**, stable. Gaps over 8 points held up as well as smaller ones (0.22, 0.17 to 0.27, vs
  0.14), so by the rule **the 8-point no-bet limit is dropped**; the 5-point input check stays.
  Bets at ESPN's one-book opener (margin about 4%) with this shrink: none with the limit on; without it 20 at a 0% bar, 1 at
  1%, 0 at 2% and at today's 3%/5%. Without any shrink, today's bar made 1,208 bets that averaged -2.5% against the fair
  close (-3.1% with the limit): the line does move toward us, but by less than the bookmaker's margin.
  Reported only, our own log: slope against our first snapshot 0.00 (-0.10 to 0.10, 120 games) and against the 5 a.m. one
  -0.12 (-0.23 to 0.01, 103 games). So the 0.164 is measured at the opener and is not shown to hold at 5 a.m. At the 5 a.m. best
  prices, 120 games: 14 bets at a 0% bar (about 150 a season), 3 at 1%, 0 at today's bar; 49 with no shrink.
  Real goalies 0.22, ratings a day older 0.16. Study: `scripts/studies/edge_shrink.py`. Today's bar leaves no plays, so the
  choice of bar goes to Ryne before anything goes on the card.
- **D56 decision, 2026-12-28, Ryne - Do not shrink yet.** "I'd rather have real edges than shrinking. Do not shrink yet." The
  card stays as D55 left it (model's own chance, 3%/5% bars). The shrink code waits, unmerged, in PR 9. The 0.164 stays useful as
  a yardstick: a model change that finds real edges should raise the share of our gap to the opener that the line follows.
- **D59. 2026-12-28, Ryne - Autopilot search for a real edge: the rules (committed before any idea was tested; first committed as D57, renumbered because the goalie rating fix has that number).** Ryne: "work in a
  loop: perform deep research on a hypothesis, test the hypothesis, evaluate results, then form a new hypothesis." Study only: the
  card, paid data and the "lines are never model inputs" rule change only with Ryne's yes.
  **Real edge** = on games the idea was not built on, average closing-line value (price taken x fair chance at the close - 1) of
  at least +1%, with its range above 0, at about 100 or more bets a season, and then the same again on games not yet played.
  **Games.** Build on 2023-24 and 2024-25. Check each idea once on 2025-26 plus 2026-27 to Dec 27. Not a perfectly clean check:
  D54 and D56 scored the present model on those games. So the final word is always games played after the idea is written down.
  **Luck.** Every idea gets a number and a line in `docs/edge_search_log.md`, failures too, with its rule committed before its
  result. The check's range is 95% for the first idea checked, and 1 - 5%/k for the k-th, whole game days resampled. No bar is loosened.
  **Yardsticks for a model change** (opener to close, D56 study): the slope of the line move on our gap (now 0.16) and the
  spread of the move it predicts (slope x spread of the gap, now about 0.7 points). Best US prices cost about 1.6 points a side,
  so a small rise is progress, not an edge. History's prices are one book's; they are rebuilt at a 103.2% total to stand for the
  best price, which is an approximation and is said so each time.
  **Stop** when an idea passes, or when no remaining idea has a stated reason to reach the bar; then say so plainly.
- **D60. 2026-12-28, Ryne - Claude decides and merges on data.** "You make all decisions based on data. You have full Autonomy to merge when you think
  it's appropriate to do so. Continue the work until finished. Finished is a model with a verified edge against the opening line."
  How Claude reads it: merges no longer wait for a yes. Nothing is spent (Ryne's earlier answer), and D59's rules and pass line stay. The card's
  picks change only once an edge is verified by D59, meaning also on games played after the idea was frozen. Ryne is told each time.
- **D57. 2026-12-29, Ryne - Goalie rating fix (rule written and committed before any of its numbers was computed).** Ryne: "I'd
  rather have real edges than shrinking", "start with steps 2 then 3"; step 3 is this fix. It changes the model's idea of
  how good a goalie is; it does not shrink the claimed edges. Number D56 is the edge-shrink study (PR 9, on hold).
  **Why.** Descriptive check of 2026-12-28 (project note nhl_early_season_regression): a goalie's rating at the end of a season
  predicts only 0.4 to 0.5 of its size next season, but we carry it over the summer untouched; goalies in their first
  season let in 4.9% more than expected, but we start them at average.
  **Already seen, so not fully fresh:** those two numbers used seasons 2008-2024, check seasons included. No version of this
  fix has been scored on any season.
  **What changes, one piece with four settings, all in `nhl/engine/ratings.py`, off by default:**
  (1) *summer pull* c: at a goalie's first game or start of a new season his running sums (saves above expected, expected goals
  faced) are both multiplied by c, so last season counts less and he sits nearer his starting level. c in {1, .75, .5, .3, .15, 0}.
  (2) *prior strength* K (today 90.8 expected goals): K in {60, 90.8, 140, 200, 300}. It must move with c and the memory.
  (3) *new-goalie level* m: the level a goalie is pulled toward is m x K / (K + all the expected goals he has ever faced), so a
  newcomer starts at m and a veteran is pulled toward average. A goalie with no history, or no known name, gets m.
  m in {0, -.02, -.04, -.06, -.08}.
  (4) *goalie memory* h: the half-life of a goalie's games, today shared with the teams (32.7 games). h in {32.7, 65, 130, 260}.
  **Model.** The live score model (D54/D55), real starting goalies (D24). The four settings are the grid point with the lowest
  score log loss on the tuning seasons 2015-2022 with score.json as it is. Then the four score.json numbers that sit after the
  ratings (goal level, total lean, gap early, gap late) are refitted on the tuning seasons, for the fix and for today's model alike.
  **Pass rule, judged once on the whole piece (D54's keep rule):** score log loss on tuning at least 0.0005 lower; on the check
  seasons 2023-2024 not worse by more than 0.0005; three-way regulation log loss not worse by more than 0.0005 on either.
  **Opener yardstick, 2023-24 to date, D44 fallback goalies as in D56.** Share of our gap to the opener that the line follows
  (D56's w_move, today 0.16), and the correlation between the gap and the line move. The correlation is the one to read:
  smaller gaps raise w_move by themselves without the model knowing more. It cannot turn a fail into a pass. It can stop a
  pass: if the change in correlation has a 95% range (game days resampled, 2,000 draws, seed 57) entirely below 0, the
  fix is not proposed. Win-chance log loss against the opener is reported too. 2025-26 and 2026-27 appear only here and as
  reported score log loss; nothing is chosen on them.
  **Report only:** each setting switched on alone; first-20-games and later; games with a goalie in his first season.
  **The card.** A pass is proposed to Ryne in a pull request that switches the settings on, with a new name in the bet log's
  `model` column. A fail leaves the settings off and the card as it is.
- **D57 result, 2026-12-29: FAIL, the card does not change.** Best settings on tuning: no summer pull (c = 1), prior 140 instead
  of 90.8, new goalies at -0.02 instead of 0, memory unchanged. Score log loss, tuning 3.72600 -> 3.72578 (gain 0.0002, needs
  0.0005), check 3.79801 -> 3.79750 (0.0005 better, +/- 0.0004); three-way result a hair better on both. The summer pull,
  the main idea, did not help on its own: every value below 1 was worse. The new-goalie level helped only 0.0001.
  **Opener yardstick, 4,510 games, fallback goalies:** the line follows 16.8% of our gap (was 16.4%); correlation 0.223 (was
  0.220), change +0.004 (95% range -0.000 to +0.008): no clear change. With the real starters known the correlation got slightly
  worse (0.305 to 0.298, range of the change -0.010 to -0.002). Win-chance log loss against results 0.66858 (was 0.66866; the
  opener itself 0.66700). Reported only: 2025-26 score log loss 3.7602 vs 3.7604, 2026-27 to date 3.7809 vs 3.7805.
  **Exploratory, decides nothing.** Taking goalie ratings out completely costs only 0.0025 on tuning, so there was little to
  gain from tidying them. But knowing *who starts* matters: with the real starters the line follows 22% of our gap (was 16%).
  The fallback rule names the right starter 65% of the time, and both starters in only 43% of games. Study: `scripts/studies/goalie_fix.py`, report
  `docs/goalie_fix_report.md`. The switches stay in the engine, off.
- **D58. 2026-12-29, Ryne (autopilot) - Predict the starting goalie better (edge search idea 2; rule committed before any of its
  numbers was computed).** Run under the search rules Ryne agreed to ("Agree with all 3"): study only, free data, no card change
  without their yes, a real edge = average closing-line value of +1% or more. Those rules carry the number D57 on the PR 9 branch.
  **Why.** With the real starters the opening line follows 22% of our gap, with the D44 fallback rule 16%. The fallback names the
  right starter 65% of the time. Others report about 73-75% from start history alone (eyewall-pipeline, 7,837 choices) and 70%
  (Sportlogiq, 2019-20).
  **Already seen, so not fully fresh:** the fallback's hit rate by season, and today's model and the real-starter model on all 4,510
  opener games. No starter model of ours has been fitted or scored.
  **Starter model** (`nhl/engine/starter.py`). For each team-game, the goalies who played for that team in its last 25 games
  and whose latest game anywhere was for that team, plus "somebody else". A conditional logit (scores turned into chances that add to
  100%) on facts known before the game day: share of the team's last 10 starts; faded share of its last 40 (half-life 15);
  started the last game; started the last two; started yesterday; log of days since his last start (at most 30); did not
  play in the team's last 10 games; team plays tomorrow x share of last 10; his quality rating (D24); for "somebody else"
  a constant and whether it is among the team's first 5 games of the season. Small ridge penalty 0.001. Fitted once on 2015-2022, regular
  season. No list of features is tried and trimmed.
  **In the score model.** Each side's goalie effect becomes the average over the possible starters, weighted by their chances
  ("somebody else" = average goalie). Everything else is the live model, nothing refitted. The version with only the most
  likely starter is reported, and decides nothing.
  **Step A, prediction, build seasons 2023-2024:** the most likely starter must be right at least 3 points more often than the fallback.
  A fail stops the study.
  **Step B, better model.** On the 2023-24 and 2024-25 opener games the correlation between our gap and the opener-to-close move must
  rise. Then once on the check games (2025-26 and 2026-27 to Dec 27): the change in that correlation has a 97.5% range (idea 2;
  whole game days resampled, 2,000 draws, seed 58) entirely above 0, and score log loss on the check games is not
  worse than the fallback version by more than 0.0005. A pass is proposed to Ryne as a better model, not as an edge.
  **Step C, real edge.** Bets at the opener with its price rebuilt at a 103.2% total, no daily cap. Two betting rules: (1) today's bars, 3% or
  5%, on the model's own chance; (2) the chance shrunk to the share w the line follows, w fitted on the build games, bar 0%. On the build
  games pick the one with the higher closing-line value among those with 100 or more bets a season; if neither has 100, C fails. Pass on
  the check games: average closing-line value at least +1%, 97.5% range above 0, at least 100 bets a season. Even then it must
  repeat on games not yet played.
  **Reported only:** hit rate by season; whether an 80% chance comes true 80% of the time; the same with
  yesterday's games hidden (what is known the evening before); our starter model against DailyFaceoff's 5 a.m. names on the card's games
  since Dec 8.
- **D58 amendment, 2026-12-29 (before any result of this study was seen).** This is now **idea 6** of the search, and its check range
  is 99.17% (1 - 5%/6), not 97.5%: stricter. The search thread had already tried a simpler starter model as its idea 2: right 63.9% of
  the time, line-move slope 0.15 against 0.16, stopped on the build games. That is a known result now. This study only goes past step A
  if its predictor is clearly better, as step A already asks. The search rules are now D59 on the PR 9 branch.
- **D58 result, 2026-12-29: FAIL at step A, study stopped, the card does not change.** Build seasons: the new model names the right
  starter 67.9% of the time, the fallback 66.2%; the gain of 1.8 points misses the 3 needed. Steps B and C were not run, so the opener
  and bet results stay unseen. Reported only: 2025-26 66.4% vs 64.5%, 2026-27 to date 63.6% vs 62.4%. Its chances are honest (goalies
  given 78% started 76% of the time), so the rest looks like real coach's choice that start history cannot show. With yesterday's games
  hidden it is right 60.8% of the time. On 262 team-games of the card, Dec 8-27, DailyFaceoff's 5 a.m. names were right 68%, our model 63%;
  the 27 names already confirmed at 5 a.m. were right 93%. The 73-75% others report is a choice between the goalies dressed that night,
  an easier question. What is left is news speed: getting confirmed names earlier, not guessing better from history.
  Study: `scripts/studies/starter_guess.py`, report `docs/starter_guess_report.md`.
- **D61. 2026-12-29, Ryne - The opening-line formula (edge search idea 11) is the live model, before its live test has passed.** "Merge everything and
  make this the current model. Then run it for the games today." This overrides two earlier rules: lines were never a model input (D4), and picks change only
  once an edge is verified (D60). Still paper only.
  (1) The card predicts tonight's closing moneyline and total with the frozen numbers (`scripts/studies/edge_frozen.json`) and bets at the best regulated US price
  when the value is above 1.5%. No backup-goalie check, at most one total per game.
  (2) The price on offer when the card runs stands in for the opener, as in the live test's rule. Checked on Dec 9-27 before going live (moneylines only, best US price, bar 1.5%): at 5 a.m.
  19 bets, CLV -1.1%, against -3.2% on 26 bets if the true opener is used; at our first look the day before 25 bets, +0.6%. **So the morning card has shown no edge; the gain was measured at
  the opener.** All of these are too few to be sure.
  (3) Records are kept apart by model. The score model's own play of this morning (ANA) stays in its record. Totals have their own log, `work/totals_log.parquet`; the dashboard does not read it yet.
  (4) The goalie watch still covers moneylines: it adds the score model's change in chance to the formula's number. Totals are not watched.
  (5) The live test of idea 11 goes on unchanged and is still what decides whether the edge is verified. The formula is not refitted.
  (6) "Merge everything" also brought in PR 10 (D57, D58): two failed goalie tests, switches off, no effect on picks.
  Found on the way: ESPN shows no odds to GitHub's machines on the West Coast (5 of 5 runs there blank, 4 of 4 in the centre and east fine; GitHub picks the machine). So tonight's
  prices come from The Odds API (DraftKings, one more credit a card), past prices are saved on Drive whenever a machine can see them, and `opener-log` saves nothing from a blind
  machine. The live test will miss some openers because of this. (The first fix, asking one game at a time, was a wrong diagnosis.)
- **D62. 2026-12-29, Claude's call under Ryne's "you make all decisions based on data" (D60) - Bets are placed when lines open, not on the morning of the game.** Written before any bet
  under this rule. Why: the formula gained 0.6% against the close at our first look the day before (25 bets) and lost 1.1% at 5 a.m. (19 bets); its tested gain is at the opener. Small samples, same direction.
  (1) *When.* Our odds log (Dec 8-28) shows the next day's games priced by 4:45 p.m. every day, never at 5:15 a.m., and once already at 1:24 p.m. So from the morning card on, `opener-log` looks at
  ESPN's free feed every 15 minutes until every game of the next game day has been priced by us. When a new price appears it starts the `card` job in `open` mode.
  (2) *One look per game.* A game after today is priced once, the first time DraftKings has both a moneyline and a total for it, with the frozen formula, the 1.5% bar and the best regulated US price at that
  moment. The look is saved in `work/opener_looks.parquet` whether or not it gives a bet. It is never priced again: no second chance at a better price, and **no new bets on game day**.
  A game we miss before game day gets no bet.
  (3) *What the formula sees.* The same inputs, plus the schedule between now and the game, so a team that plays the night before counts as tired as it did in the study. Last night's scores are filled in from the NHL
  feed; their expected goals are not there yet, so the ratings are a day older than at 5 a.m. Checked on 26 past games (Dec 13-20): identical predictions with the full tables, at most 0.15 points of win chance and
  0.006 goals apart without last night's expected goals; leaving the schedule out would have cost up to 3.6 points.
  (4) *Morning card.* Settles, lists the bets already made next to the market now, and refreshes the goalies and the score model's chance, so the goalie alerts (D50) still compare with the morning's goalies as before.
  (5) *Odds credits* (500 free a month): morning 2, closing snapshots 6, each look 2, at most 4 looks a day. At worst 16 a day, usually about 12. `opener_books` (up to 4 a day, never read by anything) stops.
  (6) *Judging it.* The live test of idea 11 is unchanged and still decides. Its bets are counted by its own script, so a cash-out alert never removes one there. Paper only.

- **D63. 2026-12-31, Ryne - A goalie alert needs a drop of 1 point or more.** Ryne picked "Alert at 1 point or more" over "Keep alerting on any drop". Changes D50 only: an alert is sent, and the bet
  leaves the record (D52), when a goalie change lowers our side's win chance by at least 1 percentage point; before, any drop at all did it. Why: 3 of the 9 alerts so far were wobbles of 0.1 (PHI 12-29),
  0.4 (NSH 12-28) and 0.7 (DAL 12-27) points; the other 6 were 2.4 to 4.6 points. Below the line the change still shows in the re-check file and the bet's `recheck_note`, and if the drop later reaches
  1 point the alert goes out then. It applies from the next re-check; alerts already sent stay as they are, so those three bets stay off the record.

- **D64. 2027-01-01, Ryne's routine "Model vs Pinnacle test" - Is the model or Pinnacle closer to real win rates, and
  should the model be blended toward the market? (rule written and committed before any number of this study was
  computed).** Known before writing: D49 (Dec 8-17), D56 (w = 0.164 against the opener on 4,510 games) and the Dec 28
  calibration check (slope 0.71, overconfident). No comparison with Pinnacle on Dec 18-31 has been run.
  **Data.** Every regular-season game Dec 8-31 2026 with a logged goalie projection (goalie_log), a final result and a
  Pinnacle price. Model = the pure rating model (D43: the card's price until Dec 28, and the ratings under every later
  model), rebuilt as in D49 (`rebuild_prices`, logged starters, only data dated before the game day), with the card's
  shrink (`p_late`). Pinnacle = Pinnacle's power no-vig home chance at the first snapshot on or after 10:00 UTC of the
  game's Central day (D49's open). A game whose snapshot has no Pinnacle price is dropped, not filled from other books.
  Winner = final result including overtime and shootouts, from work/results.parquet and raw/results_history.parquet
  (team_games goals miss the shootout goal).
  **Enough games:** 150 or more. Fewer = no verdict; the counts are reported and the next run tries again.
  **Bins (report only).** For each game take the side the model rates higher than Pinnacle; gap = model minus Pinnacle on
  that side. Bins 0-2, 2-4, 4-6 and 6+ points: games, mean model chance, mean Pinnacle chance, real win rate, and which
  mean is closer to the real rate.
  **Decision measure.** w = coefficient on logit(model) - logit(Pinnacle) in a logistic regression of the home win, with
  logit(Pinnacle) as a fixed offset and an intercept (as D56's w_result): the share of the model's disagreement with
  Pinnacle that the results back. 95% range by bootstrap over game days (2,000 draws, seed 64). Also reported: log loss
  of each, and the paired difference with its bootstrap range.
  **Verdict.** w's range entirely below 1 = **blending toward the market is warranted**; the weight to give the model is
  w, clamped to 0-1 (0 if the range is entirely below 0: the model adds nothing to Pinnacle). Range covering 1 = **not
  shown**. Entirely above 1 = **the model beats Pinnacle; no blend**.
  **Nothing changes from this study.** The card's live model since D61 is the opening-line formula, and a blend is Ryne's
  call. Report only: the same on Pinnacle's last price before the start.
- **D64 amendment, 2027-01-01, after the first run showed only game counts (no bin, w or log-loss number was computed).**
  First run: 154 model prices, 137 with an open and a result, 125 with a Pinnacle open: **no verdict** (fewer than 150).
  As written, Dec 8-31 can never reach 150 games, so the end date is dropped: the study uses every game from Dec 8 that
  has finished by the run (the routine asks for "games since Dec 8"). Everything else in D64 is unchanged. The next run
  of the routine (Jan 15) applies it.
