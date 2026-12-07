# NHL daily card: process

Written 2026-12-04 from decisions D1-D14 (`docs/decisions_log.md`; some are Claude's calls, marked there and below). If this file and the design doc disagree,
this file wins (D13). Parts not built yet say so; each phase fills in its part.

## 1. Purpose

Predict each NHL game's final-score distribution from hockey data alone, turn it into fair prices for moneyline,
puck line and total, and have a card ready early morning on game day at or near the opening lines. Success is
measured mainly by closing-line value (CLV) and by whether lines move toward the model after a bet (D5).

## 2. Ground rules

- **Betting lines are never model inputs.** Lines are only for comparison and logging, never to build the prediction. A model anchored to the market can't beat it (D4, Ryne's decision).
- A data pull that comes back short must stop the card, never pass silently (`CHECKS.md`).
- A card that is only ready after the line has moved counts as a failure (D6).
- This playbook is the single source of truth (D13): no rule lives only in chat or memory.

## 3. Daily timeline (Central time)

Times are Claude's call, not yet confirmed by Ryne (D14).

1. ~4:30 AM - GitHub Action pulls last night's results and MoneyPuck updates, runs the data checks, refits team ratings.
2. ~5:30 AM - pull probable goalies and lineup news; pull a morning odds snapshot (one Odds API call).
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
5. `nhl/engine/simulate.py` plays the game **minute by minute** thousands of times (pulled goalies, score effects,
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

Not built yet (phase 5).

## 8. Definition of done

Not built yet (phase 5).

## 9. Edge cases

Not built yet (phase 5; add cases as they appear).
