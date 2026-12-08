# Daily Card (Phases 4-5), Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Every game day at 6:07 a.m. Central a GitHub job writes `NHL_Data/cards/card_<date>.md`: tonight's games,
projected goalies, the model's win chances, fair and best prices, and up to 3 paper plays under D44; close jobs
log closing lines; the next card run settles plays and closing-line value (CLV).

**Architecture:** New package `nhl/card/` (odds, goalies, slate prediction, plays, settle), one entry script
`scripts/card.py` (modes `morning`, `close`), two workflows (`card.yml`, `close.yml`) syncing Drive like
`daily-data.yml`. Uses the existing engine with the repo params (retuned per D43) and `calibrate.shrink`.

**Tech Stack:** Python 3.12, requests, pandas, numpy, pytest; GitHub Actions + rclone; The Odds API; NHL web API;
DailyFaceoff page.

**Spec:** `docs/decisions_log.md` D44 (rules), D43 (model), design doc sections 5 and 10.

## Global Constraints

- D44 verbatim: EV >= 3% (favourites and -110..+110), >= 5% (+111 or longer); max 3 plays/day by EV; unconfirmed
  goalie -> also clear the bar with that team's other goalie; fair price = Pinnacle no-vig (power method), else
  median no-vig across books; bet at best US price; stakes logged flat 1u and quarter Kelly capped 1%/bet, 3%/day;
  paper only.
- Odds API: sport `icehockey_nhl`, markets `h2h`, regions `us,eu`, oddsFormat `american`; key from env
  `ODDS_API_KEY`; log `x-requests-remaining` in the card. Never print the key.
- Betting lines are never model inputs: odds code must not import into the engine or change any probability.
- Data never in git; Drive `NHL_Data/cards/`, `work/odds_log.parquet`, `work/bet_log.parquet`,
  `work/goalie_log.parquet`, `raw/dailyfaceoff/<date>.html`. Copy-only sync.
- Failures: a missing Odds API key or a failed odds call = card still written with model prices and a WARN, no
  plays. DailyFaceoff unreadable = fallback rule for every team + WARN. Data job's BLOCK report present for today =
  no card (exit 1).
- Plain-English module docstrings; tests first; `set -o pipefail`; same commit trailer as before.

## Review Focus

- Team-name mapping from The Odds API full names ("Utah Mammoth", "Montréal Canadiens") to NHL codes: an unmapped
  team must raise (WARN, game skipped), never silently drop a book.
- Today's games have no result yet: the engine must price them without crashing and without letting today's games
  update ratings.
- Doubleheaders of time zones: the slate is the NHL API's game_date for today (Central), not UTC.
- Settle: a postponed game voids its play; a play settles at the price taken.
- Re-running the morning job the same day must not duplicate plays in the bet log (idempotent by date + game).

---

### Task 1: Odds (`nhl/card/odds.py`)

**Interfaces (produces):** `fetch_odds(key, get=requests.get) -> (list, remaining)`; `odds_table(js, taken_at) ->
DataFrame` (one row per game x book x side: game key, commence_utc, home, away (NHL codes), book, side, american);
`devig_power(p_home_raw, p_away_raw) -> (p_home, p_away)` (find k with p_h^k + p_a^k = 1); `fair_and_best(table) ->
DataFrame` per game: fair_home (Pinnacle power no-vig, else median across books), best_home_price/book,
best_away_price/book (US books only, i.e. not region eu).
- [ ] Tests: power devig on -150/+130 sums to 1 and differs from multiplicative; Pinnacle preferred; median fallback;
  unmapped team name raises; best price picks the highest payout.
- [ ] Commit.

### Task 2: Goalies (`nhl/card/goalies.py`)

**Interfaces:** `parse_dailyfaceoff(html) -> DataFrame(team, goalie_name, status)` (look for the page's embedded
JSON, e.g. a `__NEXT_DATA__` script, else HTML; return empty on failure, never raise); `fallback_starter(team,
today, goalie_games, team_games) -> goalie_id` (D44 rule: most starts in last 10 team games; if team played
yesterday and he started, the other most-used goalie); `name_to_id(names, goalie_games)` (accent/case-insensitive
match, last-name+team tie-break); `project(today_games, html, ...) -> DataFrame(game_id, team, goalie_id, source,
confirmed)`; `score_projections(goalie_log, actual_starters) -> DataFrame` (hit rate by source).
- [ ] Tests with small HTML fixtures (embedded JSON and empty page), fallback rule cases (back-to-back), name
  matching with accents.
- [ ] Commit.

### Task 3: Slate, plays, card, settle (`nhl/card/slate.py`, `nhl/card/plays.py`, `scripts/card.py`)

**Interfaces:** `slate(date)` from NHL API schedule (regular season only); `price_slate(slate, starters, inputs,
params, sim, n_sims=10_000) -> DataFrame(game_id, p_home, p_home_alt_home_goalie, p_home_alt_away_goalie)` with the
D43 shrink applied once (s_early Oct-Nov); `plays(priced, fair_best, confirmed) -> DataFrame` per D44; `card_md(...)
-> str` (plain English: header with model status "Phase 3 grade: FAIL; retune: <verdict>", paper-only line,
credits remaining, goalie section, every game table: teams, start time Central, goalies (confirmed?), model %, fair
market %, best prices, EV, play/no play, then plays with both stakes); `settle(bet_log, results, odds_log) ->
bet_log` (win/loss/void, units, CLV = price taken (decimal) / fair close decimal - 1, close = last snapshot before
start); `scripts/card.py morning|close`.
- [ ] Tests: engine prices future games (no result) and today's games never update ratings; EV bar by price band;
  max 3; alt-goalie rule; idempotent bet-log append; settle win/loss/void and CLV arithmetic; card contains no key.
- [ ] Commit.

### Task 4: Schedules, sync, playbook

**Files:** `.github/workflows/card.yml` (cron `7 12 * * *` and workflow_dispatch; pull data, run morning, push
cards/work/raw; env ODDS_API_KEY), `.github/workflows/close.yml` (crons `47 23 * * *`, `47 2 * * *`; run close),
`scripts/drive_sync.sh` modes `pull-card`/`push-card`, `playbooks/deepdive/PROCESS.md` (the daily card section:
times, rules D44, how to read the card, buybacks), `CHECKS.md` (card checks), `NOTES.md`, `CLAUDE.md` (card files).
- [ ] Tests: workflow files parse and reference ODDS_API_KEY only via secrets; playbook test passes.
- [ ] Commit.
