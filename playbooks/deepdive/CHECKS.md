# Proof: checks a run or card must pass

A check only counts if its evidence lives outside the thing it checks. **Block** = exit code 1, no outputs replaced,
no card. **Warn** = the run continues and the warning is written to the report. The list is Claude's call, not yet
confirmed by Ryne (D9); it mirrors `cbb-model`.

## Block (no card)

| Check | Built |
|---|---|
| A pull has fewer rows or games than expected | built in phase 1 |
| A date gap in the data | built in phase 1 |
| A team is missing | built in phase 1 |
| A file is shorter than its last good size | built in phase 1 |
| Games on today's schedule with no rating | phase 2 |

### How the date-gap check decides

The check looks at every date that has a game. A gap of more than 10 days between two game dates is a BLOCK, except:

- A summer gap: it starts between Apr 15 and Oct 15 and the next game is on or before Oct 20.
- The mid-season international break (Olympics / 4 Nations): it starts on or after Feb 1, ends by Mar 1, and is 21
  days or shorter.
- Three known pauses: 2020-03-12 to 2020-08-01 (COVID), 2012-06-12 to 2013-01-19 (lockout), 2020-09-28 to 2021-01-13
  (delayed 2020-21 start).

## Warn (card runs, flagged)

| Check | Built |
|---|---|
| Starting goalie unknown | phase 4 |
| Odds snapshot missing a book | phase 5 |
| MoneyPuck update is stale | built in phase 1 |

## Adding a check

When a mistake gets through that no check caught, that is a proof problem: add a check here and to the check script
(with a failing example in a test), note it in `NOTES.md`, re-run. Keep only checks that can actually fail.
