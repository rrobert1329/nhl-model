# Edge search log (D59)

One entry per idea: why, the rule (committed before the result), the result. Failures stay here.

## Idea 1: a US sportsbook is slow to match Pinnacle
**Why.** Pinnacle is the sharpest book. If a US book's price is better than Pinnacle's fair price, the US book may be behind.
No model is used, only prices, so using it on the card would need Ryne's yes.
**Rule.** Our odds log, Dec 8 to 28. At each snapshot before a game starts, with Pinnacle present: EV = best US price x Pinnacle's fair
chance - 1. Bet a game's side the first time EV clears the bar. Result = CLV against Pinnacle's fair chance at the game's last
snapshot before the start, which must be a later one. Bars 0%, 1%, 2%; the bar is picked on games to Dec 17 (highest CLV with 10 or
more bets) and checked on games from Dec 18. Pass = D59's bar. About 140 games is small: a pass only earns a longer forward test.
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

**Result, 2026-12-28: FAIL on the build seasons, check not used.** The likelier goalie started 63.9% of the time (2023 to 2026). Slope 0.15,
no better than today's model (0.16). 19 bets a season, CLV +1.84% (-0.55% to +4.11%); today's model alone: 32 a season, +1.99%
(-0.02% to +4.02%).

## Idea 3: recent form and tired teams on top of idea 2
**Why.** Moskowitz (four sports pooled): past results predict the move from open to close. Action Network: tired home teams against rested
visitors did badly even at closing prices (287-336).
**Rule.** Standard test with these inputs: idea 2's gap; goal difference a game over the last 10 games, home minus away; home team
played yesterday and visitor did not; the reverse.
**Result, 2026-12-28: FAIL on the build seasons (CLV below +1%), check not used.** 159 bets a season, CLV +0.63% (0.00% to +1.23%). But it
is the first real lead: the predicted move grew from 0.7 to 1.1 points. The line moves about 2.3 points against a tired home team and 1.6
toward the home team when the visitor is tired, and toward the team in better form.
**Weak point found:** form and ratings here include last night's game, which the opener may not have seen. Later ideas use only
games that ended two or more days before.

## Other thread: goalie rating fix (PR 10)
**Result: FAIL.** The share of our gap the line follows went from 16.4% to 16.8%, not distinguishable from luck
(project report nhl_goalie_fix_2026-12-29.md). It had its own rule, D57.

## Idea 4: the market's own past closing prices as a team rating
**Why.** Closing prices are the best public rating of a team. An opener far from what recent closes say may be drifting back. Idea 3
showed the opener underrates tiredness and form. Uses past prices, so putting it on the card would need Ryne's yes.
**Rule.** Everything uses only games played two or more days before. Market rating: ridge regression of closing log-odds on home ice,
team strength and the two tired-team flags, all earlier games weighted by half every 30 days, ridge penalty 1, closes from 2019-20 on. Its gap
= its prediction minus the opener; zero if a team has fewer than 5 earlier games in the season. Inputs: that gap; our model's gap
(ratings a day older; goalie = most used in the last 10 games, or his partner if the team played yesterday); form over 10 games; the
two tired flags. Standard test, with one change from here on: the EV bar is the highest of 0, 0.5, 1, 1.5 and 2% that still gives 100
bets a season on the build seasons. Also shown: the same without the market rating.
**Result, 2026-12-28: passes the build seasons and its check, but only at an assumed price.** Build: bar 0.5%, 118 bets a season, CLV +1.07%
(+0.37% to +1.81%); without the market rating 157 at +0.81%. Check (second check used, so a 97.5% range): 177 bets on 1,930 games, 120 a
season, CLV **+1.54% (+0.44% to +2.66%)**, 60% beat the close, return +0.1%. Betting everything at those prices: -3.2%. Both check seasons positive (+1.50%, +1.68%).
**Why it is not a proven edge yet** (looked at after the check, so these decide nothing by the rule):
(1) The price is rebuilt. At ESPN's (DraftKings) actual opening price, with its 4% margin, the check gives +0.60% (-0.46% to +1.66%), 78 a season.
(2) It is gone soon after opening. In our own log with real best US prices: at the first snapshot, about 25 hours before the game, 22 bets at
-0.17% (-1.69% to +1.44%, 120 games); at 5 a.m. the predicted move and the real one are unrelated (slope -0.01, 103 games).
(3) 80% of the bets are on or against tired teams, and October to December 2026 is mixed.
**Frozen for the forward test** (fit on the build seasons): predicted move in log-odds = -0.0157 + 0.1421 x market gap + 0.0313 x model gap +
0.0195 x form - 0.0856 x tired home + 0.0615 x tired visitor.
**Forward rule, written before any of its games.** Games whose first opening price is caught by `scripts/opener_log.py` within 2 hours of
appearing. Main test: DraftKings' real opening price, EV bar 0.5%, D59's pass line, read once at 100 bets (no earlier verdict).
Also shown: the same at the rebuilt 103.2% price.

## Idea 6 (other thread, rule D58, PR 10): a richer starter prediction
**Result: FAIL at its first step, check not used.** Named the right starter 67.9% of the time against 66.2% for the current rule on 2023-24 and
2024-25 (it needed 3 points more). Start history looks close to used up. DailyFaceoff's 5 a.m. names were right 68%, or 93% where confirmed.
Its lead, untested: how much the price still moves after a surprise starter is confirmed. That needs odds saved at that moment.

## Idea 5: known absences
**Why.** Our only measured figure (D46): about 1.5 points of win chance per missing top player. Three tries at player inputs failed on
results (D47, D48, D51), but none was tested against the opener. Research found no free archive of day-before injury reports, so
a player who already missed the team's last game stands in for a known absence.
**Rule.** Ice times from ESPN box scores. Only team games two or more days before count. Window = the team's last 10 such games, same
season. A regular = a skater who played 5 or more of them. Missing = did not play the latest one. Load = sum of the missing regulars'
average minutes. Input: home load minus visitor load, added to idea 4's five inputs; standard test. It uses its check only if, on the build
seasons, the load's coefficient has a 95% range (day bootstrap) that excludes zero, and the test's CLV x bets per season beats idea 4's.
**Result, 2026-12-28: passes the build seasons and its check, at the assumed price.** Load coefficient range -0.00101 to -0.00063 (excludes zero):
18 missing regular minutes move the line about 0.4 points against that team. Build: bar 1%, 102 bets a season, CLV +1.45% (+0.63% to +2.29%).
Check (third check used, so a 98.3% range): 145 bets, 99 a season, CLV **+2.45% (+1.00% to +4.00%)**, 62% beat the close, return +0.6%.
Seasons: +2.40% and +2.62%.
**Same weak point as idea 4** (looked at after the check): at DraftKings' actual opening price, bar 0.5%, the check gives 103 bets (70 a season) at
+0.62% (-0.58% to +1.87%). In our own log the real move follows the predicted one at a slope of 0.45 from the first snapshot and 0.11 from 5 a.m.
**Frozen for the forward test, beside idea 4 and under the same rule** (bar 0.5% at DraftKings' price; two ideas read, so each gets a 97.5%
range): -0.01492 + 0.16783 x market gap + 0.03245 x model gap + 0.01633 x form - 0.08274 x tired home + 0.05864 x tired visitor - 0.00082 x load.

## Idea 7: more kinds of tiredness
**Why.** The opener underrates teams that played yesterday, so it may also underrate other strain: three games in four nights, long flights,
time-zone jumps.
**Rule.** Three inputs added to idea 5, each home minus visitor: played both of the last two possible game days within four nights (three
games in four nights, counting tonight); thousands of miles travelled since the last game; time zones crossed (absolute). Standard test. It
uses its check only if at least one new coefficient's 98.3% range (three looked at) excludes zero on the build seasons and CLV x bets per season beats idea 5's (148).
**Result, 2026-12-28: FAIL on the build seasons, check not used.** All three ranges include zero (three in four nights -0.023 to +0.002; miles
-0.009 to +0.013; time zones -0.017 to +0.024) and CLV x bets fell to 139 from 148. The game table holds time zones as a yes/no
flag, so that input was crossed or not, instead of how many. Playing yesterday is the tiredness that counts.

## Where this stands, 2026-12-28
Seven ideas and the goalie rating fix tried; three checks used. Ideas 4 and 5 passed at an assumed best opening price. Neither is shown to
pay at a price we could really take. More ideas on the same games cannot settle that; real opening prices can.

## The standard test from idea 8 on: real opening prices
Ryne approved the opening-price logger and it is live since 2026-12-28 (its first run saved 31 games, 18 with a price). Because ideas 4 and 5 hold only at an
assumed price, every later idea is judged at DraftKings' **actual** opening prices, on the build seasons and on its check. Everything else
is unchanged. This is stricter.

## Idea 8: a market rating that knows which goalie played
**Why.** The market rating is the strongest input (0.17). A close with the backup in net makes a team look weak, and tonight's likely
goalie is left out. Published soccer work also finds ratings built from bookmaker odds forecast better than ratings built from results.
**Rule.** Idea 4's ridge regression gets one more strength per goalie (penalty 3, against 1 for teams), filled with the real starters of past
games. Tonight uses the likely goalie idea 4 already uses. All other inputs as in idea 5. It uses its check (the fourth, so a 98.75%
range) only if, on the build seasons at actual prices, it gives 100 bets a season at +1% CLV. Shown beside it: idea 5 at the same prices.
**Result, 2026-12-28: FAIL on the build seasons, check not used.** At actual prices: bar 0%, 140 bets a season, CLV +0.12% (-0.59% to +0.80%). Idea 5 at the
same prices also misses: 139 a season, +0.28% (-0.34% to +0.91%), so its pass really does rest on the assumed price.
**What the build seasons show:** the predicted move is right on average at almost every size (predicted 1.2 points, real 1.4; predicted 2.7, real
2.9; above 3, real is about a quarter less). So the signal is real. What it lacks is size: a bookmaker's 4% margin costs about 2 points a bet, and
only about 1 game in 9 has a predicted move above 2. A cheaper price or a second market is worth more now than a finer rating.

## Idea 9: opening totals (over/under) are slow in the same way
**Why.** The moneyline signal is real but smaller than the margin. Totals are a second market where tired teams, missing players and form may
be just as slowly priced, and usually draw less attention. Evidence is thin: a 2010 study (5,475 games) found unders won 52.2% near
game time, not enough to pay the margin; nothing readable covers opening totals. Ryne's card does not bet totals, so this is a study only.
**Rule.** ESPN's opening and closing totals and prices for the same games and books, two-way sums 1.01 to 1.12. A line with its two prices is
turned into one number, the expected goals that give the fair over chance under a Poisson curve (a push left out). Move = log of that at the
close minus the open. Inputs, all from games two or more days before: gap to a market rating of totals (idea 4's method: closing totals from
2019-20 on, each team one strength added for both sides, count of tired teams); gap to our score model's total; average total goals in each
team's last 10 games, added; number of tired teams (0 to 2); missing load of both teams added. Bet over or under at the actual opening line and
price when its value at the predicted close is above the bar. CLV = the bet's value at the closing number. Bars, seasons, 100 bets and +1%
as in the standard test. Fourth check, so a 98.75% range.
**The rule could not stand as written (2026-12-28, build seasons seen, check not used).** With the Poisson curve the build seasons gave 100 bets a season
at CLV +3.47%, but all of it came from games whose line jumped between 5.5 and 6.5 (+9.60%); where the line stayed put it was -0.54%. Cause: a
Poisson curve says 16% of games end with exactly 6 goals, and really 11% do (9,576 games, 2015-2022), because a tied game always ends on an odd total.
So a jump across 6 looked about 5 points better than it was. The +3.47% is a measuring error, not an edge.
**Changed rule, committed before its result:** the curve is Poisson times a fixed correction per number of goals, the real share over the Poisson share on
2015-2022. Everything else stays.
**Result with the corrected curve, 2026-12-28: FAIL on the build seasons, but close; check not used.** At actual opening prices: bar 0% (used, since 0.5% gives
fewer than 100), 98 bets a season, CLV +0.77% (+0.06% to +1.50%). Higher bars: 64 a season at +1.28%, 42 at +1.45%. This is the first idea with CLV
clearly above zero at a price that was really on offer. The weight on the market rating is 0.45, against 0.17 for moneylines: the opening total is
slow to follow recent closing totals. Game results are too few to say anything (+3.0%, and negative at higher bars).

## Idea 10: both markets on one list, both ratings knowing the goalies
**Why.** Totals alone have the quality but not the number. Moneyline bets (idea 8) at a high bar have some quality too. Goalies should matter more
for totals than for who wins, and idea 9's rating ignores them.
**Rule.** Moneyline bets from idea 8 as it stands. Totals bets from idea 9 with its rating given one strength per goalie (idea 8's way: penalty 3, past
real starters, tonight's likely ones). One list, one EV bar for both, the highest of the usual five that gives 100 bets a season together. Actual opening
prices. If the build seasons reach +1% CLV it uses the fourth check (98.75% range). Both parts are shown apart as information.
**Result, 2026-12-28: FAIL on the build seasons, by a little; check not used.** Bar 1%, 103 bets a season, CLV +0.91% (+0.25% to +1.57%), 59% beat the close,
return -0.8%. The line is +1%, and it is not loosened. Goalie strengths did not help totals (54 a season at +1.11% at a 0.5% bar, idea 9 had
64 at +1.28%).

## Where this stands after round two
At real opening prices the two markets together gain about 0.9% against the close on the build seasons: above zero, below the bar. At an assumed best price
moneylines alone gave 2 to 2.5% (ideas 4 and 5, checked). The gap between the two is the bookmaker's margin, so the most useful unknown is what
the best US opening price really is. Three checks used, fourth still unused.
**What the logger should answer next** (written before any of its data): the average two-sided total of the best US opening prices, at the moment new openers
appear. At or below 103.2%, ideas 4 and 5's assumed price was fair and they stay the main candidates. Near 104%, it was too kind. Read after 100 games
with a snapshot. The forward rule of ideas 4 and 5 stays as written; the same bets at the best US price are shown beside it.

## Idea 11: a team whose line keeps moving one way
**Why.** If the bookmaker's own rating of a team lags, its lines should drift the same way game after game. Published work finds patterns in moneyline
movement across games (Simon 2025, title and abstract level only; Moskowitz for past results). The market rating looks at where lines closed, not
at how wrong the openers were.
**Rule.** New input: average move from open to close over a team's last 10 games, two or more days before, same season, at least 3 of them (else 0). Moneyline:
log-odds toward the team, home minus visitor, added to idea 8's inputs. Totals: log move of expected goals, both teams added, added to idea 9's inputs
(without goalies, which did better). One list and one bar as in idea 10, actual opening prices. Uses the fourth check (98.75% range) if the build seasons
reach 100 bets a season at +1% CLV.
**Result, 2026-12-28: PASSES the build seasons and its check, at DraftKings' actual opening prices.** Build: bar 1.5%, 114 bets a season, CLV +2.11%
(+1.34% to +2.81%). Check as run, 98.75% range: 313 bets, +4.95% (+3.03% to +8.73%). One of those bets was on a price from a game already under way
(1.06 / 10.50), a data error; without it: 310 bets on 1,930 games, 211 a season, CLV **+3.80% (+2.87% to +4.67%)**, 71% beat the close.
Moneyline 146 bets at +2.35% (+1.31% to +3.40%); totals 164 at +5.08% (+4.17% to +6.00%). Return +1.9%, far too noisy to judge.
**Attempts to break it.** Both check seasons hold (moneyline +2.39%, +2.27%). Median moneyline CLV +1.9%, so it is not a few big ones. With the new input
shuffled between games (200 times) moneyline CLV averages +1.2% on 50 bets and never reaches +2.35%. The bets are spread over teams and months.
**What is still open.** (1) ESPN's "open" may not have been on offer long, or at a useful stake. (2) It fades: on 120 games of our own log about half the
predicted move is left at our first snapshot, 25 hours before the game. Betting then at the best US price gave -0.94% (26 bets). (3) CLV is not profit. (4) Eleven
ideas were tried on the same seasons.
**Frozen** in `scripts/studies/edge_frozen.json` (fitted on the build seasons only, bar 1.5%).

## Audit of idea 11's opening prices (2026-12-28, after its check; formula and rule unchanged)
Asked because +3.80% is a big step up from idea 10. These are extra looks at seasons already used, so they can only weaken the result, not confirm it.
- **Does ESPN rewrite its openers?** No sign of it: 0 of 18 moneyline and total openers changed on a re-read under an hour later, some with the game under way. ESPN gives **no
  times**, and its price history is empty, so when and how long each opener was on offer cannot be checked for past games.
- **Are they real prices?** Against our own log (133 games, Dec 8-27, moneylines only) the opener matches the first DraftKings price we saw exactly in 38% of games, and
  in 58% (7 of 12) when we first looked over 30 hours before the game. Other books' first prices agree with it (correlation 0.99). No totals overlap yet.
- **Is ESPN's close real?** It is 1.0 point from Pinnacle's last price on average with no lean (116 games). Over all 4,510 games results follow the close, and the opener
  adds nothing on top, so in-game prices among the openers are not a wide problem.
- **Were past moves known in time?** In our log, openers normally appear between 8:43 p.m. two days before and 4:43 p.m. the day before (one day's games were up earlier). A late game two
  days before could therefore overlap. Using only prices, goals and line-ups from three or more days before (four or more), refitted: check CLV +3.04%, +2.24% to +3.86%
  (+2.87%, +2.02% to +3.72%), 95% ranges. The pass survives; +3.0% is the safer number.
- **Totals.** On the 126 bets whose line did not change, prices alone give +4.4%, so it is not the 5.5 / 6.5 curve. Without the four commonest teams: +4.3% on 79 bets. Drift
  is not what makes totals work: without it 84 bets gave +6.5%.
- **Not settled: could the price be had?** Of the 11 moneyline bets the formula picks in our log, 4 still had the opener or better at our first look (about 25 hours before). CLV
  was +0.5% at the opener and -1.5% at the price we saw. Too few to judge, but it is the main risk. The live test measures it, using the price when we first see it.

## The live test of idea 11 (written and committed before any of its games)
Code: `scripts/studies/edge_forward.py`. Only games whose price our hourly log saw appear, starting with openers first seen after this commit. Bets are at the price **on offer when we
first saw it**, not ESPN's stated opener, so our own delay counts against us. Both markets, bar 1.5%, frozen formula, ESPN's closing price. Read twice, at 50
bets (99% range) and at 100 (96% range). **Verified** = average CLV of at least +1% with the range above zero at either look, and a pace of about 100 bets a season. If neither
look passes, idea 11 has failed. This replaces the live test of ideas 4 and 5, which it contains.
