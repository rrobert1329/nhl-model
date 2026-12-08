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
| A season label does not match its game date | built in phase 1 |
| A season from 2008-09 to last season has no games | built in phase 1 |
| The goalie history lacks a season the team games have | built in phase 1 |
| A game does not have exactly one home row (after the D19 repair: up to 300 such games are fixed from the NHL schedule; newly repaired games are a WARN, games already repaired by an earlier lookup are a PASS; any game the NHL schedule cannot confirm, or more than 300, still BLOCKs) | built in phase 1 |
| Games on today's schedule with no rating | phase 2 |

### How the date-gap check decides

The check looks at every date that has a game. A gap of more than 10 days between two game dates is a BLOCK, except:

- A summer gap: it starts between Apr 15 and Oct 15 and the next game is on or before Oct 20.
- The mid-season international break (Olympics / 4 Nations): it starts on or after Feb 1, ends by Mar 1, and is 21
  days or shorter.
- Three known pauses: 2020-03-12 to 2020-08-01 (COVID), 2012-06-12 to 2013-01-19 (lockout), 2020-09-28 to 2021-01-13
  (delayed 2020-21 start).

### How the start-of-season rules decide

By the calendar, never by what the data looks like:

- The current season has no games in the file: WARN before Oct 20 of that season, BLOCK from Oct 20 on.
- "All 32 teams present" fails: BLOCK, but only a WARN while today is within 14 days after the season's first game in the data.
- The new season's goalie zip returns HTTP 404: WARN before Oct 20 (MoneyPuck has not published it yet), BLOCK after. Any other download error BLOCKs.

## Card checks (D44)

| Situation | Result |
|---|---|
| Today's data report is a BLOCK | no card is written |
| Odds missing or the feed fails | WARN, the card has no plays |
| DailyFaceoff page unreadable, or a team missing | WARN, fallback goalie rule used |
| Neutral-site game at a venue we do not know | game skipped, WARN |
| The shot or results fetch fails in the card job | the card uses the last saved data (the fetch step shows a warning in Actions) |

## Warn (card runs, flagged)

| Check | Built |
|---|---|
| Starting goalie unknown | phase 4 |
| Odds snapshot missing a book | phase 5 |
| Regular-season team-games with no goalie row (count per season, 5 examples) | built in phase 2 |
| MoneyPuck update is stale | built in phase 1 |
| A file has no earlier size to compare against (first run) | built in phase 1 |
| Season has no games yet, before Oct 20 | built in phase 1 |
| New season's goalie zip not published yet, before Oct 20 | built in phase 1 |

## Adding a check

When a mistake gets through that no check caught, that is a proof problem: add a check here and to the check script
(with a failing example in a test), note it in `NOTES.md`, re-run. Keep only checks that can actually fail.
