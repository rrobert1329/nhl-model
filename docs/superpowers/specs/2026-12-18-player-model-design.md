# Player-based model: design plan (2026-12-18)

Why: the team-only engine cannot see summer trades or who is dressed tonight. In December about half of a team's
starting rating is still last season's team rating (D45 audit), and missing top skaters move the market about
1.5 points per top player (D46). This plan adds player knowledge in two small layers on top of the current engine.
Nothing is thrown away: with both layers switched off the new code gives exactly today's numbers.

## Data (all public, already reachable)
- **Player history:** MoneyPuck season skater files (`moneypuck.com/moneypuck/playerData/seasonSummary/<year>/regular/skaters.csv`),
  rows with `situation == 5on5`: ice time (`icetime`, seconds) and what happened while the player was on the ice
  (`OnIce_F_scoreVenueAdjustedxGoals`, `OnIce_A_scoreVenueAdjustedxGoals`). Seasons 2008 to now. MoneyPuck is credited in the README.
- **Who dressed, and for how long:** NHL box scores (`api-web.nhle.com/v1/gamecenter/<id>/boxscore`), one per game, 2015 to now.
  These also give each game's starting goalie, so the big shot files are not needed for this study.
- Data stays out of git (`data/`, git-ignored; real copy on Drive).

## Layer 1: a roster-based starting rating (answers "regress each player")
1. **One number per player per season going in.** For a player, look at the three seasons before the one being
   predicted, weighting them 1, 0.6, 0.36 (older fades). Compare what happened while he was on the ice with what a
   league-average skater would have seen in the same minutes: a for-ratio and an against-ratio (1.00 = average).
2. **Regress by sample size.** `rating = (M x observed + K x 1.00) / (M + K)`, M = his weighted 5-on-5 minutes,
   K = minutes of "average" added (K is searched: 300, 900 or 2700). Little ice time stays near average; a lot moves toward his own record.
   A rookie or a newcomer with no history gets exactly 1.00 (league average), as Ryne asked.
3. **Add up the roster.** A team's roster rating = ice-time-weighted average of its skaters' ratings, using the lineup
   of its first game of the season (known on game day). A traded star takes his rating with him.
4. **Use it as the season's starting point.** Today the engine starts a team from last season's team rating. New rule:
   `start = (1 - lambda) x today's start + lambda x league average x roster rating`. lambda is searched (0, .25, .5, .75, 1);
   lambda = 0 is today's model. The team's own results still take over game by game as before (that is the "coaching and system" layer).
5. Goalies stay on their own track, unchanged.

## Layer 2: tonight's lineup (answers "first, second, third lines")
- `net rating = for-ratio - against-ratio` per player. A lineup's value = sum over its skaters of
  (ice-time share x net rating). Compare tonight's lineup with the team's usual lineup (its last 10 games).
- Tonight's expected goals are multiplied by `exp(beta x difference)` for the team and `exp(-beta x difference)` for the opponent, same as the existing
  back-to-back adjustment. beta is searched (0, .5, 1, 2); beta = 0 is today's model.
- Two versions of "tonight's lineup": **actual** (who really dressed; a best case, it knows late scratches) and
  **projected** (the previous game's lineup; all we can know without a lineup feed). The projected one is the honest result.

## Known limits (written now, not discovered later)
- No age curves. Skater ratings are 5-on-5 only; power play and penalty kill stay in the team layer.
- A player's rating is fixed for the season from past seasons. Current-season form reaches the model through the
  team ratings, as now. Per-player in-season updating (rookies moving fast to this year's numbers) needs per-game
  on-ice numbers that box scores do not hold; that is phase 2.
- On-ice numbers include teammates and coaching. This is a rating, not a causal effect.
- The card has no live lineup feed (DailyFaceoff is read for goalies only), so Layer 2 can be backtested but not used live without new work.

## How it is judged
The pass bar, the grids and the data split are fixed in D47 (decisions log), committed before any backtest number is looked at.
