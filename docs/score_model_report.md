# Score-first model: result (D54), 2026-12-28

**Verdict on the 2025-26 holdout: FAIL, on one test of four.** The new model predicts scores, totals and winners better
than today's model on that season, but it expected 22.2% of games to be tied after 60 minutes and 24.8% were. By the rule
written beforehand that is a fail, so it is not proposed for the card. The card is unchanged.

## What it is

One table per game: the chance of every score after 60 minutes. Moneyline, puck line and total are sums of cells of that
table, so they cannot disagree. Win chance = chance ahead after 60 + chance tied x chance to win after that. The second
part is today's simple overtime and shootout rule, kept as a stand-in. Totals need no overtime model, because a tied game
always ends with exactly one more goal. Betting lines are not an input anywhere.

The table uses the simulator's rules but adds the chances up exactly instead of playing 10,000 random copies. With every
new setting off it gives the same answers as today's simulator (checked by a test).

## The holdout, scored once

**Log loss** measures how much chance the model gave to what really happened. Lower is better.

| 2025-26, 1,312 games | New model | Today | Every game gets average scores |
|---|---|---|---|
| 60-minute score log loss | **3.7604** | 3.7692 | 3.7871 |
| Home / tie / away after 60, log loss | **1.0703** | 1.0768 | |
| Moneyline log loss | **0.6870** | 0.6897 (live card) | |
| Moneyline slope (1 = honest, below 1 = overconfident) | 0.66 (0.37 to 0.96) | 0.56 (0.31 to 0.81) | |
| Over 5.5 slope | 1.30 (0.54 to 2.06) | 0.79 (0.34 to 1.24) | |
| Over 6.5 slope | 1.21 (0.46 to 1.96) | 0.74 (0.29 to 1.18) | |

| Test written beforehand | Result |
|---|---|
| Score log loss beats today's table and the average table | pass (better in 99.2% of resamples) |
| Totals honest at 5.5 and 6.5 | pass |
| Moneyline not worse than the live card | pass |
| Regulation ties honest | **FAIL**: 24.8% real, 22.2% model, z 2.30 (limit 1.96) |

The moneyline is still overconfident on this season; that was not one of the four tests.

**2026-27 to Dec 6, information only, 481 games:** the new model was slightly *worse* than today's: score log loss 3.7935
vs 3.7890, moneyline 0.6580 vs 0.6552. The range on the score gap (-0.018 to +0.009) says this could be luck either way.
Ties were 20.8% real against 22.1% model.

**How fresh the holdout was.** Nothing here was fitted on 2025-26. It was not untouched, though: its win chances were
graded in December (D42, D43) and reused in D45, D49 and the Dec 28 calibration check, and the separate score-accuracy
check scored today's model and two similar fixes on it before Ryne named it the holdout. This build knew that check's headline
before fitting.

## What each piece did

Fitted on 2015-16 to 2022-23, checked on 2023-24 and 2024-25. Each row adds one piece to those kept above it.

| Piece | Setting | Score log loss, fit seasons | Check seasons | Verdict |
|---|---|---|---|---|
| Today's rules | | 3.73510 | 3.80741 | |
| Late-game scoring measured by time band and by deficit | measured | 3.73062 | 3.80349 | kept |
| Empty-net goals not bunched together | measured | 3.72991 | 3.80295 | kept |
| Ties after 60 minutes made more likely | x1.088 | 3.72930 | 3.80320 | kept |
| Totals pulled toward the league average | keep 59% of the lean | 3.72677 | 3.80059 | kept |
| Rating uncertainty (wider spreads early in a season) | best size: none | 3.72677 | 3.80059 | **dropped** |
| Gap between the teams pulled toward the usual home edge | keep 70% in Oct-Nov, 97% after | 3.72600 | 3.79801 | kept |

- **Biggest gain: late-game scoring.** Tied teams slow down a lot: 6% below normal in minutes 41-55 and 23% below in the
  last five. The old model used one number for the whole game.
- **Rating uncertainty made scores worse at every size tried,** and worse the bigger it was. The model's spread was already
  wide enough. Pulling the team gap in during October and November does the job it was meant to do.

## Reality check

| | Real 2015-22 | Model | Real 2023-24 | Model |
|---|---|---|---|---|
| Tied after 60 minutes | 22.6% | 22.6% | 20.7% | 21.7% |
| Late empty-net goal by the leader | 27.4% | 24.3% | 32.2% | 25.0% |
| Average 60-minute total | 5.72 | 5.72 | 5.95 | 6.08 |
| Won by exactly 1 in regulation | 20.0% | 22.1% | 17.5% | 21.0% |

"2023-24" here means the two check seasons, 2023-24 and 2024-25. **Late empty-net goals are still too rare**, and the gap has
grown since 2023. That mostly affects puck lines: the model gives too many one-goal wins, so do not use its -1.5 prices.

## Against the closing line (yardstick only)

The closing moneyline and total are turned into the expected goals that explain them, then scored in the same way.

| Season | Games | Average scores | Today | New | Closing line |
|---|---|---|---|---|---|
| 2023-24 | 1,312 | 3.8381 | 3.8082 | 3.7964 | 3.7915 |
| 2024-25 | 1,312 | 3.8259 | 3.8066 | 3.7997 | 3.7951 |
| 2025-26 | 1,312 | 3.7871 | 3.7692 | 3.7604 | 3.7590 |
| 2026-27 to Dec 6 | 481 | 3.8740 | 3.7890 | 3.7935 | 3.7848 |
| **All** | 4,417 | 3.8232 | 3.7941 | 3.7864 | 3.7822 |

From "every game is average" to the closing line, today's model covers 71% of the distance and the new one 90%. The closing line is still
better overall (by 0.0042, range 0.0001 to 0.0082), and its moneyline is too (0.6636 vs 0.6680). So this is a better
score model, not evidence of a betting edge. 2023-24 and 2024-25 helped decide which pieces to keep, so they flatter the
new model a little. Closing lines are from ESPN's archive; no three-way regulation lines were available, so the
comparison uses the full-game moneyline and total.

## Not done

- No overtime or shootout model (Ryne: keep it simple for now).
- Nothing is wired into the daily card.
- The late-game numbers are measured on 2015-16 to 2022-23. Teams now give up more empty-net goals, so re-measuring on
  recent seasons is the first thing to try, with its own rule and judged on games not yet played.
