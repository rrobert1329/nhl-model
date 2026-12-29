# Edge search log (D57)

One entry per idea: why, the rule (committed before the result), the result. Failures stay here.

## Idea 1: a US sportsbook is slow to match Pinnacle
**Why.** Pinnacle is the sharpest book. If a US book's price is better than Pinnacle's fair price, the US book may be behind.
No model is used, only prices, so using it on the card would need Ryne's yes.
**Rule.** Our odds log, Dec 8 to 28. At each snapshot before a game starts, with Pinnacle present: EV = best US price x Pinnacle's fair
chance - 1. Bet a game's side the first time EV clears the bar. Result = CLV against Pinnacle's fair chance at the game's last
snapshot before the start, which must be a later one. Bars 0%, 1%, 2%; the bar is picked on games to Dec 17 (highest CLV with 10 or
more bets) and checked on games from Dec 18. Pass = D57's bar. About 140 games is small: a pass only earns a longer forward test.
Weak point: the log does not say how old each price is, so some of these prices may already have been gone.
**Result, 2026-12-28: FAIL.** 146 games; only 5% of price checks were above zero. The rule picks the 0% bar (the only one with 10 or more
bets): build 17 bets, CLV +1.93% (+1.03% to +3.15%); check 12 bets, CLV +0.41% (-1.00% to +1.58%). The direction is right but
the check is below +1% and its range includes zero. It is also about 260 bets a season at four looks a day, of which most were at BetRivers. More
odds history or fresher prices could reopen it; the same games cannot.

## The standard test (every model idea from idea 2 on)
Fit on the build seasons only: how far the line moves (log-odds, opener to close) as a straight line on the idea's inputs. That gives a
predicted close. Bet a side when rebuilt best opening price x predicted closing chance - 1 is above 0. Report CLV against the real
close on the build seasons (each predicted from the other one) and, once, on the check games. Ideas that miss +1% CLV or the
100 bets a season on the build seasons fail there and do not use up a check. Rebuilt price: ESPN's opener with the two sides
scaled to add up to 103.2%.

## Idea 2: give both goalies a chance to start, instead of naming one
**Why.** The model names one starter the day before and is right about 65% of the time. Knowing the real one lifts our slope from 0.16 to
0.22. Research (2026-12-28): the best tested public starter model gets about 70%; start share and "started last night" matter
most; books say the No. 1 is priced in every night. A goalie is worth 3 to 5 points at most.
**Rule.** For each team: the two goalies with the most starts in its last 20 games. Chance the first one starts = logistic model fitted
on 2015-2022 with: difference in start share over 20 and over 5 games, started the last game, played yesterday, both together,
plays again tomorrow, days of rest. Win chance = the four goalie pairings weighted by their chances. Standard test with one
input, the new gap. Also shown: how often the likelier goalie starts, against the fallback rule.

## Idea 3: recent form and tired teams on top of idea 2
**Why.** Moskowitz (four sports pooled): past results predict the move from open to close. Action Network: tired home teams against rested
visitors did badly even at closing prices (287-336).
**Rule.** Standard test with these inputs: idea 2's gap; goal difference a game over the last 10 games, home minus away; home team
played yesterday and visitor did not; the reverse.
