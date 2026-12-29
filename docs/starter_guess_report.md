# Predicting the starting goalie (D58)

| Season | Team-games | Fallback right | New model right | New model log loss |
|---|---|---|---|---|
| 2023 | 2,624 | 65.4% | 66.8% | 0.7582 |
| 2024 | 2,624 | 67.0% | 69.1% | 0.7329 |
| 2025 | 2,624 | 64.5% | 66.4% | 0.7380 |
| 2026 | 1,236 | 62.4% | 63.6% | 0.7557 |

**Step A FAIL**: build seasons, 66.2% to 67.9%.

With yesterday hidden, 2023 on: 60.8% (all known: 66.9%).

| Chance given | Goalies | Started |
|---|---|---|
| 2% | 13,756 | 2% |
| 20% | 5,933 | 20% |
| 40% | 5,101 | 41% |
| 60% | 4,439 | 62% |
| 78% | 3,232 | 76% |
| 93% | 384 | 87% |

Weights: share10 0.63, faded40 1.19, last -0.41, last_two -0.30, yesterday -2.65, log_rest -0.66, idle10 -1.30, tomorrow_share -0.64, quality 5.28, other -3.92, other_early 1.40

- Card names, all: 262 team-games; card 68%, new model 63%, fallback 63%
- Card names, unconfirmed DailyFaceoff: 209 team-games; card 66%, new model 63%, fallback 63%
- Card names, confirmed: 27 team-games; card 93%, new model 67%, fallback 63%
