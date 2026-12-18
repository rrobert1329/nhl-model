# Why is our closing-line value negative? (D49, 2026-12-18)

**Short answer: the model's disagreements with Pinnacle's morning price are not an edge. On every game the card
priced (67 games, Dec 8-17), when the model disagreed with the morning price the closing price moved slightly further
away from the model, not toward it. Our plays' CLV (-3.2%) is the same as betting every side at random at the best US
price (-3.4%). That -3% is mostly the US books' margin over Pinnacle's no-vig price. The model is not adding
anything on top of it yet.**

The rules were written and committed before any number was computed (D49 and its amendment in `docs/decisions_log.md`).
Study: `scripts/studies/clv_diagnosis.py`.

## What was tested, and what it says

| Lead | Test (decided before running) | Result | Verdict |
|---|---|---|---|
| Does the model know something the market doesn't? | Slope of the market's move (open to close) on the model's gap (model minus open). Above 0 = the market moves toward us | -0.14 (95% range -0.25 to -0.03) | **Worse than nothing** |
| The Dec-Apr stretch (s_late 1.151) | Is the model more spread out than the closing price? Range entirely above 1 = a cause | 1.08 (0.97 to 1.19) | **Not a cause** (close call) |
| Too much carryover from last season in December | Correlation of (this season's xG share minus last season's) with model minus close | 0.13 (-0.08 to 0.34) | **Not a cause** |
| Betting only the biggest gaps (selection) | Report only: CLV by gap size, small / middle / big | -2.8% / -3.9% / -5.1% | The bigger the gap, the worse: gaps are mostly model error |
| Heavy favourites (Ryne's ask) | Report only: plays split by favourite and underdog | Favourites: 12 plays, 6 won, -3.16 units, CLV -3.1%. Underdogs: 6 plays, 2 won, -1.68 units, CLV -3.0% | CLV is the same for both. Favourites losing is mostly bad luck on 12 plays. The real problem is CLV across all plays |
| Blending toward the market | Not a test: the slope above is the most weight a blend should give the model | Below 0 | A blend would give the model about zero weight, so the card would make about no plays. A blend does not fix this |

## A bug we found on the way (fixed in this branch)

The 5:13 a.m. card has been pricing with data tables that **don't yet include last night's games**. The data job
finishes before the card starts, but the source hasn't posted those games by then. So a team on the second night of a
back-to-back was priced as rested, and its last result was missing. On 4 of 18 plays (DET Dec 12, LAK Dec 12, CBJ
Dec 13, BUF Dec 15) this put the model 6 to 8 points higher on our side than it would have been with full data.

- Test F (decided before running) did **not** show that this bug moved us further from the close on average (15
  back-to-back games). So it is a real bug, but it is not the main reason CLV is negative.
- Fix: each morning the card now checks last night's NHL final scores against the data. If a team's game is missing,
  the card makes no play on that team's game today and says so on the card. A re-run later in the day prices those
  games. A test covers it, and the whole suite passes (285 tests).

## Card change: none to the model

The only model change D49 allowed was turning the Dec-Apr stretch off (s_late 1.151 to 1.0). Test B fell just short on
the card's price, so **the model is unchanged**. Worth knowing: on game results, turning the stretch off scored better
in both checks: 2023-24 Dec-Apr log loss down 0.0011, and 2025-27 holdout Dec-Apr down 0.0020. The rule was not
loosened after seeing this. A new rule for it would have to be written first (D50) if Ryne wants it.

## Exploratory (seen after the rules, decides nothing)

- **Goalie projections were right only 93 of 146 times.** Unconfirmed DailyFaceoff picks were right 59 of 100,
  confirmed picks 18 of 20, and the fallback rule 16 of 26. The closing price knows the real starter. Our 5 a.m. price
  often doesn't. This is the clearest piece of information the market has that we lack, and it fits Test A: a model
  that is often working from the wrong goalie will see the market move away from it.
- On 14 plays CLV can't separate plays where we had the right goalies from plays where we didn't.

## What it means for the go-live test

The D44 go-live test (250+ plays, CLV above +1%) is doing its job: nothing here says go live. The fair question now is
whether a team-level model with a 5 a.m. goalie guess can beat Pinnacle at all. The most promising next steps, in
order:

1. Price the card later in the day, once starting goalies are confirmed and last night's games are in the data.
2. If Ryne wants it, write D50 to test turning the Dec-Apr stretch off on game results.
3. Keep paper logging. 67 games is a small sample, and these slopes will move.

## Limits

- 67 games and 18 plays. The Test A range is clearly below zero, but it rests on 10 days of games.
- The open is the first odds snapshot after 10:00 UTC on game day. The card's own snapshot came about an hour later.
- Prices were rebuilt with today's data tables cut to what the card saw. Small data corrections since then explain
  differences of up to 0.011.
- Neutral-site games were assumed absent (none in Dec 8-17).
