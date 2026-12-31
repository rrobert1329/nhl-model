# NHL daily card: process

Written 2026-12-04 from decisions D1-D14 (`docs/decisions_log.md`; some are Claude's calls, marked there and below). If this file and the design doc disagree,
this file wins (D13). Parts not built yet say so; each phase fills in its part.

## 1. Purpose

Predict each NHL game's final-score distribution from hockey data alone, turn it into fair prices for moneyline,
puck line and total, and bet at or near the opening lines (since D62: when they appear, usually the day before the game). Success is
measured mainly by closing-line value (CLV) and by whether lines move toward the model after a bet (D5).

## 2. Ground rules

- **Betting lines are never a model input for the score model and the ratings** (D4). The live card is the exception since D61, Ryne's decision: the opening-line formula uses past and current lines on purpose.
- A data pull that comes back short must stop the card, never pass silently (`CHECKS.md`).
- A card that is only ready after the line has moved counts as a failure (D6).
- This playbook is the single source of truth (D13): no rule lives only in chat or memory.

## 3. Daily timeline (Central time)

Times are Claude's call, not yet confirmed by Ryne (D14).

0. Since D62 the bets are made the day before, when the lines open: see "Daily card" below, which wins over steps 3 and 4 here.
1. ~4:30 AM - GitHub Action pulls last night's results and MoneyPuck updates, runs the data checks, refits team ratings.
2. ~5:15 AM - (see Daily card below) pull probable goalies; pull a morning odds snapshot.
3. ~6:00 AM - the model prices every game; the card is written with plays where model and book differ enough.
4. Ryne bets early morning.
5. 6 PM - the existing closing-line snapshot (keep the Apps Script or move it into the repo; builder's choice).
6. Next morning - settle results, compute CLV, update the tally.

## 4. Goalies and lineups

- The starting goalie is a **required input** (D8). Each morning record the projected starter and how sure the source
  is: confirmed / likely / unknown.
- Track how often the morning projection turns out wrong (`goalie_log`). If morning goalie/lineup projections prove
  unreliable, betting time shifts later (D6). The decision is data-driven, not by hand.
- A couple of **buybacks** when a lineup changes dramatically are acceptable (D7). A buyback is logged as its own
  bet, linked to the original, with the reason.

## 5. Plays and stakes

- **Stake:** flat 1 unit per play until edge size is proven to matter (D10, Claude's call).
- **Markets:** the engine prices moneyline, puck line and total from day one. Moneyline is live first; puck line and
  totals are shadow-tracked until the backtest shows the overtime and empty-net handling is calibrated (D11, Claude's call).
- **Books:** Ryne bets at several books. The bet log records the book and line actually bet; the card shows the
  model's fair price against the best available line in the morning snapshot; CLV is measured against the close at the
  book bet (D12, Claude's call).

## 6. Inputs

Goalie and odds inputs: not built yet (phases 4-5). The engine (phase 2) is built; how it works:

### How the engine works

1. `nhl/engine/games.py` builds the **game table**: one row per regular-season game with the final score, rest days,
   back-to-backs, travel, time-zone jumps and the starting goalies. It supplies the schedule, the conditions (home,
   back-to-back, neutral site) and the starters.
2. `nhl/engine/ratings.py` builds the **ratings** (attack and defence for every team, and every goalie) from
   `team_games` and `goalie_games`, the per-team and per-goalie results of each game. The game table does not feed
   the ratings numbers; it says who plays, where and on what rest. A game is rated using only games played on
   earlier dates. Settings live in `nhl/params/ratings.json`.
3. The ratings give each side's **expected goals per 60 minutes** for a game.
4. The ratings count empty-net goals, and the simulator adds its own. So `remove_en` first takes the average
   empty-net amount (`en_offset` in `nhl/params/sim.json`) off each side's expected goals.
5. **The card's win chance (since D55)** comes from `nhl/engine/scoretable.py`, not the simulator. It takes the same expected
   goals, pulls the total and the gap between the teams toward the league's usual values, and works out one table with
   the chance of every score after 60 minutes. Win chance = chance ahead after 60 + chance tied x chance to win in overtime
   or the shootout. Settings: `nhl/params/score.json`. It failed one of its four tests (too few ties, D54); Ryne
   took it live on paper knowing that. Moneyline only: no totals or puck line plays.
   `nhl/engine/simulate.py` (the card's model until then, still used by the older studies below) plays the game **minute by minute** thousands of times (pulled goalies, score effects,
   overtime, shootout). Its late-game numbers are in `nhl/params/sim.json`.
6. Outputs per game: the chance of every final score (0 to 10+ goals each), home win, overtime, puck line and an
   empty-net goal.
7. `scripts/studies/history_run.py` runs this for every game 2015-2024 and writes `history_predictions.parquet`
   (Drive `work/`) plus a realism report. In it `home_xg`/`away_xg` are the ratings' expected goals (empty-net
   goals included) and `home_xg_sim`/`away_xg_sim` are what the simulator was fed (minus the offset, floor 0.5 per 60). Totals come from the simulated score grid. Phase 3 grades that file.
8. **Seasons rule (D21):** warm-up 2008-2014, tune 2015-2022, check 2023-2024. Season 2025 (2025-26) is locked: the
   code refuses to predict it unless a study unlocks it on purpose (D42: Phase 3's one official scoring run only).
9. **Phase 3 grade (D42):** `scripts/studies/score_holdout.py` grades the home-win chance only (overtime, puck line,
   totals and exact scores are shown as "not graded, known biased", D41). Baselines: home rate (2015-2022 home win
   rate for every game) and frozen ratings (earlier seasons only, no in-season updates). Rule 1: on 2025-26 alone the
   model's log loss is lower than both, and better in at least 95% of 10,000 paired bootstrap resamples. Rule 2:
   calibration slope interval contains 1 and |level z| <= 1.96 on 2023-2025 pooled. A failed grade allows one retune
   (D42), judged on 2026-27 to date. Report on Drive `results/score_holdout_<time>/report.md`.

## 7. Steps

See "Daily card" above: `daily-data`, then `card`, then three `close` snapshots.

## 8. Definition of done

A card file for today is on Drive, the three logs are updated, and the card lists every warning.

## 9. Edge cases

Add cases as they appear.

## Daily card (built, D44)

**What runs, and when (Central, standard time; GitHub uses UTC, so in summer each job lands an hour later on the clock):**

| Time | Job | What it does |
|---|---|---|
| 4:27 a.m. | `daily-data` | downloads and checks the NHL data (see CHECKS.md). A BLOCK here means no card. |
| about 5:15 a.m., right after the data job | `card` | settles, reads the projected goalies, writes the card with the bets already made and the market now, then starts `opener-log`. It adds no bets (D62). |
| Every 15 min from then until the next game day is priced | `opener-log` | watches ESPN's free feed for new opening lines and starts the `card` job in `open` mode when one appears (D62). |
| When lines open, the day before (seen between early morning and 4:45 p.m.) | `card`, mode `open` | prices each new game once with the formula, logs the paper bets, writes `cards/opening_<date>.md`. At most 4 looks a day. |
| 4:43 p.m., 6:43 p.m. and 8:43 p.m. | `close` | saves an odds snapshot (one lands before the 6:00, 7:00 and 9:00 p.m. starts). A game's closing line is the last snapshot before it starts. |
| Every 30 min, 10:08 a.m. to 8:38 p.m. | `goalie-watch` | goalie re-check (D50): if a play's starting goalie changed since the morning, `cards/recheck_<date>.md` and the play's `recheck_note` show the new model chance and EV; if the change lowers our side's chance by 1 point or more (D63), an `ALERT:` line goes to Ryne's phone through the Claude app (once per goalie state). Each open play's goalie at the last check before puck drop is kept (`goalie_close`, `opp_goalie_close`, `goalie_close_confirmed`, `goalie_checked_at`). |

These jobs are started by two Claude scheduled tasks, "NHL morning card" (5:13 a.m.: data job, then card job, then a phone summary) and "NHL closing-line snapshots", because GitHub's own schedule runs hours late (D44 amendment 2).

The next morning's `card` run settles yesterday's plays and works out closing-line value (CLV: did the price move our way after we bet). If the close is not later than the bet's own snapshot, CLV is left blank with a note, and averages skip it. A bet whose goalie alert suggested a cashout (`alert_sent` is filled in the bet log) is left out of the record, CLV averages and the go-live test, but its row stays in the log (D52).

**Cash-out record (D53).** `work/nhl_cashouts.csv` on Drive lists every bet a goalie alert told Ryne to cash out: the goalie change, the model chance and EV before and after (at the first alert), whether the new goalie was confirmed or the news reversed by the last check, and what the bet would have won or lost if held. `saved_units` = profit from cashing out minus profit from holding, so above 0 means cashing out helped. The cash-out profit is the price Ryne logged with the `cashout` workflow; without one it is an estimate, the bet's fair value at the closing odds (a sportsbook usually pays a bit less). The card's "Yesterday" section gives the running total. It never touches the main record.
 Each settled play records whether its close came from Pinnacle or the median of books.

**The rules in plain words (D44):**
- Goalies: the starting-goalie page on DailyFaceoff. If a team is missing, we use the goalie with the most starts in the team's last 10 games (or the other goalie if he started yesterday). Morning goalies are "unconfirmed"; the card says so.
- The fair price is Pinnacle's price with the bookmaker's margin removed (median of all books if Pinnacle is missing). The bet price is the best one across regulated US books Ryne can legally use in Louisiana (DraftKings, FanDuel, BetMGM, Caesars, BetRivers, ESPN Bet, Fanatics, Hard Rock Bet, Bally Bet); offshore books never set the best price (D44 amendment).
- The bet log's `model` column says which model made each pick: "opening-line formula" since D61, "score model" for D55 to D61, "simulator" before. Their records are kept apart.
- The card's "Model %" is where the opening-line formula expects the fair chance to close (D61): DraftKings' price when we first saw it (one look per game, D62), moved by what past lines, past line moves, the score model, rest and missing regulars predict. Totals work the same way, in goals. If under 90% of the season's past games have saved prices there are no plays.
- A play needs expected value (EV) above 1.5%, for every price, moneyline or total (D61; before that 3% and 5%). EV = model chance x decimal price - 1. At most one total per game.
- Every game that clears its bar is a play (no daily limit, D44 amendment 3), listed highest EV first. The formula does not use tonight's goalie, so the backup-goalie check is gone (D61); the goalie watch still alerts on moneyline plays, using the score model's change. It does not cover totals.
- While paper logging, every play is a flat 1-unit bet. Quarter Kelly is still logged in the bet log, only to compare later; real-money staking is a new decision when the go-live test is passed.
- A hand re-run of the card never prices or re-logs a game that has started: its logged goalies and plays stay as they were.

**How to read the card** (`cards/card_<date>.md` on Drive): the top lines list warnings. Then each game shows both goalies (confirmed or not), the model's chance, the fair price, the best price and the EV. "PLAY" rows are the bets. No PLAY rows is a normal result.

**Paper only.** Plays are logged, not bet with money. Go-live test (written before any card existed): at least 250 paper plays over at least two months, average CLV against Pinnacle's no-vig close above +1% with p < 0.05, at least 55% of plays beating the close, and positive for both favourites and underdogs. Only plays made by the live model count, so a new model starts from zero (D55). Ryne decides to go live. If CLV is zero or below after 300 plays, the model is reworked.

**When a goalie changes.** The goalie watch re-prices the bet and sends the alert (D50). Re-running the `card` workflow by hand refreshes the card but never adds or changes a bet (D62).

