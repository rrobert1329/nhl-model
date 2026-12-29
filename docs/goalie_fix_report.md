# Goalie rating fix (D57)

**FAIL** by the rule written beforehand. Lower log loss is better. 2025-26 was not loaded.

| Version | Summer pull | Prior | New-goalie level | Memory | Score log loss, tuning | Check | Three-way, tuning | Check |
|---|---|---|---|---|---|---|---|---|
| today | 1 | 91 | 0 | 33 | 3.72600 | 3.79801 | 1.04078 | 1.02738 |
| only goalie_carry | 1 | 91 | 0 | 33 | 3.72600 | 3.79801 | 1.04078 | 1.02738 |
| only goalie_prior_xga | 1 | 140 | 0 | 33 | 3.72586 | 3.79785 | 1.04074 | 1.02734 |
| only goalie_new | 1 | 91 | -0.02 | 33 | 3.72594 | 3.79770 | 1.04078 | 1.02724 |
| only goalie_half_life | 1 | 91 | 0 | 33 | 3.72600 | 3.79801 | 1.04078 | 1.02738 |
| the fix | 1 | 140 | -0.02 | 33 | 3.72578 | 3.79750 | 1.04073 | 1.02719 |

Gain of the fix over today (score log loss per game, +/- one standard error):

- Tuning: +0.00022 (+/- 0.00018), 9,576 games
- Check: +0.00051 (+/- 0.00035), 2,624 games
- Tuning, a team's first 20 games: +0.00018 (+/- 0.00030), 2,558 games
- Check, first 20 games: +0.00132 (+/- 0.00060), 660 games
- Tuning, a first-season goalie starts: +0.00114 (+/- 0.00091), 789 games
- Check, a first-season goalie starts: +0.00566 (+/- 0.00343), 83 games
- Season 2015: +0.00040 (+/- 0.00053), 1,230 games
- Season 2016: +0.00040 (+/- 0.00046), 1,230 games
- Season 2017: -0.00021 (+/- 0.00049), 1,271 games
- Season 2018: +0.00065 (+/- 0.00049), 1,271 games
- Season 2019: +0.00034 (+/- 0.00048), 1,082 games
- Season 2020: +0.00050 (+/- 0.00065), 868 games
- Season 2021: +0.00004 (+/- 0.00054), 1,312 games
- Season 2022: -0.00023 (+/- 0.00051), 1,312 games
- Season 2023: +0.00131 (+/- 0.00049), 1,312 games
- Season 2024: -0.00030 (+/- 0.00050), 1,312 games

Ten best grid points (score.json as it is, tuning):

- pull 1, prior 140, new -0.02, memory 33: 3.72583
- pull 1, prior 140, new -0.04, memory 33: 3.72587
- pull 0.75, prior 140, new -0.02, memory 33: 3.72588
- pull 1, prior 140, new 0, memory 33: 3.72588
- pull 0.75, prior 140, new -0.02, memory 65: 3.72591
- pull 0.75, prior 140, new -0.04, memory 33: 3.72592
- pull 0.75, prior 140, new -0.04, memory 65: 3.72593
- pull 0.75, prior 140, new 0, memory 33: 3.72594
- pull 1, prior 91, new -0.02, memory 33: 3.72595
- pull 0.5, prior 140, new -0.02, memory 65: 3.72595

Refitted score.json numbers: today: 1.008, 0.589, 0.701, 0.971; the fix: 1.005, 0.618, 0.720, 0.994
