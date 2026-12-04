# Lesson log

One entry per correction: date, what went wrong, which layer failed, what changed. Written before the job is re-run.
Layers: **Process**, **Toolbox**, **Proof**, **Model** (fixed in a version branch with its own study, not here).

## Open items

1. **Phase 1:** repo, playbook skeleton and data pipeline (MoneyPuck history, NHL API schedule/results, data checks).
2. **Phase 2:** ratings and simulator, fit on 2008-2025, tested on held-out seasons.
3. **Phase 3:** accuracy backtest against simple baselines (no odds needed).
4. **Phase 4:** goalie and lineup feed, with reliability tracking.
5. **Phase 5:** daily card, odds snapshots, bet log, CLV; paper-only for about 2 weeks, then live.
6. **Phase 6:** market check on live bets (CLV, line movement).
7. **Goalie-projection source:** not chosen yet (a lineup site or the NHL API game preview; decide in phase 4).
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
14. **Closing-line snapshots stopped (open, before the betting phase):** the old 6 PM Apps Script's daily files in
    "Hockey Data" end on 2026-11-05. CLV needs closing lines: fix the script or replace it with a GitHub job (phase 5).
