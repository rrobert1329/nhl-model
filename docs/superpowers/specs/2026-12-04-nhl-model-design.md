# NHL Model — Design (v1)

Date: 2026-12-04 · Owner: Ryne · Status: draft for approval

Marked **[Claude's call]** = proposed by Claude, not yet confirmed by Ryne. Everything else was decided in conversation.

## 1. Why

- Build an NHL betting model from scratch. The Oct 2026 Colab notebooks (NHL_01 … NHL_06) are abandoned; nothing is
  carried over except the MoneyPuck history already in Drive and the 6 PM closing-line snapshot script.
- The old attempt stalled on **workflow** (running notebooks by hand) and probably a **data gap** that was never pinned
  down. Moving to a GitHub repo worked in Claude Code sessions, with scheduled runs, fixes the workflow; the design below
  makes data gaps impossible to miss.
- The goal is two-fold: **beat the market**, and **bet before the market moves**.

## 2. Goals, non-goals, anti-goals

**Goals**
- Predict each game's final-score distribution as accurately as possible, from hockey data alone.
- Turn that distribution into fair prices for moneyline, puck line and total.
- Have a card ready **early morning on game day**, at or near the opening lines.
- Measure success mainly by **closing-line value (CLV)**, and by whether lines move toward the model after a bet.

**Non-goals (v1)**
- Player props, live betting, futures.
- Roster-level (player-by-player) team strength. Only revisit if it shows a clear gain over team-level data.
- A cross-sport dashboard (dropped 2026-12-04).

**Anti-goals — failure even if it "works"**
- **Market lines used as model inputs.** Lines are only for comparison and logging, never to build the prediction.
  A model anchored to the market can't beat it.
- A data pull that silently comes back short and the model runs anyway.
- A card that is only ready after the line has already moved.

## 3. Constraints

- Ryne is a beginner at reading code: modules small and plainly named, reports in plain English.
- Data: MoneyPuck (team, skater, goalie, line CSVs, 2008 onward; ~124 MB team file); NHL public API for schedule,
  results and game status; The Odds API (premium, historical access, but credits are limited).
- The Claude Code container can only reach GitHub and package registries, so **scheduled data jobs run in GitHub
  Actions** and sync with Drive via rclone, same pattern as `cbb-model` (reuse its rclone secrets). [Claude's call]
- Private repo on GitHub's free plan: no GitHub Pages (see cbb-model D27).
- The 2026-27 season is underway (~25 games per team as of Dec 4).

## 4. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | Team scoring rates (from expected goals) → simulate the game thousands of times, including OT, shootout and empty-net goals | Interpretable, one engine prices all three markets, same shape as the MLB model | **Picked** |
| B | Machine learning (e.g. XGBoost) on game features | May find extra patterns, but ~1,300 games/season overfits easily; black box | Rejected |
| C | Start from the market line and adjust | Often sharp in practice, but depends on market influence, which can't beat the market; also needs scarce historical odds | Rejected (Ryne) |

## 5. How it works (decided parts)

**Daily timeline (Central)** [times are Claude's call]
1. ~4:30 AM — GitHub Action: pull last night's results and MoneyPuck updates; run data checks; refit team ratings.
2. ~5:30 AM — pull probable goalies and lineup news; pull a morning odds snapshot (one Odds API call).
3. ~6:00 AM — model prices every game; card written with plays where model and book differ enough.
4. Ryne bets early morning.
5. 6 PM — existing closing-line snapshot (keep the Apps Script, or move it into the repo; builder's choice).
6. Next morning — settle results, compute CLV, update the tally.

**The engine (Approach A)**
- Each team gets attack and defense ratings built from MoneyPuck's score- and venue-adjusted expected goals (plus
  actual goals, weighted), shrunk toward league average early in the season and blended with last season's rating.
- Adjust for home ice, rest/back-to-back, and **tonight's starting goalie** (goalie quality relative to league).
- Expected goals for each side → simulate the game: regulation scoring, 3-on-3 overtime, shootout, and pulled-goalie
  / empty-net scoring late in close games. Output: full final-score distribution.
- From the distribution: win probability, puck-line cover probability, over/under probability → fair prices.

**Goalies and lineups**
- Starting goalie is a **required input**. Each morning, record the projected starter and how sure the source is
  (confirmed / likely / unknown).
- Track how often the morning projection turns out wrong. **If morning goalie/lineup projections prove unreliable,
  betting time shifts later** (decision is data-driven, not by hand).
- A couple of **buybacks** when a lineup changes dramatically are acceptable. A buyback is logged as its own bet,
  linked to the original, with the reason.

**Data checks (block vs warn)** [Claude's call, mirrors cbb-model]
- **Block** (no card): any pull with fewer rows or games than expected, a date gap, a team missing, a file shorter than
  its last good size, or games on today's schedule with no rating.
- **Warn** (card runs, flagged): goalie unknown, odds snapshot missing a book, stale MoneyPuck update.

**Logs (CSV, append-only)** [Claude's call]
- `predictions_log` — every game, every day: model probabilities and fair prices, model version, timestamp.
- `odds_log` — every snapshot with timestamp (morning, close, any extra).
- `bet_log` — bets taken: line, price, book, stake, linked buyback id, then close line, CLV, result, profit.
- `goalie_log` — morning projection vs actual starter.

**Staking** [Claude's call, same as CBB] — flat 1 unit until edge size is proven to matter.

**Markets** [Claude's call] — engine prices all three from day one; moneyline goes live first. Puck line and totals
are shadow-tracked until the backtest shows the OT/empty-net handling is calibrated.

## 6. The playbook — single source of truth

Mimic the playbook strategy of `cbb-model` and `nba-model` (AI Delegation Loop). **The repo is the only memory:**
every rule and decision lives in committed files, so no session depends on chat history or Claude's memory.

| File | What it holds |
|---|---|
| `CLAUDE.md` | Guide read at the start of every code session: who Ryne is (plain-English reports), environment, Drive, conventions, ground rules (lines never model inputs). Same shape as `nba-model/CLAUDE.md`. |
| `docs/decisions_log.md` | Every decision, numbered D1, D2…: date, options, why, how to undo. D1 onward = the decisions in this document. |
| `playbooks/deepdive/README.md` | The loop and which file fixes which kind of failure. |
| `playbooks/deepdive/PROCESS.md` | **The one source of truth** for the daily card: purpose, inputs, steps, play rules, goalie rule, buybacks, stakes, definition of done. |
| `playbooks/deepdive/CHECKS.md` + `scripts/check_card.py` | The block/warn checks a card must pass, each Block check with a test. |
| `playbooks/deepdive/NOTES.md` | Open items and the lesson log (what failed, which layer, what changed). |
| `playbooks/deepdive/toolbox/` | Card, bet-log and news-row templates; the claude.ai project instructions. |

- The playbook is created in phase 1, before any model code. Rules already decided (sections 2 and 5) go into
  `PROCESS.md` on day one; sections for parts not built yet say so. Each phase fills in its part.
- If this design doc and the playbook ever disagree, **the playbook wins**; this doc is the origin, not a living file.
- A GitHub Action copies the committed playbook to Drive `NHL_Data/playbook/` with a `VERSION.txt` (commit), so the
  claude.ai NHL Betting project reads the same rules, as `nba-model/scripts/playbook_sync.sh` does. [Claude's call]
- New Drive folder `NHL_Data/` for this model. MoneyPuck history is downloaded fresh from MoneyPuck's own files
  (one all-seasons team file plus goalie zips); "Hockey Data" is left untouched. [Claude's call]
- MoneyPuck terms: free for non-commercial use, credit MoneyPuck, download only the files listed on its data page.

## 7. Build phases

1. **Repo + playbook skeleton + data pipeline**: ingest MoneyPuck history and current season, NHL API schedule/results, with the checks.
2. **Ratings + simulator**: fit on 2008–2025, test on held-out seasons.
3. **Accuracy backtest (no odds needed)**: compare against simple baselines (home-team win rate; last-season ratings
   only). Measures: log loss and calibration for win probability, goal-total error, how often each final score was
   predicted. Must beat the baselines before moving on.
4. **Goalie/lineup feed + reliability tracking.**
5. **Daily card + odds snapshots + bet log + CLV**, on the schedule. Start paper-only for ~2 weeks, then live.
6. **Market check**: once there are live bets, measure CLV and how often the line moved toward the model after the
   morning bet. A historical odds backtest happens only when Odds API credits allow.

## 8. Success measures

- Phase 3: beats both baselines on held-out seasons; win probabilities are calibrated (games called 60% win ~60%).
- Live: positive average CLV over a meaningful sample; lines move toward the model more often than away.

## 9. Left to the builder

- Exact rating formula, shrinkage amounts, recent-game weighting (choose by backtest).
- Empty-net timing and rates (fit from MoneyPuck shot/event data or published rates; must be validated).
- Goalie-projection source (e.g. a lineup site, NHL API game preview) and how to parse it.
- Edge threshold for a play (set from backtest; start conservative).
- File layout, test framework, card format (follow the cbb-model / nba-model conventions).

## 10. Books

Ryne bets at several books (as in nba-model D19). The bet log records the book and line actually bet; the card shows
the model's fair price against the best available line among the Odds API books in the morning snapshot, and CLV is
measured against the close at the book bet. [Claude's call]
