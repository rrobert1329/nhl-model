# Player projections, second try: design (2026-12-18)

Why: the first player model (D47) rated each skater once, from 5-on-5 only, with rookies set to league average, and
used the ratings only to nudge a team's season start. It did not beat carrying over last year's team rating.
This try makes the projections better and lets the player side speak every game. Pass rule: D51 (decisions log).

## 1. One projection per skater per season (`nhl/projections.py`)
- Data: MoneyPuck season skater files (5-on-5, 5-on-4, 4-on-5 rows) and MoneyPuck's player bio file (birth dates).
- Per situation, two numbers: attack (on-ice expected goals for, versus what a league-average skater sees in the same
  minutes) and defence (on-ice expected goals against, same idea). Kept as logs, so 0 = average, +0.10 = about 10% more.
- Four past seasons, weights 1, 0.6, 0.36, 0.22.
- **Aging**: each past season is moved to the player's age this season using a yearly-change-by-age curve fitted on
  pairs of seasons (both seasons 200+ minutes, ending by 2022). Young players get a lift, older ones a drop.
- **Shrink by minutes** toward a **newcomer prior**: the average of skaters who had little NHL history, by forward or
  defence. Rookies get that prior, which is usually below average, instead of exactly average.
- **Finishing**: goals minus expected goals, per expected goal, shrunk hard (60 expected goals of "average").

## 2. Tonight's team rates
- Lineup: projected (previous game) or actual (who dressed).
- Each skater's expected ice time = his average over his last 10 games for the team; split into even strength, power
  play and penalty kill by his past share of ice time in each.
- Team attack = even-strength attack and power-play attack of the skaters, weighted by ice time, then by how much of
  the league's scoring chances come in each situation. Team defence = same with even strength and penalty kill.

## 3. Into the goal model (`nhl/engine/ratings.py`, off by default)
- Attack index = team rating^(1-w) x player rate^w (same for defence), w = w0 x k/(k + games played), so the player
  side can count most early in the season. Goalie, home ice and rest are unchanged.

## Known limits (written now)
- Per-player numbers do not update during the season (MoneyPuck's in-season file would leak the future in a backtest);
  in-season form still comes through the team rating.
- Power-play and penalty-kill shares come from past seasons, not tonight's units. No aging on power play, penalty kill
  or finishing. Aging curve has survivor bias (players who fell off do not show up in the pairs).
- On-ice numbers include teammates and coaching; this is a rating, not a cause.
- The card has no lineup feed yet: a pass means building a morning box-score fetch for the previous game.
