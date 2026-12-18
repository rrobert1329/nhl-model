# Lesson log

One entry per correction: date, what went wrong, which layer failed, what changed. Written before the job is re-run.
Layers: **Process**, **Toolbox**, **Proof**, **Model** (fixed in a version branch with its own study, not here).

## Open items

1. **Phase 1:** repo, playbook skeleton and data pipeline (MoneyPuck history, NHL API schedule/results, data checks).
2. **DONE 2026-12-04: Phase 2** ratings and simulator: engine, tuned settings (D40), late-game fit (D39), history run
   2015-2024 with 10,000 simulations on Drive `work/history_predictions.parquet`.
3. **Phase 3:** accuracy backtest against simple baselines (no odds needed).
4. **DONE 2026-12-08: Phase 4** goalie feed (DailyFaceoff + fallback) with a reliability log (`goalie_log`).
5. **DONE 2026-12-08: Phase 5** daily card, odds snapshots, bet log (`card.yml`, `close.yml`); paper-only until the D44 go-live test is met.
6. **Phase 6:** market check on live bets (CLV, line movement).
7. **DONE 2026-12-08: Goalie-projection source** decided in D44: DailyFaceoff starting-goalies page, with a fallback rule.
8. **Empty-net timing and rates:** fit from MoneyPuck shot/event data or published rates; must be validated.
9. **Historical-odds backtest:** only when Odds API credits allow.
10. **DONE 2026-12-04: Phase 1 hand-off.** First backfill run passed ("Data OK with warnings", 2008-09 to 2026-12-03).
    Earlier notes: Drive folder, six secrets and the merge to `main` are done; the secrets were proved by a
    green playbook-sync run on 2026-12-04 (`NHL_Data/playbook/VERSION.txt` = commit 0a78512). Still to do: run Actions > daily-data > Run workflow with backfill
    ticked and read `NHL_Data/reports/data_<date>.md` (expect no BLOCK, 2008 to yesterday, 32 teams). Log any
    real-data surprises here.
11. **Our own metrics from NHL play-by-play (later, D18):** build our own shot-quality (expected goals) numbers from the
    NHL API play-by-play and publish them. Not a backup for MoneyPuck. Start only after the phase 3 backtest works.
12. **DONE 2026-12-04: Season-label check vs the 2020 bubble.** Fixed in `season_of` (Sep 2020 = season 2019), with a test. the 2019-20 playoffs ran Aug 1 - Sep 28,
    2020 and MoneyPuck labels them season 2019, but `season_of` says Sep 2020 = 2020, so `season_label_check` would
    BLOCK every real run. Needs a known exception for those dates, with a test (final-review finding, 2026-12-04).

## Lessons

None yet.
13. **Separate playoff engine (later, D32):** playoff hockey (5-on-5 sudden-death overtime, no shootout) gets its own
    engine and its own design conversation before the spring playoffs.
14. **DONE 2026-12-08: Closing-line snapshots** replaced by the `close.yml` GitHub job (two Odds API snapshots a day, D44). The old Apps Script is retired.
15. **Simulator realism (decided D41: fix attempt missed its bar; fallback in effect — Phase 3 grades moneylines only, overtime/puck line/totals known-biased; redesign = future decision):** overtime share runs about 1.5-2.5 points low (tuning 20.1% vs
    22.6% real) and games with an empty-net goal run low (25% vs 27-32% real, same definition). Empty-net goals drift
    0.150 -> 0.179 per team-game from the tuning to the check seasons. One suspect: the pulled goalie is redrawn each
    minute instead of staying pulled. Affects p_ot, puck line and totals near a tie; win chance is fine.
16. **Phase 3 (D42), run order:** (1) study `fetch_shots` args `--holdout`; (2) `fetch_results --holdout`;
    (3) `score_holdout --inputs-only` (real 2025+ inputs load and are complete; no outcomes read); (4)
    `score_holdout --dry-run` (2023-24/2024-25 only), read it; (5) `score_holdout` official, **once**; (6) write the
    outcome under D42 before changing anything. Outcome 2026-12-07: **FAIL** (rules 1 and 2; see D42). One retune allowed, idea not chosen yet; Phase 4 betting work waits.
17. **2026-12-18, D49: the 5:13 a.m. card priced with tables missing last night's games** (layer: data timing). The data
    job finishes before the card, but last night's games are not in it yet, so a back-to-back team was priced as
    rested (up to 8 points off on 4 of 18 plays). Fix: the card checks last night's NHL finals against team_games and
    makes no play on a game whose team is missing, with a warning; re-run the card later to price those games.
