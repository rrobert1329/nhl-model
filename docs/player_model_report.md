# Player-based model: what we built and what the backtest says (2026-12-18)

**Short answer: the player layers did not make the model better at predicting winners, so the card model is unchanged.**
Rules were written and committed before any run (D47, D48 in `docs/decisions_log.md`). Design: `docs/superpowers/specs/2026-12-18-player-model-design.md`.

## What was built (all switched off by default, so today's numbers are unchanged)
- `nhl/players.py`: a rating for each skater from the three seasons before (older seasons count less), pulled toward
  league average by how many minutes he played; a roster rating for a team's season start; a lineup difference for tonight.
- Two small hooks in `nhl/engine/ratings.py` (`roster_lambda`, `lineup_beta`; 0 = off).
- Studies: `scripts/studies/player_model.py` (D47) and `scripts/studies/lineup_absence.py` (D48). 12 new tests; whole suite passes.
- Data pulled (not in git): 14,062 NHL box scores 2015 to now, MoneyPuck skater files 2008 to now.

## Results (log loss: lower is better; today's model is 0.66541 on 2015-2022, 0.66104 on 2023-2024, 0.68020 on 2025-26 and 2026-27 to date)
| Piece | Best setting | 2015-22 change | 2023-24 change | Verdict (bar: gain 0.0005 and check not worse by 0.0005) |
|---|---|---|---|---|
| Layer 1: start the season from the roster, not last year's team rating | 25% roster weight | worse by 0.0001 | better by 0.0002 | Dropped. More roster weight only hurt (100% roster: worse by 0.0017) |
| Layer 2: tonight's lineup, using player ratings (actual lineup) | smallest weight tried | worse | no change | Dropped. Wrong sign, see below |
| Layer 2: same, with last game's lineup as the projection | weight 1 | better by 0.0001 | better by 0.0006 | Dropped (tuning gain too small) |
| Exploratory: share of the usual top-10 skaters missing (actual lineup) | weight 0.2 | better by 0.00047 | better by 0.0006 | Dropped, missed the bar by 0.00003 |
| Exploratory: same with the projected lineup | weight 0.2 | better by 0.0003 | worse by 0.0004 | Dropped |

On the locked seasons (graded once, D43 shrink on for every model) nothing moved: 0.68020 today, 0.68026 and 0.68031 for the two
absence versions, 0.68123 for ratings-based actual lineups. The card switch rule needed Layer 1 kept, so **the card stays as it is**.

## What we learned
1. **Team carryover is hard to beat with a roster.** Replacing last year's team rating with a roster rating built from
   players' past seasons did no better. In this version, summer moves are not what the model is missing.
2. **Player ratings made lineups look worse than they are.** Rating a replacement as "average" makes losing a below-average
   depth skater look like an improvement. A plain count of how much of the usual top-10 ice time is missing has the right
   sign (home team depleted: 0.06 goal margin; away team depleted: 0.46; neither: 0.25).
3. **Lineups are real but small for results.** The best absence version improves the 2015-2024 log loss by about 0.0005 and nothing on the newest
   games. The D46 market result (missing top skaters move the price) is a different question from this one.
4. **None of this speaks to the CLV problem directly.** Log loss against results cannot show whether the model beats the
   market. These tests say the player layers do not fix the model's results; they do not say the market is wrong to price players.

## Limits
- No age curves; 5-on-5 on-ice numbers include teammates and coaching; a player's rating is fixed for the season (no in-season
  update for rookies, which needs per-game on-ice data we do not have: phase 2).
- Layer 2 cannot run live: the card has no lineup feed.
- The roster prior uses each team's first game's lineup of the season; a star hurt in the opener is missed.
- The D48 variant is exploratory: its sign was seen before its rule was written (disclosed in D48).
