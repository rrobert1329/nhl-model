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
