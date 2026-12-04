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
10. **Phase 1 hand-off (open, needs Ryne):** create Drive folder `NHL_Data`; add the six rclone secrets (setup section of
    `CLAUDE.md`); merge the branch; run Actions > daily-data > Run workflow with backfill ticked; read
    `NHL_Data/reports/data_<date>.md` (expect no BLOCK, 2008 to yesterday, 32 teams). Log any real-data surprises here.

## Lessons

None yet.
