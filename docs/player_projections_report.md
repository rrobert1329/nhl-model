# Player projections, second try (D49): result

**Answer: the player layer helps a little, but not enough to pass the rule written beforehand. The card does not change.**

- On the tuning games (2015-2022) the best setting lowered log loss by 0.00010. The rule asked for 0.00050. So it is
  dropped (D25 keep rule).
- It did not hurt anywhere: the check seasons (2023-24) improved by 0.00023, and the final grade on 2025-26 and this
  season to date improved by 0.00025 (with the D43 shrink). Every one of those is a small gain, about a fifth of what
  counts.
- The settings that worked best all fade the player part out fast (k = 10 games): the players matter in October and
  November, before the team ratings have settled. A constant player weight (k = 0) was always worse than today's model.
- Using the real lineups (known only after the game) instead of the projected ones gained about the same. So better
  lineup news in the morning would not have changed the answer.
- Log loss is a score for probability forecasts: lower is better; 0.693 is a coin flip.

What it means: a careful player layer, built the way the research suggests, adds only a hair over our team ratings.
That matches the reference doc ("no public evidence roster models beat team-level"). The best remaining use is the
first month of a season, where the gain is biggest (Oct-Nov log loss 0.6768 -> 0.6760 on 2015-2024).

How it ran: GitHub Actions run 50411956624 (study.yml, `player_proj`), on data pulled from Drive. Box scores: all
fetched. Birth dates: 3106 of 3106 skaters. 700 team-games had no player rate (mostly season openers before any box
score) and used the team rating alone.

The full printed report from the run follows.

---

# Player projections, second try (D49)

Box scores that could not be fetched: 0.

## Fitted on 2008-2022 only

- Aging, yearly change in log 5-on-5 attack at 21/25/29/33: +0.005, -0.007, -0.014, -0.017
- Aging, yearly change in log 5-on-5 defence (xG against) at 21/25/29/33: -0.002, +0.003, +0.004, +0.002
- Newcomer prior (for ratio, against ratio): D all: 0.899, 0.986; D es: 0.974, 1.030; D pk: 1.059, 0.995; D pp: 0.904, 0.972; F all: 0.921, 0.919; F es: 0.954, 0.997; F pk: 1.015, 1.011; F pp: 0.911, 0.999
- Skaters with a birth date: 3106; box-score lineups: 13993 games.

- projected: games with no player rate for a side: 700
- actual: games with no player rate for a side: 700

## projected lineups (tuning 2015-2022, check 2023-2024)

```
               tuning    check
K    w0   k                   
500  0.25 10  0.66531  0.66081
     0.50 10  0.66532  0.66076
1500 0.25 10  0.66535  0.66072
500  0.25 30  0.66538  0.66079
1500 0.50 10  0.66543  0.66064
500  0.75 10  0.66543  0.66089
1500 0.25 30  0.66546  0.66067
500  0.50 30  0.66561  0.66095
1500 0.75 10  0.66564  0.66081
500  1.00 10  0.66565  0.66120
1500 0.50 30  0.66584  0.66086
500  0.25 0   0.66588  0.66116
```

- Today's model: tuning 0.66541, check 0.66104.
- Best: K 500, w0 0.25, k 10: tuning 0.66531 (gain +0.00010), check 0.66081 (change -0.00023).
- Keep rule (gain >= 0.0005, check not worse by more than 0.0005): **DROPPED**.

## actual lineups (tuning 2015-2022, check 2023-2024) (report only)

```
               tuning    check
K    w0   k                   
500  0.50 10  0.66530  0.66071
     0.25 10  0.66530  0.66079
1500 0.25 10  0.66534  0.66070
500  0.25 30  0.66536  0.66073
     0.75 10  0.66540  0.66081
1500 0.50 10  0.66541  0.66060
     0.25 30  0.66545  0.66063
500  0.50 30  0.66556  0.66084
     1.00 10  0.66560  0.66109
1500 0.75 10  0.66562  0.66075
     0.50 30  0.66581  0.66078
500  0.25 0   0.66584  0.66102
```

- Today's model: tuning 0.66541, check 0.66104.
- Best: K 500, w0 0.5, k 10: tuning 0.66530 (gain +0.00011), check 0.66071 (change -0.00034).
- Keep rule (gain >= 0.0005, check not worse by more than 0.0005): **DROPPED**.

## Report only: where does the gain sit? (2015-2024, no shrink)

```
                         n      all  oct_nov  dec_apr    slope  slope_low  slope_high
model                                                                                
today's model        12200  0.66447  0.67675  0.65984  1.01377    0.93035     1.09720
+ players projected  12200  0.66434  0.67595  0.65997  1.05390    0.96746     1.14033
+ players actual     12200  0.66431  0.67541  0.66012  1.09493    1.00537     1.18449
```

## Final grade: 2025-26 and 2026-27 to date (graded once)

Games graded: 1793 (results through 2026-12-06).

```
                                                               n      all  oct_nov  dec_apr    slope  slope_low  slope_high
model                                      probabilities                                                                   
today's model                              no shrink        1793  0.67923  0.67519  0.68273  0.79443    0.57430     1.01457
                                           with D43 shrink  1793  0.68020  0.67484  0.68484  0.77528    0.55442     0.99613
+ players projected (K 500, w0 0.25, k 10) no shrink        1793  0.67880  0.67445  0.68257  0.83354    0.60315     1.06392
                                           with D43 shrink  1793  0.67995  0.67470  0.68449  0.80400    0.57442     1.03359
+ players actual (K 500, w0 0.5, k 10)     no shrink        1793  0.67850  0.67396  0.68243  0.87391    0.63275     1.11507
                                           with D43 shrink  1793  0.67979  0.67472  0.68418  0.83295    0.59431     1.07158
```

- Today's model 0.68020; projected-lineup player model 0.67995 (change -0.00025), D43 shrink on both.
- Card switch rule (projected kept AND graded loss not worse by more than 0.0005): **DO NOT SWITCH**.

Whole study: 38.2 minutes.
