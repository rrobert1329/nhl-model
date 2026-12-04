# Proof: checks a run or card must pass

A check only counts if its evidence lives outside the thing it checks. **Block** = exit code 1, no outputs replaced,
no card. **Warn** = the run continues and the warning is written to the report. The list is Claude's call, not yet
confirmed by Ryne (D9); it mirrors `cbb-model`.

## Block (no card)

| Check | Built |
|---|---|
| A pull has fewer rows or games than expected | built in phase 1 (Task 3) |
| A date gap in the data | built in phase 1 (Task 3) |
| A team is missing | built in phase 1 (Task 3) |
| A file is shorter than its last good size | built in phase 1 (Task 3) |
| Games on today's schedule with no rating | phase 2 |

## Warn (card runs, flagged)

| Check | Built |
|---|---|
| Starting goalie unknown | phase 4 |
| Odds snapshot missing a book | phase 5 |
| MoneyPuck update is stale | built in phase 1 (Task 3) |

## Adding a check

When a mistake gets through that no check caught, that is a proof problem: add a check here and to the check script
(with a failing example in a test), note it in `NOTES.md`, re-run. Keep only checks that can actually fail.
